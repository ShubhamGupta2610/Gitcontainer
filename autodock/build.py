
import time
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console

from . import docker_runner
from .config import Settings
from .generate import generate_repair
from .llm import LLM
from .models import BuildAttempt, RepoProfile


ERROR_TAIL_LINES = 80


# Docker Engine and Docker Desktop infrastructure errors.
DOCKER_INFRASTRUCTURE_ERRORS = (
    "500 internal server error",
    "502 bad gateway",
    "503 service unavailable",
    "dockerdesktoplinuxengine",
    "cannot connect to the docker daemon",
    "error during connect",
    "is the docker daemon running",
    "failed to connect to docker",
    "error while dialing",
    "rpc error: code = unavailable",
    "error reading from server: eof",
)


def _is_docker_infrastructure_error(output: str) -> bool:
    """Detect Docker engine failures that cannot be fixed by editing a Dockerfile."""
    output = output.lower()

    return any(
        error in output
        for error in DOCKER_INFRASTRUCTURE_ERRORS
    )


def _is_build_timeout(exit_code: int) -> bool:
    """Detect Docker build command timeouts."""
    return exit_code == 124


# Package registry and external network errors.
NETWORK_FAILURE_ERRORS = (
    "temporary failure resolving",
    "could not resolve",
    "failed to fetch",
    "network is unreachable",
    "connection timed out",
    "tls handshake timeout",
    "no route to host",
    "unable to access",
    "name or service not known",
)


def _is_network_failure(output: str) -> bool:
    """Detect package registry and external network failures."""
    output = output.lower()

    return any(
        error in output
        for error in NETWORK_FAILURE_ERRORS
    )


@dataclass
class BuildOutcome:
    success: bool
    image_tag: str | None
    attempts: list[BuildAttempt]
    final_dockerfile: str
    failure_reason: str | None = None


def build_with_repair(
    *,
    repo_dir: Path,
    profile: RepoProfile,
    initial_dockerfile: str,
    image_tag: str,
    attempts_dir: Path,
    settings: Settings,
    llm: LLM,
    console: Console | None = None,
) -> BuildOutcome:

    console = console or Console()

    attempts_dir.mkdir(parents=True, exist_ok=True)

    dockerfile = initial_dockerfile
    attempts: list[BuildAttempt] = []
    failure_reason: str | None = None

    for i in range(settings.max_build_retries + 1):

        # Save Dockerfile before every build attempt.
        (repo_dir / "Dockerfile").write_text(
            dockerfile,
            encoding="utf-8",
        )

        (attempts_dir / f"{i:02d}-Dockerfile").write_text(
            dockerfile,
            encoding="utf-8",
        )

        console.print(
            f"[cyan]Build attempt {i + 1}[/cyan] tag={image_tag}"
        )

        start = time.monotonic()

        build_args = ["build", "-t", image_tag]

        if settings.build_no_network:
            build_args += ["--network=none"]

        build_args += ["."]

        result = docker_runner.run(
            settings,
            build_args,
            cwd=str(repo_dir),
            timeout=settings.build_timeout_seconds,
            capture=True,
        )

        duration = time.monotonic() - start

        # Combine stdout and stderr for error analysis.
        combined = result.stdout + "\n" + result.stderr

        # Save complete build output.
        (attempts_dir / f"{i:02d}-output.log").write_text(
            combined,
            encoding="utf-8",
        )

        error_tail = _tail(
            combined,
            ERROR_TAIL_LINES,
        )

        # Record build attempt.
        attempts.append(
            BuildAttempt(
                index=i,
                dockerfile=dockerfile,
                exit_code=result.exit_code,
                error_tail=error_tail,
                duration_seconds=duration,
            )
        )

        # --------------------------------------------------
        # CASE 1: BUILD SUCCESS
        # --------------------------------------------------

        if result.exit_code == 0:

            console.print(
                f"[green]Build succeeded in {duration:.1f}s "
                f"after {i + 1} attempt(s)[/green]"
            )

            return BuildOutcome(
                success=True,
                image_tag=image_tag,
                attempts=attempts,
                final_dockerfile=dockerfile,
                failure_reason=None,
            )

        console.print(
            f"[red]Build failed (exit {result.exit_code}) "
            f"in {duration:.1f}s[/red]"
        )

        # --------------------------------------------------
        # CASE 2: DOCKER INFRASTRUCTURE FAILURE
        # --------------------------------------------------

        if _is_docker_infrastructure_error(combined):

            console.print(
                "[red]Docker infrastructure failure detected. "
                "Stopping without requesting an LLM repair.[/red]"
            )

            failure_reason = "docker_infrastructure_error"
            break

        # --------------------------------------------------
        # CASE 3: BUILD TIMEOUT
        # --------------------------------------------------

        if _is_build_timeout(result.exit_code):

            console.print(
                "[yellow]Docker build timed out. "
                "Stopping without requesting an LLM repair.[/yellow]"
            )

            failure_reason = "build_timeout"
            break

        # --------------------------------------------------
        # CASE 4: NETWORK FAILURE
        # --------------------------------------------------

        if _is_network_failure(combined):

            console.print(
                "[yellow]Network failure detected during Docker build. "
                "Stopping without requesting an LLM repair.[/yellow]"
            )

            failure_reason = "network_failure"
            break

        # --------------------------------------------------
        # CASE 5: MAXIMUM RETRIES REACHED
        # --------------------------------------------------

        if i == settings.max_build_retries:

            console.print(
                "[red]Maximum Docker build retries reached.[/red]"
            )

            failure_reason = "max_retries_reached"
            break

        # --------------------------------------------------
        # CASE 6: DOCKERFILE REPAIR
        # --------------------------------------------------

        console.print(
            "[yellow]Repairing Dockerfile...[/yellow]"
        )

        try:

            dockerfile = generate_repair(
                profile,
                dockerfile,
                error_tail,
                llm,
                strong=False,
            )

        except Exception as exc:

            console.print(
                f"[red]Repair LLM call failed: {exc}[/red]"
            )

            failure_reason = "repair_llm_error"
            break

        # Validate basic Dockerfile structure.
        if not dockerfile.lstrip().upper().startswith("FROM"):

            console.print(
                "[red]LLM repair response did not start with FROM; "
                "stopping.[/red]"
            )

            failure_reason = "invalid_repaired_dockerfile"
            break

    # --------------------------------------------------
    # FINAL BUILD FAILURE
    # --------------------------------------------------

    console.print(
        f"[red]Docker build failed. Reason: "
        f"{failure_reason or 'build_failed'}[/red]"
    )

    return BuildOutcome(
        success=False,
        image_tag=None,
        attempts=attempts,
        final_dockerfile=dockerfile,
        failure_reason=failure_reason or "build_failed",
    )


def _tail(text: str, n_lines: int) -> str:
    """Return the last n lines of build output."""
    lines = text.splitlines()

    return "\n".join(lines[-n_lines:])
