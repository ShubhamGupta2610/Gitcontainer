"""Safely test a repository requirements.txt inside a temporary Docker container."""
from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import docker_runner
from .config import Settings


# Accept ordinary PEP-508-like package specifiers only. Pip directives, nested
# requirement files, local paths, VCS URLs, and direct URLs are rejected.
_REQUIREMENT_LINE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*"
    r"(?:\[[A-Za-z0-9.,_-]+\])?"
    r"(?:\s*(?:===|==|~=|!=|<=|>=|<|>)\s*[A-Za-z0-9.*+!_-]+"
    r"(?:\s*,\s*(?:===|==|~=|!=|<=|>=|<|>)\s*[A-Za-z0-9.*+!_-]+)*)?$"
)


@dataclass
class DependencyTestResult:
    ok: bool
    status: str
    detail: str
    duration_seconds: float = 0.0
    output_tail: str = ""
    checked_file: str | None = None
    rejected_lines: list[str] | None = None


def _validate_requirements(path: Path) -> tuple[list[str], list[str]]:
    """Read requirements safely, supporting UTF-8 and UTF-16 files."""
    try:
        raw = path.read_bytes()

        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16", errors="replace")
        elif raw.count(b"\x00") > len(raw) // 10:
            # Detect UTF-16 files that have no BOM.
            text = raw.decode("utf-16-le", errors="replace")
        else:
            text = raw.decode("utf-8-sig", errors="replace")

    except OSError as exc:
        raise ValueError(f"Could not read requirements file: {exc}") from exc

    accepted = []
    rejected = []

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()

        if not line or line.startswith("#"):
            continue

        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()

        if not _REQUIREMENT_LINE.fullmatch(line):
            rejected.append(f"Line {line_number}: {raw_line[:200]}")
        else:
            accepted.append(line)

    return accepted, rejected


def test_dependencies(
    *,
    repo_dir: Path,
    settings: Settings,
    python_image: str = "python:3.10-slim",
    requirements_name: str = "requirements.txt",
) -> DependencyTestResult:
    """Install supported requirements in a non-root, resource-limited container.

    Network access is enabled because pip needs to reach package indexes. The
    container does not receive the Docker socket and does not run repository code.
    """
    repo_dir = Path(repo_dir).resolve()
    requirements_path = (repo_dir / requirements_name).resolve()
    try:
        requirements_path.relative_to(repo_dir)
    except ValueError:
        return DependencyTestResult(
            False, "rejected", "Requirements file must be inside the repository.",
            checked_file=requirements_name,
        )

    if not requirements_path.is_file():
        return DependencyTestResult(
            False, "missing", f"{requirements_name} was not found.",
            checked_file=requirements_name,
        )

    try:
        accepted, rejected = _validate_requirements(requirements_path)
    except ValueError as exc:
        return DependencyTestResult(
            False, "error", str(exc), checked_file=requirements_name,
        )

    if rejected:
        return DependencyTestResult(
            False, "rejected",
            "Unsupported directives or requirement formats found; nothing was installed.",
            checked_file=requirements_name,
            rejected_lines=rejected,
        )

    if not accepted:
        return DependencyTestResult(
            True, "passed", "No installable package requirements were found.",
            checked_file=requirements_name,
        )

    sanitized_path = repo_dir / f".gitcontainer-requirements-{uuid.uuid4().hex}.txt"
    container_name = f"gitcontainer-deps-{uuid.uuid4().hex[:12]}"
    start = time.monotonic()

    try:
        sanitized_path.write_text("\n".join(accepted) + "\n", encoding="utf-8")
        shell_command = (
            "python -m pip install --disable-pip-version-check --no-cache-dir "
            "--no-compile --target /tmp/python-packages "
            "-r /input/requirements.txt "
            "&& PYTHONPATH=/tmp/python-packages python -m pip check"
        )
        args = [
            "run", "--rm", "--name", container_name,
            "--user", "65534:65534",
            "--memory", "1g", "--memory-swap", "1g",
            "--cpus", "1.0", "--pids-limit", "128",
            "--read-only",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=768m,mode=1777",
            "--network", "bridge",
            "--env", "HOME=/tmp",
            "--env", "PYTHONDONTWRITEBYTECODE=1",
            "--volume", f"{sanitized_path}:/input/requirements.txt:ro",
            python_image, "sh", "-lc", shell_command,
        ]
        result = docker_runner.run(
            settings, args,
            timeout=settings.build_timeout_seconds,
            capture=True,
        )
        duration = time.monotonic() - start
        output = (result.stdout + "\n" + result.stderr).strip()
        output_tail = "\n".join(output.splitlines()[-60:])

        if result.exit_code == 0:
            return DependencyTestResult(
                True, "passed",
                "Dependencies installed successfully and pip check passed.",
                duration, output_tail, requirements_name,
            )

        status = "timeout" if result.exit_code == 124 else "failed"
        return DependencyTestResult(
            False, status,
            f"Dependency installation or pip check failed. Docker exit code: {result.exit_code}.",
            duration, output_tail, requirements_name,
        )
    except OSError as exc:
        return DependencyTestResult(
            False, "error", f"Could not prepare dependency test: {exc}",
            time.monotonic() - start, checked_file=requirements_name,
        )
    finally:
        try:
            sanitized_path.unlink(missing_ok=True)
        except OSError:
            pass
        # --rm normally handles cleanup; this is a fallback.
        docker_runner.run(
            settings, ["rm", "-f", container_name],
            timeout=10, capture=True,
        )
