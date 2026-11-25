import json
from pathlib import Path

import streamlit as st

from autodock.generate import generate_dockerfile, UnsafeDockerfileError
from autodock.models import RepoProfile
from autodock.web import _build_llm

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT / "output" / "analysis"

st.set_page_config(
    page_title="Gitcontainer | Dockerfile Generator",
    page_icon="🐳",
    layout="wide",
)

st.title("Dockerfile Generator")
st.caption(
    "Generate a Dockerfile from the validated repository profile, review it, "
    "and save it as a separate deployment artifact."
)


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


run_dir_value = st.session_state.get("gitcontainer_run_dir")
if not run_dir_value:
    st.info(
        "No active repository analysis was found. Open Repository Analysis, "
        "analyze a GitHub repository, and then return to this page."
    )
    st.stop()

run_dir = Path(run_dir_value).resolve()
try:
    run_dir.relative_to(OUTPUT_ROOT.resolve())
except ValueError:
    st.error("The active analysis folder is outside the expected output directory.")
    st.stop()

profile_data = st.session_state.get("gitcontainer_profile") or _read_json(
    run_dir / "profile.json"
)
# Load the deterministic validation report.
validation_data = _read_json(run_dir / "validation.json")

# Prefer the validated Python version over the original AI recommendation.
version_recommendation = validation_data.get(
    "evidence", {}
).get("python_version_recommendation", {})

recommended_version = version_recommendation.get("recommended_version")

# Override the AI profile's potentially outdated base image hint.
if recommended_version and profile_data:
    profile_data = dict(profile_data)
    profile_data["base_image_hint"] = (
        f"python:{recommended_version}-slim"
    )
if not profile_data:
    st.error("The repository profile could not be loaded. Run Repository Analysis again.")
    st.stop()

metadata = _read_json(run_dir / "metadata.json")
repo_url = metadata.get("repo_url") or st.session_state.get(
    "gitcontainer_repo", "Unknown"
)
run_id = metadata.get("run_id", run_dir.name)

st.markdown(f"**Repository:** [{repo_url}]({repo_url})")
st.caption(f"Analysis run: {run_id}")

if recommended_version:
    st.info(
        f"Validated Python version: {recommended_version}. "
        "This version will be used as the Dockerfile base-image recommendation."
    )
else:
    st.warning(
        "No validated Python version was found. "
        "The original profile base-image hint will be used."
    )

st.subheader("Generation Configuration")
col1, col2 = st.columns(2)
with col1:
    provider = st.selectbox("LLM Provider", ["groq", "gemini"], index=0)
with col2:
    api_key = st.text_input(
        "API Key (optional if configured in .env)",
        type="password",
    )

with st.expander("Review repository profile"):
    st.json(profile_data)

if st.button("Generate Dockerfile", type="primary", use_container_width=True):
    try:
        profile_object = RepoProfile.model_validate(profile_data)

    # Enforce the validated Python version.
        if recommended_version and profile_object.language.lower() == "python":
            profile_object.base_image_hint = f"python:{recommended_version}-slim"

        with st.spinner("Generating Dockerfile and running safety checks..."):
            llm = _build_llm(provider, api_key)
            generated_text = generate_dockerfile(profile_object, llm)

        generated_path = run_dir / "Dockerfile.generated"
        generated_path.write_text(generated_text, encoding="utf-8")

        st.session_state["gitcontainer_generated_dockerfile"] = generated_text
        st.session_state["gitcontainer_generated_dockerfile_path"] = str(generated_path)
        st.session_state["gitcontainer_generated_dockerfile_run_id"] = run_id

        st.success("Dockerfile generated and passed the existing safety checks.")

    except UnsafeDockerfileError as exc:
        st.session_state.pop("gitcontainer_generated_dockerfile", None)
        st.error(f"Generated Dockerfile rejected by safety checks: {exc}")

    except Exception as exc:
        st.error(f"Dockerfile generation failed: {exc}")

generated_text = st.session_state.get("gitcontainer_generated_dockerfile")
if st.session_state.get("gitcontainer_generated_dockerfile_run_id") != run_id:
    generated_text = None

saved_path = run_dir / "Dockerfile.generated"
if not generated_text and saved_path.is_file():
    generated_text = saved_path.read_text(encoding="utf-8")
    st.session_state["gitcontainer_generated_dockerfile"] = generated_text
    st.session_state["gitcontainer_generated_dockerfile_path"] = str(saved_path)
    st.session_state["gitcontainer_generated_dockerfile_run_id"] = run_id

if generated_text:
    st.divider()
    st.subheader("Generated Dockerfile")
    st.code(generated_text, language="dockerfile")
    st.download_button(
        "Download Dockerfile",
        data=generated_text,
        file_name="Dockerfile",
        mime="text/plain",
        use_container_width=True,
    )
    st.caption(f"Saved separately at: {saved_path}")
    st.info(
        "The generated file is saved as Dockerfile.generated. "
        "The repository's original Dockerfile is not overwritten."
    )
else:
    st.info("No Dockerfile has been generated for this analysis run yet.")
