from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

# Gitcontainer workspace overview. Streamlit owns page navigation.
st.set_page_config(
    page_title="Gitcontainer | Overview",
    page_icon="🐳",
    layout="wide",
    initial_sidebar_state="expanded",
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ANALYSIS_ROOT = PROJECT_ROOT / "output" / "analysis"


def read_analysis_history() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not ANALYSIS_ROOT.exists():
        return records
    for metadata_path in ANALYSIS_ROOT.glob("*/metadata.json"):
        try:
            data = json.loads(metadata_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["_folder"] = metadata_path.parent.name
                data["_modified"] = metadata_path.stat().st_mtime
                records.append(data)
        except (OSError, json.JSONDecodeError):
            continue
    return sorted(records, key=lambda item: item["_modified"], reverse=True)


def first_value(record: dict[str, Any], *keys: str, default: str = "") -> str:
    for key in keys:
        value = record.get(key)
        if value is not None and str(value).strip():
            return str(value)
    return default


st.markdown(
    """
    <style>
      .block-container {padding-top: 2rem; padding-bottom: 3rem; max-width: 1440px;}
      [data-testid="stSidebar"] {border-right: 1px solid rgba(120,130,150,.18);}
      .hero {
        padding: 30px 32px; border-radius: 18px;
        background: linear-gradient(120deg, #14213d 0%, #203f78 58%, #315bea 100%);
        color: white; margin: 8px 0 24px 0;
      }
      .hero-eyebrow {font-size: 12px; letter-spacing: 1.5px; font-weight: 700; opacity: .78;}
      .hero h1 {font-size: 32px; line-height: 1.2; margin: 10px 0; color: white;}
      .hero p {font-size: 15px; line-height: 1.65; max-width: 760px; margin: 0; color: #e4ebff;}
      .feature-card {
        min-height: 170px; height: 100%; padding: 20px;
        border: 1px solid rgba(120,130,150,.25); border-radius: 14px;
        background: var(--secondary-background-color);
      }
      .feature-icon {font-size: 24px; margin-bottom: 10px;}
      .feature-title {font-size: 16px; font-weight: 700; margin-bottom: 7px;}
      .feature-copy {font-size: 13px; line-height: 1.6; opacity: .78;}
      .status-note {
        border: 1px solid rgba(120,130,150,.25); border-radius: 12px;
        padding: 15px 17px; background: var(--secondary-background-color);
        font-size: 13px; line-height: 1.6;
      }
      div[data-testid="stMetric"] {
        border: 1px solid rgba(120,130,150,.22);
        padding: 15px 17px; border-radius: 12px;
        background: var(--secondary-background-color);
      }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="hero">
      <div class="hero-eyebrow">GITCONTAINER WORKSPACE</div>
      <h1>From repository to a running container.</h1>
      <p>
        Analyze an unfamiliar GitHub repository, discover its technology stack
        and deployment requirements, then move toward a reproducible,
        verified container workflow.
      </p>
    </div>
    """,
    unsafe_allow_html=True,
)

st.markdown("### Workspace overview")
st.caption("Start repository analysis and review the work Gitcontainer has actually recorded.")

history = read_analysis_history()
latest = history[0] if history else None

m1, m2, m3 = st.columns(3)
m1.metric("Repositories analyzed", len(history))
m2.metric("Latest analysis", "Available" if latest else "Not started")
m3.metric("Build & runtime runs", "Not connected")

st.markdown("")
left, right = st.columns([1.35, 1], gap="large")

with left:
    st.markdown("### Start here")
    st.markdown(
        """
        Use **Repository Analysis** to submit a GitHub URL. Gitcontainer will
        clone the repository and inspect its files to infer:

        - Programming language and framework
        - Dependency and package manager
        - Installation and startup commands
        - Application port and required environment variables
        """
    )
    st.page_link(
        "pages/2_Repository_Analysis.py",
        label="Open Repository Analysis",
        icon="🔍",
        use_container_width=True,
    )

with right:
    st.markdown("### Current project status")
    st.markdown(
        """
        <div class="status-note">
          <strong>Repository analysis</strong><br/>
          Uses the existing analysis functionality through the Gitcontainer
          analysis page.
          <br/><br/>
          <strong>Docker build and repair</strong><br/>
          Dashboard integration is not enabled yet. No build success is claimed.
          <br/><br/>
          <strong>Runtime verification</strong><br/>
          Dashboard integration is not enabled yet. No application health result
          is claimed.
        </div>
        """,
        unsafe_allow_html=True,
    )

st.markdown("---")
st.markdown("### Gitcontainer workflow")
st.caption("The intended workflow. Each stage will show live results as it is connected.")

c1, c2, c3 = st.columns(3, gap="medium")
with c1:
    st.markdown(
        """
        <div class="feature-card">
          <div class="feature-icon">🧠</div>
          <div class="feature-title">1. Repository intelligence</div>
          <div class="feature-copy">
            Inspect repository files and identify languages, frameworks,
            dependencies, entry points, commands and configuration clues.
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with c2:
    st.markdown(
        """
        <div class="feature-card">
          <div class="feature-icon">🐳</div>
          <div class="feature-title">2. Container generation & repair</div>
          <div class="feature-copy">
            Generate Docker configuration, build an image, inspect failures
            and attempt controlled repairs when a build fails.
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with c3:
    st.markdown(
        """
        <div class="feature-card">
          <div class="feature-icon">🩺</div>
          <div class="feature-title">3. Runtime verification</div>
          <div class="feature-copy">
            Start the container and check whether the application remains
            available and responds on its expected port.
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

st.markdown("---")
st.markdown("### Recent repository analyses")

if not history:
    st.info(
        "No saved repository analyses were found yet. Start with Repository Analysis; "
        "saved records will appear here when available."
    )
else:
    rows = []
    for record in history[:8]:
        repo = first_value(
            record, "repo_url", "repository_url", "url", "repo",
            default=record["_folder"],
        )
        status = first_value(record, "status", "result", default="Analysis saved")
        saved = datetime.fromtimestamp(record["_modified"]).strftime("%d %b %Y, %I:%M %p")
        rows.append({"Repository": repo, "Status": status, "Saved": saved})
    st.dataframe(rows, use_container_width=True, hide_index=True)

st.markdown("---")
st.caption(
    "This overview displays saved analysis metadata only. Build, repair, runtime "
    "verification and benchmark metrics will appear after those workflows are connected."
)
