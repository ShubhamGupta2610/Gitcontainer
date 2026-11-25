
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

from autodock.build import build_with_repair
from autodock.config import load_settings
from autodock.docker_runner import run as docker_run
from autodock.llm import LLM
from autodock.models import RepoProfile
from autodock.web import _build_llm


# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT / "output" / "analysis"

st.set_page_config(
    page_title="Gitcontainer | Docker Image Builder",
    page_icon="🐳",
    layout="wide",
)

st.title("🐳 Docker Image Builder")
st.caption(
    "Build Docker images using Gitcontainer's existing build "
    "engine, automatic repair, and build history."
)


# ---------------------------------------------------------
# Analysis run discovery and recovery
# ---------------------------------------------------------

def discover_runs():
    """Return analysis directories containing required artifacts."""
    if not OUTPUT_ROOT.exists():
        return []

    runs = []

    for run_dir in OUTPUT_ROOT.iterdir():
        if not run_dir.is_dir():
            continue

        required = [
            run_dir / "metadata.json",
            run_dir / "profile.json",
            run_dir / "Dockerfile.generated",
        ]

        if all(path.is_file() for path in required):
            runs.append(run_dir)

    return sorted(
        runs,
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def recover_repo_dir(run_dir: Path, metadata: dict) -> Path:
    """
    Recover the cloned repository directory.

    Prefer metadata.json. For older runs without repo_dir,
    search the run's clones directory.
    """
    stored_path = metadata.get("repo_dir")

    if stored_path:
        repo_dir = Path(stored_path).resolve()
    else:
        clones_dir = run_dir / "clones"

        candidates = (
            list(clones_dir.glob("repo-*"))
            if clones_dir.exists()
            else []
        )

        candidates = [
            path.resolve()
            for path in candidates
            if path.is_dir()
        ]

        if len(candidates) != 1:
            raise RuntimeError(
                "Could not identify a unique cloned repository. "
                "The run may have missing or ambiguous clone data."
            )

        repo_dir = candidates[0]

    # Prevent metadata from pointing outside this analysis run.
    allowed_root = (run_dir / "clones").resolve()

    try:
        repo_dir.relative_to(allowed_root)
    except ValueError:
        raise RuntimeError(
            "The repository path in metadata.json is outside "
            "the expected clones directory."
        )

    if not repo_dir.is_dir():
        raise RuntimeError(
            f"Cloned repository directory does not exist: {repo_dir}"
        )

    return repo_dir


# ---------------------------------------------------------
# Dockerfile validation
# ---------------------------------------------------------

def validate_python_version(
    dockerfile: str,
    profile: RepoProfile,
    validation: dict,
):
    """Check Dockerfile Python version against validated evidence."""
    evidence = validation.get("evidence", {})

    recommendation = evidence.get(
        "python_version_recommendation", {}
    )

    recommended = recommendation.get("recommended_version")

    if not recommended:
        return True, "No validated Python version recommendation."

    if profile.language.lower() != "python":
        return True, "Python version check not applicable."

    from_lines = re.findall(
        r"(?im)^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)",
        dockerfile,
    )

    python_images = [
        image
        for image in from_lines
        if image.lower().startswith("python:")
    ]

    if not python_images:
        return False, (
            "The profile is Python, but no Python base image "
            "was found in the Dockerfile."
        )

    for image in python_images:
        tag = image.split(":", 1)[1]
        match = re.match(r"^(\d+\.\d+)", tag)

        if not match:
            return False, (
                f"Could not verify Python version in image: {image}"
            )

        actual = match.group(1)

        if actual != recommended:
            return False, (
                f"Python version mismatch: Dockerfile uses "
                f"{actual}, but validated recommendation is "
                f"{recommended}."
            )

    return True, (
        f"Dockerfile Python version matches validated "
        f"recommendation: {recommended}."
    )


# ---------------------------------------------------------
# Image tag validation
# ---------------------------------------------------------

def validate_image_tag(image_tag: str):
    """Basic Docker image reference validation."""
    if not image_tag or len(image_tag) > 255:
        return False

    pattern = (
        r"^[a-z0-9]+"
        r"(?:[._/-][a-z0-9]+)*"
        r"(?::[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127})?$"
    )

    return bool(re.fullmatch(pattern, image_tag))


# ---------------------------------------------------------
# Load available analysis runs
# ---------------------------------------------------------

runs = discover_runs()

if not runs:
    st.warning(
        "No usable analysis runs found. Complete Repository "
        "Analysis and generate a Dockerfile first."
    )
    st.stop()

run_labels = {
    run_dir.name: run_dir
    for run_dir in runs
}

preferred_run = st.session_state.get(
    "gitcontainer_run_dir"
)

default_index = 0

if preferred_run:
    preferred_name = Path(preferred_run).name

    if preferred_name in run_labels:
        default_index = list(run_labels.keys()).index(
            preferred_name
        )

selected_run_id = st.selectbox(
    "Select repository analysis run",
    options=list(run_labels.keys()),
    index=default_index,
)

run_dir = run_labels[selected_run_id]


# ---------------------------------------------------------
# Load selected run artifacts
# ---------------------------------------------------------

try:
    metadata = load_json(run_dir / "metadata.json")
    profile_data = load_json(run_dir / "profile.json")
    validation = load_json(run_dir / "validation.json")

    profile = RepoProfile.model_validate(profile_data)

    repo_dir = recover_repo_dir(run_dir, metadata)

    generated_dockerfile_path = (
        run_dir / "Dockerfile.generated"
    )

    dockerfile = generated_dockerfile_path.read_text(
        encoding="utf-8"
    )

except Exception as exc:
    st.error(f"Unable to load analysis run: {exc}")
    st.stop()


# ---------------------------------------------------------
# Repository information
# ---------------------------------------------------------

st.divider()
st.subheader("Repository information")

col1, col2, col3 = st.columns(3)

with col1:
    st.metric("Language", profile.language)

with col2:
    st.metric(
        "Framework",
        profile.framework or "Not detected",
    )

with col3:
    st.metric(
        "Exposed port",
        profile.exposed_port or "Not specified",
    )

st.caption(f"Repository: {metadata.get('repo_url', 'Unknown')}")
st.caption(f"Run ID: {selected_run_id}")

with st.expander("Repository paths"):
    st.code(str(repo_dir))
    st.code(str(generated_dockerfile_path))


# ---------------------------------------------------------
# Dockerfile validation
# ---------------------------------------------------------

st.divider()
st.subheader("Dockerfile pre-build validation")

version_ok, version_message = validate_python_version(
    dockerfile,
    profile,
    validation,
)

if version_ok:
    st.success(version_message)
else:
    st.error(version_message)

with st.expander("Preview generated Dockerfile"):
    st.code(dockerfile, language="dockerfile")

if not version_ok:
    st.warning(
        "Build blocked. Correct the Dockerfile using "
        "Dockerfile Generator before continuing."
    )
    st.stop()


# ---------------------------------------------------------
# Build configuration
# ---------------------------------------------------------

st.divider()
st.subheader("Build configuration")

default_image_name = (
    f"gitcontainer-{selected_run_id.lower()}"
)

col1, col2 = st.columns(2)

with col1:
    image_name = st.text_input(
        "Image name",
        value=default_image_name,
        help="Use lowercase letters, numbers, and separators.",
    )

with col2:
    image_tag_version = st.text_input(
        "Image tag",
        value="v1",
    )

image_tag = f"{image_name}:{image_tag_version}"

st.code(image_tag)

if not validate_image_tag(image_tag):
    st.error("Invalid Docker image name or tag.")
    st.stop()


# ---------------------------------------------------------
# LLM configuration for automatic repair
# ---------------------------------------------------------

st.divider()
st.subheader("Automatic Dockerfile repair")

st.caption(
    "The LLM is used only if a Docker build fails and "
    "a repair attempt is required."
)

provider = st.selectbox(
    "LLM provider",
    options=["groq", "gemini"],
    index=0,
)

api_key = st.text_input(
    f"{provider.upper()} API key (optional if configured in .env)",
    type="password",
    help="Leave empty to use the API key from your environment.",
)

try:
    overrides = {"LLM_PROVIDER": provider}

    if api_key.strip():
        overrides[f"{provider.upper()}_API_KEY"] = api_key.strip()

    settings = load_settings(overrides=overrides)

except Exception as exc:
    st.error(f"Configuration error: {exc}")
    st.stop()


# ---------------------------------------------------------
# Build settings
# ---------------------------------------------------------

with st.expander("Advanced build settings"):
    st.write(
        f"Maximum build retries: "
        f"{settings.max_build_retries}"
    )

    st.write(
        f"Build timeout: "
        f"{settings.build_timeout_seconds} seconds"
    )

    st.write(
        f"Build without network: "
        f"{settings.build_no_network}"
    )

    st.caption(
        "These settings are loaded from your existing .env "
        "configuration."
    )


# ---------------------------------------------------------
# Existing build result
# ---------------------------------------------------------

build_dir = run_dir / "build"
build_result_path = build_dir / "build_result.json"

if build_result_path.exists():
    try:
        previous_result = load_json(build_result_path)

        st.divider()
        st.subheader("Previous build result")

        if previous_result.get("success"):
            st.success("Previous Docker build succeeded.")
        else:
            st.warning("Previous Docker build failed.")

        st.write(
            "Image tag:",
            previous_result.get("image_tag"),
        )

        st.write(
            "Image ID:",
            previous_result.get("image_id") or "Unavailable",
        )

        st.write(
            "Build duration:",
            f"{previous_result.get('duration_seconds', 0):.1f} seconds",
        )

    except Exception:
        st.warning("Previous build result could not be read.")


# ---------------------------------------------------------
# Docker image build
# ---------------------------------------------------------

st.divider()
st.subheader("Build Docker image")

st.info(
    "The build engine may modify the cloned repository's "
    "Dockerfile during automatic repair. The existing file "
    "will be backed up and restored after the build."
)

if st.button(
    "Build Docker Image",
    type="primary",
    use_container_width=True,
):

    build_dir.mkdir(parents=True, exist_ok=True)

    attempts_dir = build_dir / "attempts"
    attempts_dir.mkdir(parents=True, exist_ok=True)

    repo_dockerfile = repo_dir / "Dockerfile"

    original_exists = repo_dockerfile.exists()
    original_content = (
        repo_dockerfile.read_bytes()
        if original_exists
        else None
    )

    build_started = time.monotonic()
    outcome = None
    build_error = None
    image_id = None

    try:
        llm = _build_llm(provider, api_key)

        with st.spinner(
            "Building Docker image. Automatic repair "
            "will run if the build fails..."
        ):

            outcome = build_with_repair(
                repo_dir=repo_dir,
                profile=profile,
                initial_dockerfile=dockerfile,
                image_tag=image_tag,
                attempts_dir=attempts_dir,
                settings=settings,
                llm=llm,
            )

        if outcome.success:
            inspect_result = docker_run(
                settings,
                [
                    "image",
                    "inspect",
                    image_tag,
                    "--format",
                    "{{.Id}}",
                ],
                timeout=30,
                capture=True,
            )

            if inspect_result.exit_code == 0:
                image_id = inspect_result.stdout.strip()

        else:
            build_error = (
                "Docker image build failed after "
                f"{len(outcome.attempts)} attempt(s)."
            )

    except Exception as exc:
        build_error = str(exc)

    finally:
        # Restore original repository Dockerfile.
        if original_exists:
            repo_dockerfile.write_bytes(original_content)
        elif repo_dockerfile.exists():
            repo_dockerfile.unlink()

    duration = time.monotonic() - build_started

    success = bool(outcome and outcome.success)

    final_dockerfile = (
        outcome.final_dockerfile
        if outcome
        else dockerfile
    )

    # Save final Dockerfile separately.
    (build_dir / "Dockerfile.final").write_text(
        final_dockerfile,
        encoding="utf-8",
    )

    # Save every build attempt.
    attempts_data = []

    if outcome:
        for attempt in outcome.attempts:
            attempts_data.append({
                "index": attempt.index,
                "exit_code": attempt.exit_code,
                "duration_seconds": attempt.duration_seconds,
                "error_tail": attempt.error_tail,
                "dockerfile": attempt.dockerfile,
            })

    result_data = {
        "run_id": selected_run_id,
        "repo_url": metadata.get("repo_url"),
        "image_tag": image_tag if success else None,
        "image_id": image_id,
        "success": success,
        "duration_seconds": round(duration, 2),
        "attempt_count": len(attempts_data),
        "attempts": attempts_data,
        "final_dockerfile": str(
            build_dir / "Dockerfile.final"
        ),
        "error": build_error,
        "provider": provider,
        "created_at": datetime.now(
            timezone.utc
        ).isoformat(),
    }

    (build_dir / "build_result.json").write_text(
        json.dumps(result_data, indent=2),
        encoding="utf-8",
    )

    # Save a readable build summary.
    summary = [
        f"Success: {success}",
        f"Image tag: {image_tag if success else 'Not created'}",
        f"Image ID: {image_id or 'Unavailable'}",
        f"Duration: {duration:.2f} seconds",
        f"Attempts: {len(attempts_data)}",
        f"Error: {build_error or 'None'}",
    ]

    (build_dir / "build_summary.txt").write_text(
        "\n".join(summary),
        encoding="utf-8",
    )

    # Save complete output logs from every attempt.
    combined_logs = []

    for log_file in sorted(attempts_dir.glob("*-output.log")):
        combined_logs.append(
            f"\n\n========== {log_file.name} ==========\n"
        )
        combined_logs.append(
            log_file.read_text(
                encoding="utf-8",
                errors="replace",
            )
        )

    (build_dir / "all_build_logs.txt").write_text(
        "".join(combined_logs),
        encoding="utf-8",
    )

    # -----------------------------------------------------
    # Display build result
    # -----------------------------------------------------

    st.divider()
    st.subheader("Build result")

    if success:
        st.success("Docker image built successfully!")

        col1, col2, col3 = st.columns(3)

        with col1:
            st.metric("Build status", "SUCCESS")

        with col2:
            st.metric(
                "Duration",
                f"{duration:.1f}s",
            )

        with col3:
            st.metric(
                "Attempts",
                len(attempts_data),
            )

        st.write("**Image tag**")
        st.code(image_tag)

        st.write("**Image ID**")
        st.code(image_id or "Image ID inspection unavailable")

        st.session_state["gitcontainer_image_tag"] = image_tag
        st.session_state["gitcontainer_image_id"] = image_id
        st.session_state["gitcontainer_build_run_id"] = selected_run_id

    else:
        st.error(build_error or "Docker build failed.")

        st.write("Build logs and attempt history have been saved.")

    # -----------------------------------------------------
    # Attempt history
    # -----------------------------------------------------

    if attempts_data:
        st.subheader("Build attempt history")

        for attempt in attempts_data:
            status = (
                "Success"
                if attempt["exit_code"] == 0
                else "Failed"
            )

            with st.expander(
                f"Attempt {attempt['index']} — {status}"
            ):
                st.write(
                    f"Exit code: {attempt['exit_code']}"
                )

                st.write(
                    f"Duration: "
                    f"{attempt['duration_seconds']:.2f} seconds"
                )

                if attempt["error_tail"]:
                    st.text(attempt["error_tail"])

                st.code(
                    attempt["dockerfile"],
                    language="dockerfile",
                )

    st.info(
        f"Build artifacts saved in: {build_dir}"
    )


# ---------------------------------------------------------
# Persistent build history
# ---------------------------------------------------------

if build_result_path.exists():

    st.divider()
    st.subheader("Saved build logs")

    if st.button("View saved build logs"):
        log_path = build_dir / "all_build_logs.txt"

        if log_path.exists():
            st.text_area(
                "Docker build output",
                value=log_path.read_text(
                    encoding="utf-8",
                    errors="replace",
                ),
                height=350,
            )
        else:
            st.info("No saved build logs found.")

    st.caption(
        f"Build artifacts: {build_dir}"
    )
