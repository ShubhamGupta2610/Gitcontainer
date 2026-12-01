
"""Manage persistent application containers created by Gitcontainer."""

import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from . import docker_runner
from .config import Settings


@dataclass
class RuntimeResult:
    ok: bool
    container_id: str = ""
    container_name: str = ""
    host_port: int | None = None
    app_url: str | None = None
    status: str = "unknown"
    detail: str = ""
    logs: str = ""


def _container_name(run_id: str) -> str:
    """Create a predictable, Docker-compatible container name."""
    safe_id = re.sub(r"[^a-zA-Z0-9_.-]", "-", run_id)
    return f"gitcontainer-{safe_id[:45]}"


def _save_runtime(run_dir: Path, result: RuntimeResult) -> None:
    """Persist runtime information for dashboard recovery."""
    run_dir.mkdir(parents=True, exist_ok=True)

    path = run_dir / "runtime.json"
    temporary_path = run_dir / "runtime.json.tmp"

    temporary_path.write_text(
        json.dumps(asdict(result), indent=2),
        encoding="utf-8",
    )
    temporary_path.replace(path)


def _inspect(settings: Settings, container_name: str) -> str:
    result = docker_runner.run(
        settings,
        [
            "inspect",
            "--format",
            "{{.State.Status}}",
            container_name,
        ],
        timeout=10,
        capture=True,
    )

    if result.exit_code != 0:
        return "unknown"

    return result.stdout.strip().lower()


def _logs(settings: Settings, container_name: str) -> str:
    result = docker_runner.run(
        settings,
        ["logs", "--tail", "100", container_name],
        timeout=15,
        capture=True,
    )
    return (result.stdout + result.stderr).strip()


def _get_host_port(
    settings: Settings,
    container_name: str,
    container_port: int,
) -> int | None:
    result = docker_runner.run(
        settings,
        ["port", container_name, f"{container_port}/tcp"],
        timeout=10,
        capture=True,
    )

    if result.exit_code != 0:
        return None

    # Expected output: 127.0.0.1:32768
    match = re.search(r":(\d+)\s*$", result.stdout.strip())

    return int(match.group(1)) if match else None


def _http_ready(url: str) -> bool:
    try:
        with urlopen(url, timeout=3) as response:
            return 200 <= response.status < 400
    except HTTPError as exc:
        return 200 <= exc.code < 400
    except (URLError, TimeoutError, OSError):
        return False


def start_container(
    *,
    image_tag: str,
    run_id: str,
    run_dir: Path,
    settings: Settings,
    container_port: int | None,
    startup_seconds: int = 45,
) -> RuntimeResult:
    """Start and verify a persistent application container."""

    if not image_tag.strip():
        return RuntimeResult(
            ok=False,
            detail="Image tag cannot be empty.",
            status="failed",
        )

    if container_port is not None and not (
        1 <= container_port <= 65535
    ):
        return RuntimeResult(
            ok=False,
            detail="Invalid container port.",
            status="failed",
        )

    name = _container_name(run_id)

    # Avoid silently replacing an existing application container.
    existing = docker_runner.run(
        settings,
        ["container", "inspect", name],
        timeout=10,
        capture=True,
    )

    if existing.exit_code == 0:
        return RuntimeResult(
            ok=False,
            container_name=name,
            status="already_exists",
            detail=(
                f"Container {name} already exists. "
                "Stop or remove it before starting another instance."
            ),
            logs=_logs(settings, name),
        )

    args = [
        "run",
        "-d",
        "--init",
        "--name",
        name,
        "--label",
        "gitcontainer.managed=true",
        "--label",
        f"gitcontainer.run_id={run_id}",
    ]

    if container_port:
        # Docker chooses an available host port automatically.
        # The application is accessible only from this machine.
        args += [
            "-p",
            f"127.0.0.1::{container_port}",
        ]

    args.append(image_tag)

    run_result = docker_runner.run(
        settings,
        args,
        timeout=30,
        capture=True,
    )

    if run_result.exit_code != 0:
        return RuntimeResult(
            ok=False,
            container_name=name,
            status="failed",
            detail=f"Docker run failed: {run_result.stderr.strip()}",
        )

    container_id = run_result.stdout.strip()

    host_port = None
    app_url = None

    if container_port:
        host_port = _get_host_port(
            settings,
            name,
            container_port,
        )

        if host_port is None:
            logs = _logs(settings, name)

            result = RuntimeResult(
                ok=False,
                container_id=container_id,
                container_name=name,
                status=_inspect(settings, name),
                detail="Container started, but Docker did not return a host port.",
                logs=logs,
            )
            _save_runtime(run_dir, result)
            return result

        app_url = f"http://127.0.0.1:{host_port}/"

    deadline = time.monotonic() + startup_seconds
    ready = False

    while time.monotonic() < deadline:
        status = _inspect(settings, name)

        if status != "running":
            break

        if app_url and _http_ready(app_url):
            ready = True
            break

        if not app_url:
            # For applications without an exposed HTTP port,
            # verify that the process remains running.
            time.sleep(5)
            ready = _inspect(settings, name) == "running"
            break

        time.sleep(1)

    status = _inspect(settings, name)
    logs = _logs(settings, name)

    if ready:
        result = RuntimeResult(
            ok=True,
            container_id=container_id,
            container_name=name,
            host_port=host_port,
            app_url=app_url,
            status=status,
            detail=(
                f"Application is running at {app_url}"
                if app_url
                else "Container is running."
            ),
            logs=logs,
        )
    else:
        result = RuntimeResult(
            ok=False,
            container_id=container_id,
            container_name=name,
            host_port=host_port,
            app_url=app_url,
            status=status,
            detail=(
                "Container started but application readiness "
                "could not be confirmed."
            ),
            logs=logs,
        )

    _save_runtime(run_dir, result)
    return result


def stop_container(
    *,
    container_name: str,
    settings: Settings,
) -> RuntimeResult:
    """Stop a running Gitcontainer-managed application."""

    result = docker_runner.run(
        settings,
        ["stop", "--time", "10", container_name],
        timeout=20,
        capture=True,
    )

    if result.exit_code != 0:
        return RuntimeResult(
            ok=False,
            container_name=container_name,
            status=_inspect(settings, container_name),
            detail=f"Unable to stop container: {result.stderr.strip()}",
        )

    return RuntimeResult(
        ok=True,
        container_name=container_name,
        status="exited",
        detail=f"Container {container_name} stopped successfully.",
        logs=_logs(settings, container_name),
    )


def remove_container(
    *,
    container_name: str,
    settings: Settings,
) -> RuntimeResult:
    """Remove a stopped or running Gitcontainer container."""

    result = docker_runner.run(
        settings,
        ["rm", "-f", container_name],
        timeout=20,
        capture=True,
    )

    if result.exit_code != 0:
        return RuntimeResult(
            ok=False,
            container_name=container_name,
            status=_inspect(settings, container_name),
            detail=f"Unable to remove container: {result.stderr.strip()}",
        )

    return RuntimeResult(
        ok=True,
        container_name=container_name,
        status="removed",
        detail=f"Container {container_name} removed successfully.",
    )

