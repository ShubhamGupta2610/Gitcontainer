
import json
from pathlib import Path

import streamlit as st

from autodock.config import load_settings
from autodock.docker_runner import run as docker_run
from autodock.runtime import (
    start_container,
    stop_container,
    remove_container,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT / "output" / "analysis"




st.title("Container Runtime Verification")
st.caption(
    "Launch the generated Docker image, verify application readiness, "
    "monitor container health and manage the running application."
)


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_json(path: Path, data: dict) -> None:
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps(data, indent=2),
        encoding="utf-8",
    )
    temporary_path.replace(path)


def get_active_run():
    run_dir_value = st.session_state.get("gitcontainer_run_dir")

    if not run_dir_value:
        return None, {}, {}

    run_dir = Path(run_dir_value).resolve()

    try:
        run_dir.relative_to(OUTPUT_ROOT.resolve())
    except ValueError:
        st.error("The selected analysis folder is outside the output directory.")
        return None, {}, {}

    profile = read_json(run_dir / "profile.json")
    metadata = read_json(run_dir / "metadata.json")

    return run_dir, profile, metadata


def find_successful_build(run_dir: Path):
    """Find the most recent successful build result in this analysis run."""
    candidates = list(run_dir.rglob("build_result.json"))

    candidates.sort(
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    for path in candidates:
        data = read_json(path)

        if data.get("success") and data.get("image_tag"):
            return data, path

    return {}, None


def refresh_runtime_status(runtime_data: dict, settings) -> dict:
    """Refresh the saved container status using Docker inspect."""
    container_name = runtime_data.get("container_name")

    if not container_name or runtime_data.get("status") == "removed":
        return runtime_data

    result = docker_run(
        settings,
        [
            "inspect",
            "--format",
            "{{.State.Status}}",
            container_name,
        ],
        timeout=15,
        capture=True,
    )

    if result.exit_code == 0:
        runtime_data["status"] = result.stdout.strip() or "unknown"

        logs_result = docker_run(
            settings,
            ["logs", "--tail", "100", container_name],
            timeout=15,
            capture=True,
        )

        if logs_result.exit_code == 0:
            runtime_data["logs"] = (
                logs_result.stdout + "\n" + logs_result.stderr
            ).strip()

    else:
        runtime_data["status"] = "not_found"
        runtime_data["app_url"] = None
        runtime_data["host_port"] = None

    return runtime_data


# ---------------------------------------------------------
# Active analysis run
# ---------------------------------------------------------

run_dir, profile_data, metadata = get_active_run()

if run_dir is None:
    st.info(
        "No active repository analysis found. "
        "Complete Repository Analysis before continuing."
    )
    st.stop()

run_id = metadata.get("run_id", run_dir.name)

st.write("**Repository:**", metadata.get("repo_url", "Unknown"))
st.caption(f"Analysis run: {run_id}")


# ---------------------------------------------------------
# Successful Docker image
# ---------------------------------------------------------

build_data, build_result_path = find_successful_build(run_dir)

if not build_data:
    st.warning(
        "No successful Docker image was found for this analysis run. "
        "Complete Docker Image Build first."
    )
    st.stop()

image_tag = build_data["image_tag"]

st.subheader("Docker Image")
st.code(image_tag)

container_port = profile_data.get("exposed_port")

if container_port:
    st.write(f"**Application container port:** {container_port}")
else:
    st.warning(
        "No application port was detected. "
        "The container can be started, but browser accessibility "
        "cannot be verified."
    )


# ---------------------------------------------------------
# Runtime metadata
# ---------------------------------------------------------

runtime_path = run_dir / "runtime.json"
runtime_data = read_json(runtime_path)

if runtime_data:
    if runtime_data.get("image_tag") != image_tag:
        st.warning(
            "The saved runtime belongs to a different Docker image. "
            "Remove the old container before launching this image."
        )

        if runtime_data.get("status") != "removed":
            st.stop()

        runtime_data = {}

if runtime_data:
    try:
        settings = load_settings()
        runtime_data = refresh_runtime_status(runtime_data, settings)
        save_json(runtime_path, runtime_data)
    except Exception as exc:
        st.warning(f"Could not refresh container status: {exc}")


# ---------------------------------------------------------
# Launch application
# ---------------------------------------------------------

st.divider()
st.subheader("Launch Application")

if not runtime_data or runtime_data.get("status") in (
    "removed",
    "not_found",
):
    if st.button(
        "Launch Application",
        type="primary",
        use_container_width=True,
    ):
        try:
            settings = load_settings()

            with st.spinner(
                "Starting container and checking application readiness..."
            ):
                result = start_container(
                    image_tag=image_tag,
                    run_id=run_id,
                    run_dir=run_dir,
                    settings=settings,
                    container_port=container_port,
                    startup_seconds=45,
                )

            runtime_data = {
                "image_tag": image_tag,
                "container_id": result.container_id,
                "container_name": result.container_name,
                "host_port": result.host_port,
                "app_url": result.app_url,
                "status": result.status,
                "detail": result.detail,
                "logs": result.logs,
            }

            save_json(runtime_path, runtime_data)

            if result.ok:
                st.success(result.detail)
            else:
                st.error(result.detail)

            if result.logs:
                with st.expander("Container startup logs"):
                    st.code(result.logs)

            st.rerun()

        except Exception as exc:
            st.error(f"Could not launch application: {exc}")


# ---------------------------------------------------------
# Runtime status and management
# ---------------------------------------------------------

if runtime_data and runtime_data.get("status") not in (
    "removed",
    "not_found",
):
    st.divider()
    st.subheader("Container Runtime Status")

    status = runtime_data.get("status", "unknown")

    if status == "running":
        st.success("Container is running.")
    elif status == "exited":
        st.warning("Container has stopped.")
    else:
        st.info(f"Container status: {status}")

    st.write("**Container name:**", runtime_data.get("container_name", "Unknown"))

    if runtime_data.get("app_url"):
        st.write("**Application URL:**")
        st.code(runtime_data["app_url"])

        st.link_button(
            "Open Running Application",
            runtime_data["app_url"],
            use_container_width=True,
        )

    if runtime_data.get("host_port"):
        st.metric("Assigned host port", runtime_data["host_port"])

    st.caption(runtime_data.get("detail", ""))

    col1, col2 = st.columns(2)

    with col1:
        if st.button(
            "Stop Container",
            disabled=status != "running",
            use_container_width=True,
        ):
            try:
                with st.spinner("Stopping container..."):
                    result = stop_container(
                        container_name=runtime_data["container_name"],
                        settings=load_settings(),
                    )

                if result.ok:
                    runtime_data["status"] = "exited"
                    runtime_data["detail"] = result.detail
                    runtime_data["logs"] = result.logs
                    save_json(runtime_path, runtime_data)
                    st.success(result.detail)
                    st.rerun()
                else:
                    st.error(result.detail)

            except Exception as exc:
                st.error(f"Could not stop container: {exc}")

    with col2:
        if st.button(
            "Remove Container",
            type="secondary",
            use_container_width=True,
        ):
            try:
                with st.spinner("Removing container..."):
                    result = remove_container(
                        container_name=runtime_data["container_name"],
                        settings=load_settings(),
                    )

                if result.ok:
                    runtime_data["status"] = "removed"
                    runtime_data["detail"] = result.detail
                    runtime_data["app_url"] = None
                    runtime_data["host_port"] = None
                    save_json(runtime_path, runtime_data)
                    st.success(result.detail)
                    st.rerun()
                else:
                    st.error(result.detail)

            except Exception as exc:
                st.error(f"Could not remove container: {exc}")

    with st.expander("Container Logs", expanded=True):
        st.code(
            runtime_data.get("logs") or "No container logs available.",
            language="text",
        )


# ---------------------------------------------------------
# Runtime verification information
# ---------------------------------------------------------

st.divider()
st.subheader("Runtime Verification Checklist")

if runtime_data and runtime_data.get("status") == "running":
    st.success("Docker container is running.")

    if runtime_data.get("app_url"):
        st.success("Application URL is available.")
    else:
        st.info("No browser URL is available for this application.")
else:
    st.info("Launch the application to begin runtime verification.")

