
import json
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st

from autodock.analyze import analyze
from autodock.ingest import clone_repo
from autodock.web import _build_llm
from autodock.profile_validator import validate_profile
PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT / "output" / "analysis"

st.set_page_config(
    page_title="Gitcontainer | Repository Analysis",
    page_icon="🔍",
    layout="wide",
)

st.title("Repository Analysis")
st.caption("Analyze a repository and discover its deployment requirements.")

# LLM configuration
st.subheader("LLM Configuration")

col1, col2 = st.columns(2)

with col1:
    provider = st.selectbox(
        "LLM Provider",
        ["groq", "gemini"],
        index=0,
    )

with col2:
    api_key = st.text_input(
        "API Key (optional if configured in .env)",
        type="password",
    )

st.divider()

# Repository input
st.subheader("Repository")

repo_url = st.text_input(
    "GitHub Repository URL",
    placeholder="https://github.com/username/repository",
)

analyze_button = st.button(
    "Analyze Repository",
    type="primary",
    use_container_width=True,
)


def validate_github_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
        parts = [part for part in parsed.path.split("/") if part]

        return (
            parsed.scheme == "https"
            and parsed.hostname in {"github.com", "www.github.com"}
            and len(parts) >= 2
        )
    except Exception:
        return False


if analyze_button:
    if not repo_url.strip():
        st.error("Please enter a GitHub repository URL.")

    elif not validate_github_url(repo_url):
        st.error("Please enter a valid HTTPS GitHub repository URL.")

    else:
        run_id = (
            datetime.now().strftime("%Y%m%d-%H%M%S")
            + "-"
            + uuid.uuid4().hex[:6]
        )

        st.session_state.pop("gitcontainer_dependency_test", None)
        run_dir = OUTPUT_ROOT / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        try:
            with st.spinner("Cloning repository..."):
                repo_dir = clone_repo(
                    repo_url.strip(),
                    run_dir / "clones",
                )

            with st.spinner("Analyzing repository with AI..."):
                llm = _build_llm(provider, api_key)
                profile = analyze(repo_dir, llm)

            with st.spinner("Validating AI analysis against repository evidence..."):
                validation_result = validate_profile(repo_dir, profile)


            profile_path = run_dir / "profile.json"
            profile_path.write_text(
                profile.model_dump_json(indent=2),
                encoding="utf-8",
            )
            validation_path = run_dir / "validation.json"

            validation_path.write_text(
                json.dumps(validation_result, indent=2),
                encoding="utf-8",
            )

            metadata = {
                "run_id": run_id,
                "repo_url": repo_url.strip(),
                "repo_dir": str(repo_dir.resolve()),
                "provider": provider,
                "stage": "analysis",
            }

            (run_dir / "metadata.json").write_text(
                json.dumps(metadata, indent=2),
                encoding="utf-8",
            )

            st.session_state["gitcontainer_profile"] = (
                profile.model_dump()
            )
            st.session_state["gitcontainer_repo"] = repo_url.strip()
            st.session_state["gitcontainer_repo_dir"] = str(repo_dir)
            st.session_state["gitcontainer_run_dir"] = str(run_dir)
            # Store validation results
            st.session_state["gitcontainer_validation"] = validation_result
            st.success("Repository analysis completed!")

        except Exception as exc:
            st.error(f"Analysis failed: {exc}")

# Display actual analysis results
profile_data = st.session_state.get("gitcontainer_profile")

if profile_data:
    st.divider()
    st.header("Analysis Results")

    # Display deterministic validation results
    validation_data = st.session_state.get("gitcontainer_validation")

    if validation_data:
        st.subheader("Repository Validation")

        summary = validation_data.get("summary", {})

        col1, col2, col3 = st.columns(3)

        col1.metric("Passed", summary.get("passed", 0))
        col2.metric("Warnings", summary.get("warnings", 0))
        col3.metric("Failed", summary.get("failed", 0))

        if validation_data.get("valid"):
            if summary.get("warnings", 0) > 0:
                st.warning(
                    "Validation completed with warnings. "
                    "Review these before deployment."
                )
            else:
                st.success("All validation checks passed.")
        else:
            st.error("Critical validation errors detected.")

        st.markdown("**Individual Checks**")

        checks = validation_data.get("checks", [])

        if checks:
            st.dataframe(
                checks,
                use_container_width=True,
                hide_index=True,
            )

        warnings = validation_data.get("warnings", [])

        if warnings:
            with st.expander("View Validation Warnings", expanded=True):
                for warning in warnings:
                    st.warning(warning)

        errors = validation_data.get("errors", [])

        if errors:
            with st.expander("View Validation Errors", expanded=True):
                for error in errors:
                    st.error(error)

        with st.expander("View Repository Evidence"):
            st.json(validation_data.get("evidence", {}))

    st.write(
        f"**Repository:** "
        f"{st.session_state['gitcontainer_repo']}"
    )

    col1, col2, col3 = st.columns(3)

    col1.metric("Language", profile_data.get("language") or "Unknown")
    col2.metric("Framework", profile_data.get("framework") or "Not detected")
    col3.metric("Port", profile_data.get("exposed_port") or "Not detected")

    st.subheader("Technology Stack")

    st.write("**Package Manager:**", profile_data.get("package_manager") or "Not detected")
    st.write("**Base Image:**", profile_data.get("base_image_hint") or "Not detected")

    st.subheader("Deployment Commands")

    st.write("**Install Command**")
    st.code(profile_data.get("install_command") or "Not detected")

    st.write("**Build Command**")
    st.code(profile_data.get("build_command") or "Not required / not detected")

    st.write("**Run Command**")
    st.code(profile_data.get("run_command") or "Not detected")

    st.subheader("Environment Variables")

    env_vars = profile_data.get("env_vars", [])

    if env_vars:
        for variable in env_vars:
            st.code(variable)
    else:
        st.info("No environment variables detected.")

    st.subheader("External Services")

    services = profile_data.get("services", [])

    if services:
        st.dataframe(services, use_container_width=True)
    else:
        st.info("No external services detected.")

    st.subheader("Analysis Notes")
    st.write(profile_data.get("notes") or "No additional notes.")

    with st.expander("View Complete RepoProfile JSON"):
        st.json(profile_data)

    st.caption(
        "Analysis artifacts saved at: "
        + st.session_state["gitcontainer_run_dir"]
    )
