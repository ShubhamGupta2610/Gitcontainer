
import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

from . import cache, docker_runner
from .analyze import analyze
from .build import BuildOutcome, build_with_repair
from .cleanup import prune_old_runs
from .compose_runner import validate_compose
from .config import Settings
from .generate import (
    generate_autodock_config,
    generate_compose,
    generate_dockerfile,
    generate_runtime_repair,
)
from .ingest import clone_repo
from .llm import LLM
from .validate import validate_container


@dataclass
class PipelineResult:
    ok: bool
    output_dir: Path
    image_tag: str | None
    stage_reached: str
    detail: str
    failure_reason: str | None = None


def _build_outcome_payload(
    outcome: BuildOutcome,
    phase: str,
) -> dict:
    """Convert a BuildOutcome into JSON-serializable build report data."""

    return {
        "phase": phase,
        "success": outcome.success,
        "image_tag": outcome.image_tag,
        "failure_reason": outcome.failure_reason,
        "total_attempts": len(outcome.attempts),
        "attempts": [
            {
                "index": attempt.index,
                "exit_code": attempt.exit_code,
                "duration_seconds": attempt.duration_seconds,
                "error_tail": attempt.error_tail,
            }
            for attempt in outcome.attempts
        ],
    }


def _save_build_report(
    run_dir: Path,
    reports: list[dict],
) -> None:
    """Persist build reports for the current pipeline run."""

    report = {
        "build_reports": reports,
        "total_build_phases": len(reports),
        "overall_success": all(
            item["success"] for item in reports
        ),
    }

    (run_dir / "build_result.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )


def run_pipeline(
    repo_url: str,
    *,
    output_root: Path,
    settings: Settings,
    dry_run: bool = False,
    console: Console | None = None,
) -> PipelineResult:

    console = console or Console()

    output_root.mkdir(parents=True, exist_ok=True)

    pruned = prune_old_runs(
        output_root,
        keep=settings.keep_recent_runs,
    )

    if pruned:
        console.print(
            f"[dim]Pruned {len(pruned)} old run(s) "
            f"from {output_root}[/dim]"
        )

    run_id = (
        f"{time.strftime('%Y%m%d-%H%M%S')}-"
        f"{uuid.uuid4().hex[:6]}"
    )

    compose_project = f"autodock-{uuid.uuid4().hex[:8]}"

    run_dir = output_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    (run_dir / "metadata.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "repo_url": repo_url,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    llm = LLM(settings)

    build_reports: list[dict] = []

    console.print(
        Panel.fit(
            f"Auto-Dock It | run {run_id}\nrepo: {repo_url}",
            style="bold",
        )
    )

    # --------------------------------------------------
    # STAGE 1: INGEST
    # --------------------------------------------------

    console.print("[bold]Stage 1: Ingest[/bold]")

    repo_dir = clone_repo(
        repo_url,
        run_dir / "clones",
    )

    console.print(f"  cloned to {repo_dir}")

    # --------------------------------------------------
    # STAGE 2: ANALYZE
    # --------------------------------------------------

    console.print("[bold]Stage 2: Analyze[/bold]")

    sha = cache.head_sha(repo_dir)

    profile = cache.get(repo_url, sha) if sha else None

    if profile is not None:

        console.print(
            f"  cache hit for {sha[:8]}, skipping LLM analyze"
        )

    else:

        profile = analyze(repo_dir, llm)

        if sha:
            cache.put(repo_url, sha, profile)

    (run_dir / "profile.json").write_text(
        profile.model_dump_json(indent=2),
        encoding="utf-8",
    )

    console.print(
        f"  detected {profile.language}/"
        f"{profile.framework or 'no framework'} "
        f"on port {profile.exposed_port}"
    )

    # --------------------------------------------------
    # STAGE 3: GENERATE
    # --------------------------------------------------

    console.print("[bold]Stage 3: Generate[/bold]")

    dockerfile = generate_dockerfile(profile, llm)

    (run_dir / "Dockerfile").write_text(
        dockerfile,
        encoding="utf-8",
    )

    (run_dir / "autodock.yaml").write_text(
        generate_autodock_config(profile),
        encoding="utf-8",
    )

    console.print(
        f"  wrote Dockerfile ({len(dockerfile)} bytes) "
        "and autodock.yaml"
    )

    use_compose = bool(profile.services)

    compose_yaml: str | None = None

    if use_compose:

        compose_yaml = generate_compose(
            profile,
            dockerfile,
            llm,
        )

        (run_dir / "docker-compose.yml").write_text(
            compose_yaml,
            encoding="utf-8",
        )

        console.print(
            f"  detected {len(profile.services)} service(s); "
            "wrote docker-compose.yml"
        )

    if dry_run:

        return PipelineResult(
            True,
            run_dir,
            None,
            "generate",
            "dry run, stopped before build",
        )

    # --------------------------------------------------
    # STAGE 4: BUILD
    # --------------------------------------------------

    console.print(
        "[bold]Stage 4: Build (self-healing)[/bold]"
    )

    image_tag = f"autodock-{run_id}"

    outcome = build_with_repair(
        repo_dir=repo_dir,
        profile=profile,
        initial_dockerfile=dockerfile,
        image_tag=image_tag,
        attempts_dir=run_dir / "attempts",
        settings=settings,
        llm=llm,
        console=console,
    )

    (run_dir / "Dockerfile").write_text(
        outcome.final_dockerfile,
        encoding="utf-8",
    )

    build_reports.append(
        _build_outcome_payload(
            outcome,
            phase="initial_build",
        )
    )

    _save_build_report(
        run_dir,
        build_reports,
    )

    if not outcome.success:

        failure_reason = (
            outcome.failure_reason or "build_failed"
        )

        detail = (
            f"Build failed after {len(outcome.attempts)} "
            f"attempt(s). Reason: {failure_reason}"
        )

        console.print(f"[red]{detail}[/red]")

        return PipelineResult(
            ok=False,
            output_dir=run_dir,
            image_tag=None,
            stage_reached="build",
            detail=detail,
            failure_reason=failure_reason,
        )

    # --------------------------------------------------
    # STAGE 5: VALIDATE
    # --------------------------------------------------

    console.print("[bold]Stage 5: Validate[/bold]")

    if use_compose and compose_yaml:

        (repo_dir / "docker-compose.yml").write_text(
            compose_yaml,
            encoding="utf-8",
        )

        result = validate_compose(
            repo_dir=str(repo_dir),
            profile=profile,
            settings=settings,
            console=console,
            project=compose_project,
        )

    else:

        result = validate_container(
            image_tag=image_tag,
            profile=profile,
            settings=settings,
            console=console,
            run_id=run_id,
        )

    # --------------------------------------------------
    # STAGE 6: RUNTIME REPAIR
    # --------------------------------------------------

    current_dockerfile = outcome.final_dockerfile

    max_runtime_repairs = 2

    pipeline_failure_reason: str | None = None
    pipeline_failure_stage: str | None = None

    for cycle in range(max_runtime_repairs):

        if result.ok:
            break

        console.print(
            f"[yellow]Runtime repair cycle {cycle + 1}: "
            "feeding logs back to LLM[/yellow]"
        )

        try:

            repaired = generate_runtime_repair(
                profile,
                current_dockerfile,
                result.detail,
                result.container_logs_tail,
                llm,
            )

        except Exception as exc:

            console.print(
                f"[red]Runtime repair LLM call failed: "
                f"{exc}[/red]"
            )

            pipeline_failure_reason = "runtime_repair_llm_error"
            pipeline_failure_stage = "runtime_repair"

            break

        if not repaired.lstrip().upper().startswith("FROM"):

            console.print(
                "[red]Runtime repair did not start with FROM; "
                "stopping.[/red]"
            )

            pipeline_failure_reason = (
                "invalid_runtime_repaired_dockerfile"
            )
            pipeline_failure_stage = "runtime_repair"

            break

        runtime_dir = (
            run_dir
            / "runtime_attempts"
            / f"cycle-{cycle:02d}"
        )

        outcome2 = build_with_repair(
            repo_dir=repo_dir,
            profile=profile,
            initial_dockerfile=repaired,
            image_tag=image_tag,
            attempts_dir=runtime_dir,
            settings=settings,
            llm=llm,
            console=console,
        )

        build_reports.append(
            _build_outcome_payload(
                outcome2,
                phase=f"runtime_repair_cycle_{cycle + 1}",
            )
        )

        _save_build_report(
            run_dir,
            build_reports,
        )

        if not outcome2.success:

            pipeline_failure_reason = (
                outcome2.failure_reason or "runtime_build_failed"
            )

            pipeline_failure_stage = "runtime_build"

            console.print(
                f"[red]Runtime-repaired Dockerfile did not "
                f"build. Reason: {pipeline_failure_reason}[/red]"
            )

            break

        current_dockerfile = outcome2.final_dockerfile

        (run_dir / "Dockerfile").write_text(
            current_dockerfile,
            encoding="utf-8",
        )

        if use_compose and compose_yaml:

            result = validate_compose(
                repo_dir=str(repo_dir),
                profile=profile,
                settings=settings,
                console=console,
                project=compose_project,
            )

        else:

            result = validate_container(
                image_tag=image_tag,
                profile=profile,
                settings=settings,
                console=console,
                run_id=run_id,
            )

    # --------------------------------------------------
    # SAVE VALIDATION REPORT
    # --------------------------------------------------

    (run_dir / "validation.txt").write_text(
        f"ok={result.ok}\n"
        f"detail={result.detail}\n"
        f"failure_reason={pipeline_failure_reason or ''}\n\n"
        f"logs:\n{result.container_logs_tail}\n",
        encoding="utf-8",
    )

    if result.ok:

        console.print(
            f"[green]Validation OK: {result.detail}[/green]"
        )

    else:

        console.print(
            f"[red]Validation failed: {result.detail}[/red]"
        )

    # --------------------------------------------------
    # STAGE 7: LLM USAGE REPORT
    # --------------------------------------------------

    usage = llm.usage

    cost = llm.estimated_cost_usd()

    cost_line = (
        f"LLM usage: {usage['calls']} calls, "
        f"{usage['input_tokens']:,} in + "
        f"{usage['output_tokens']:,} out tokens"
    )

    if cost > 0:

        cost_line += (
            f", ~${cost:.4f} at paid-tier rates"
        )

    console.print(f"[dim]{cost_line}[/dim]")

    (run_dir / "usage.json").write_text(
        json.dumps(
            {
                "provider": llm.provider,
                "calls": usage["calls"],
                "input_tokens": usage["input_tokens"],
                "output_tokens": usage["output_tokens"],
                "estimated_cost_usd": round(cost, 6),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # --------------------------------------------------
    # STAGE 8: CLEANUP
    # --------------------------------------------------

    # Remove image to keep host clean (best effort).
    docker_runner.run(
        settings,
        ["rmi", image_tag],
        timeout=15,
        capture=True,
    )

    # --------------------------------------------------
    # FINAL PIPELINE RESULT
    # --------------------------------------------------

    final_failure_reason = pipeline_failure_reason

    if final_failure_reason is None and not result.ok:
        final_failure_reason = "container_validation_failed"

    final_stage = (
        pipeline_failure_stage
        or "validate"
    )

    final_detail = result.detail

    if pipeline_failure_reason:
        final_detail = (
            f"{result.detail}. "
            f"Pipeline failure: {pipeline_failure_reason}"
        )

    return PipelineResult(
        ok=result.ok and pipeline_failure_reason is None,
        output_dir=run_dir,
        image_tag=image_tag,
        stage_reached=final_stage,
        detail=final_detail,
        failure_reason=final_failure_reason,
    )
