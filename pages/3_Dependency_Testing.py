import json
import re
from pathlib import Path

import streamlit as st

from autodock.config import load_settings
from autodock.dependency_tester import test_dependencies


PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT / "output" / "analysis"

st.set_page_config(
    page_title="Gitcontainer | Dependency Testing",
    page_icon="🧪",
    layout="wide",
)

st.title("Dependency Testing")
st.caption(
    "Assess declared package compatibility and verify dependency installation "
    "inside a temporary Docker container."
)


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _active_run():
    """Resolve the analysis run selected on the Repository Analysis page."""
    run_dir_value = st.session_state.get("gitcontainer_run_dir")
    if not run_dir_value:
        return None, {}, {}, {}

    run_dir = Path(run_dir_value).resolve()
    try:
        run_dir.relative_to(OUTPUT_ROOT.resolve())
    except ValueError:
        st.error("The active analysis folder is outside the expected output directory.")
        return None, {}, {}, {}

    profile = _read_json(run_dir / "profile.json")
    validation = _read_json(run_dir / "validation.json")
    metadata = _read_json(run_dir / "metadata.json")
    return run_dir, profile, validation, metadata


run_dir, profile_data, validation_data, metadata = _active_run()

if run_dir is None or not profile_data or not validation_data:
    st.info(
        "No active repository analysis was found. Open Repository Analysis, "
        "analyze a GitHub repository, and then return to this page."
    )
    st.stop()

repo_url = metadata.get("repo_url") or st.session_state.get(
    "gitcontainer_repo", "Unknown"
)
repo_dir_value = st.session_state.get("gitcontainer_repo_dir")
repo_dir = Path(repo_dir_value).resolve() if repo_dir_value else None

st.markdown(f"**Repository:** [{repo_url}]({repo_url})")
st.caption(f"Analysis run: {metadata.get('run_id', run_dir.name)}")

        # Python version recommendation
recommendation = validation_data.get(
    "evidence", {}
).get("python_version_recommendation", {})

if recommendation:
    st.subheader("Python Version Recommendation")

    recommended = recommendation.get("recommended_version")

    if recommended:
        st.metric(
            "Recommended Python Version",
            recommended,
        )

        st.write(
            "**Selected Source:**",
            recommendation.get("selected_source", "Unknown"),
        )

        st.info(recommendation.get("reason", ""))

        if recommendation.get("conflict_detected"):
            st.warning(
                "Different Python versions were detected "
                "in the repository. Review the conflict "
                "before deployment."
            )
    else:
        st.warning(recommendation.get("reason", "No version recommendation available."))

# Dependency compatibility report
compatibility = validation_data.get(
    "evidence", {}
).get("dependency_compatibility", {})

if compatibility:
    st.subheader("Dependency Compatibility")

    python_version = compatibility.get("python_version", "Unknown")
    st.write(f"**Target Python Version:** {python_version}")

    status = compatibility.get("status", "unknown")

    if status == "compatible":
        st.success("All assessed packages passed the configured Python-version checks.")
    elif status == "review":
        st.warning("Some packages require compatibility review.")
    else:
        st.info("Compatibility assessment is partial or incomplete.")

    results = compatibility.get("results", [])

    if results:
        st.dataframe(
            results,
            use_container_width=True,
            hide_index=True,
        )

    st.caption(compatibility.get("summary", ""))



# Static dependency compatibility report
compatibility = validation_data.get(
    "evidence", {}
).get("dependency_compatibility", {})

if compatibility:
    st.subheader("Static Dependency Compatibility")
    python_version = compatibility.get("python_version", "Unknown")
    st.write(f"**Target Python Version:** {python_version}")

    status = compatibility.get("status", "unknown")
    if status == "compatible":
        st.success(
            "All assessed packages passed the configured Python-version checks."
        )
    elif status == "review":
        st.warning("Some packages require compatibility review.")
    else:
        st.info("Compatibility assessment is partial or incomplete.")

    results = compatibility.get("results", [])
    if results:
        st.dataframe(results, use_container_width=True, hide_index=True)
    st.caption(compatibility.get("summary", ""))

st.divider()
st.subheader("Docker Dependency Installation Test")
st.caption(
    "Installs accepted requirements in a temporary, resource-limited Docker "
    "container and runs pip check. Internet access is required."
)

if not repo_dir or not repo_dir.is_dir():
    st.error(
        "The cloned repository folder is unavailable in this session. "
        "Run Repository Analysis again before testing dependencies."
    )
    st.stop()

evidence = validation_data.get("evidence", {})
version_recommendation = evidence.get("python_version_recommendation", {})
recommended_version = version_recommendation.get("recommended_version")

if not recommended_version:
    base_image_hint = profile_data.get("base_image_hint") or ""
    match = re.search(r"python:(\d+\.\d+)", base_image_hint)
    recommended_version = match.group(1) if match else "3.10"

python_image = f"python:{recommended_version}-slim"
st.write(f"**Test image:** `{python_image}`")

if st.button(
    "Run Docker Dependency Test",
    type="primary",
    use_container_width=True,
):
    with st.spinner(
        "Installing repository dependencies in an isolated Docker container..."
    ):
        try:
            dependency_result = test_dependencies(
                repo_dir=repo_dir,
                settings=load_settings(),
                python_image=python_image,
            )
            result_data = {
                "run_id": metadata.get("run_id", run_dir.name),
                "ok": dependency_result.ok,
                "status": dependency_result.status,
                "detail": dependency_result.detail,
                "duration_seconds": dependency_result.duration_seconds,
                "output_tail": dependency_result.output_tail,
                "checked_file": dependency_result.checked_file,
                "rejected_lines": dependency_result.rejected_lines or [],
                "python_image": python_image,
            }
        except Exception as exc:
            result_data = {
                "run_id": metadata.get("run_id", run_dir.name),
                "ok": False,
                "status": "error",
                "detail": str(exc),
                "python_image": python_image,
            }

        st.session_state["gitcontainer_dependency_test"] = result_data
        (run_dir / "dependency_test.json").write_text(
            json.dumps(result_data, indent=2),
            encoding="utf-8",
        )

dependency_data = st.session_state.get("gitcontainer_dependency_test")
current_run_id = metadata.get("run_id", run_dir.name)
if not dependency_data or dependency_data.get("run_id") != current_run_id:
    dependency_data = _read_json(run_dir / "dependency_test.json")

if dependency_data:
    status = dependency_data.get("status", "unknown")
    if dependency_data.get("ok"):
        st.success(
            f"Dependency test passed: {dependency_data.get('detail', '')}"
        )
    elif status == "rejected":
        st.warning(
            f"Dependency test not run: {dependency_data.get('detail', '')}"
        )
    else:
        st.error(
            f"Dependency test {status}: {dependency_data.get('detail', '')}"
        )

    duration = dependency_data.get("duration_seconds")
    if duration is not None:
        st.metric("Installation Test Duration", f"{duration:.1f} seconds")

    rejected_lines = dependency_data.get("rejected_lines", [])
    if rejected_lines:
        with st.expander("Unsupported requirements lines"):
            for rejected_line in rejected_lines:
                st.code(rejected_line)

    output_tail = dependency_data.get("output_tail")
    if output_tail:
        with st.expander("View Dependency Installation Logs"):
            st.code(output_tail, language="text")
else:
    st.info("No Docker dependency test has been run for this analysis yet.")
