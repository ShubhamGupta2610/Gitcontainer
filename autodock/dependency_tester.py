
"""Safely test repository requirements inside a temporary Docker container."""
from __future__ import annotations

import re
import shlex
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import docker_runner
from .config import Settings


# Accept ordinary package specifiers only.
_REQUIREMENT_LINE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*"
    r"(?:\[[A-Za-z0-9.,_-]+\])?"
    r"(?:\s*(?:===|==|~=|!=|<=|>=|<|>)\s*[A-Za-z0-9.*+!_-]+"
    r"(?:\s*,\s*(?:===|==|~=|!=|<=|>=|<|>)\s*[A-Za-z0-9.*+!_-]+)*)?$"
)

# Only these exact editable directives are supported.
_EDITABLE_LOCAL_DIRECTIVES = {"-e .", "--editable ."}


@dataclass
class DependencyTestResult:
    ok: bool
    status: str
    detail: str
    duration_seconds: float = 0.0
    output_tail: str = ""
    checked_file: str | None = None
    rejected_lines: list[str] | None = None


def _validate_requirements(
    path: Path,
) -> tuple[list[str], list[str], bool]:
    """Read requirements safely, supporting UTF-8 and UTF-16."""
    try:
        raw = path.read_bytes()

        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16", errors="replace")
        elif raw.count(b"\x00") > len(raw) // 10:
            text = raw.decode("utf-16-le", errors="replace")
        else:
            text = raw.decode("utf-8-sig", errors="replace")

    except OSError as exc:
        raise ValueError(f"Could not read requirements file: {exc}") from exc

    accepted = []
    rejected = []
    editable_local = False

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()

        if not line or line.startswith("#"):
            continue

        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()

        if line in _EDITABLE_LOCAL_DIRECTIVES:
            if editable_local:
                rejected.append(
                    f"Line {line_number}: duplicate editable directive"
                )
            else:
                editable_local = True
            continue

        if not _REQUIREMENT_LINE.fullmatch(line):
            rejected.append(f"Line {line_number}: {raw_line[:200]}")
        else:
            accepted.append(line)

    return accepted, rejected, editable_local


def test_dependencies(
    *,
    repo_dir: Path,
    settings: Settings,
    python_image: str = "python:3.10-slim",
    requirements_name: str = "requirements.txt",
) -> DependencyTestResult:
    """Install requirements in a non-root, resource-limited Docker container.

    Local editable installation is supported only through -e . or
    --editable . and runs inside the isolated container.
    """
    repo_dir = Path(repo_dir).resolve()
    requirements_path = (repo_dir / requirements_name).resolve()

    try:
        requirements_path.relative_to(repo_dir)
    except ValueError:
        return DependencyTestResult(
            False,
            "rejected",
            "Requirements file must be inside the repository.",
            checked_file=requirements_name,
        )

    if not requirements_path.is_file():
        return DependencyTestResult(
            False,
            "missing",
            f"{requirements_name} was not found.",
            checked_file=requirements_name,
        )

    try:
        accepted, rejected, editable_local = _validate_requirements(
            requirements_path
        )
    except ValueError as exc:
        return DependencyTestResult(
            False,
            "error",
            str(exc),
            checked_file=requirements_name,
        )

    if rejected:
        return DependencyTestResult(
            False,
            "rejected",
            "Unsupported directives or requirement formats found; nothing was installed.",
            checked_file=requirements_name,
            rejected_lines=rejected,
        )

    if editable_local:
        has_project_metadata = (
            (repo_dir / "pyproject.toml").is_file()
            or (repo_dir / "setup.py").is_file()
        )

        if not has_project_metadata:
            return DependencyTestResult(
                False,
                "rejected",
                "The editable requirement '-e .' was found, but the repository "
                "has neither pyproject.toml nor setup.py.",
                checked_file=requirements_name,
                rejected_lines=[
                    "Editable installation requires pyproject.toml or setup.py."
                ],
            )

    if not accepted and not editable_local:
        return DependencyTestResult(
            True,
            "passed",
            "No installable package requirements were found.",
            checked_file=requirements_name,
        )

    sanitized_path = (
        repo_dir / f".gitcontainer-requirements-{uuid.uuid4().hex}.txt"
    )
    container_name = f"gitcontainer-deps-{uuid.uuid4().hex[:12]}"
    start = time.monotonic()

    try:
        sanitized_path.write_text(
            "\n".join(accepted) + "\n",
            encoding="utf-8",
        )

        # Use a temporary virtual environment so pip can install both
        # ordinary dependencies and the local editable package as non-root.
        shell_command = """
set -e
python -m venv /tmp/gitcontainer-venv
VENV_PYTHON=/tmp/gitcontainer-venv/bin/python

"$VENV_PYTHON" -m pip install \
    --disable-pip-version-check \
    --no-cache-dir \
    --no-compile \
    -r /input/requirements.txt

if [ "$INSTALL_LOCAL" = "1" ]; then
    cp -a /workspace /tmp/gitcontainer-repo
    "$VENV_PYTHON" -m pip install \
        --disable-pip-version-check \
        --no-cache-dir \
        --no-compile \
        --no-deps \
        -e /tmp/gitcontainer-repo
fi

"$VENV_PYTHON" -m pip check
"""

        args = [
            "run",
            "--rm",
            "--name",
            container_name,
            "--user",
            "65534:65534",
            "--memory",
            "2g",
            "--memory-swap",
            "2g",
            "--cpus",
            "1.0",
            "--pids-limit",
            "128",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=2g,mode=1777",
            "--network",
            "bridge",
            "--env",
            "HOME=/tmp",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            "--env",
            f"INSTALL_LOCAL={'1' if editable_local else '0'}",
            "--volume",
            f"{sanitized_path}:/input/requirements.txt:ro",
        ]

        if editable_local:
            args.extend([
                "--volume",
                f"{repo_dir}:/workspace:ro",
            ])

        args.extend([
            python_image,
            "sh",
            "-lc",
            shell_command,
        ])

        result = docker_runner.run(
            settings,
            args,
            timeout=settings.build_timeout_seconds,
            capture=True,
        )

        duration = time.monotonic() - start
        output = (result.stdout + "\n" + result.stderr).strip()
        output_tail = "\n".join(output.splitlines()[-60:])

        if result.exit_code == 0:
            detail = "Dependencies installed successfully and pip check passed."
            if editable_local:
                detail += " Local editable package installation also passed."

            return DependencyTestResult(
                True,
                "passed",
                detail,
                duration,
                output_tail,
                requirements_name,
            )

        status = "timeout" if result.exit_code == 124 else "failed"

        return DependencyTestResult(
            False,
            status,
            f"Dependency installation or pip check failed. Docker exit code: {result.exit_code}.",
            duration,
            output_tail,
            requirements_name,
        )

    except OSError as exc:
        return DependencyTestResult(
            False,
            "error",
            f"Could not prepare dependency test: {exc}",
            time.monotonic() - start,
            checked_file=requirements_name,
        )

    finally:
        try:
            sanitized_path.unlink(missing_ok=True)
        except OSError:
            pass

        docker_runner.run(
            settings,
            ["rm", "-f", container_name],
            timeout=10,
            capture=True,
        )
