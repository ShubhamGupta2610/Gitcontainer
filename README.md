
# Gitcontainer

<p align="center">
  <strong>AI-assisted GitHub repository analysis, Dockerfile generation, containerization, and runtime verification.</strong>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="Streamlit" src="https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit&logoColor=white">
  <img alt="Docker" src="https://img.shields.io/badge/Containerization-Docker-2496ED?logo=docker&logoColor=white">
  <img alt="AI" src="https://img.shields.io/badge/AI-Gemini%20%7C%20Groq-7B61FF">
</p>

**Gitcontainer (Auto-Dock It)** is an AI-assisted DevOps automation project that helps developers understand and run unfamiliar GitHub repositories. It combines repository inspection, LLM-generated project profiles, deterministic validation, isolated Python dependency testing, Dockerfile generation, image building, and container runtime verification in one Streamlit dashboard.

The central principle is simple: **AI output is a proposal, not a fact.** Gitcontainer validates important AI-generated information against actual repository files before using it in later stages.

---

## Table of Contents

- [Problem Statement](#problem-statement)
- [Project Overview](#project-overview)
- [Key Features](#key-features)
- [System Workflow](#system-workflow)
- [Four Verification Levels](#four-verification-levels)
- [Dashboard Pages](#dashboard-pages)
- [Technology Stack](#technology-stack)
- [Project Architecture](#project-architecture)
- [Getting Started](#getting-started)
- [Configuration](#configuration)
- [Security Considerations](#security-considerations)
- [Current Limitations](#current-limitations)
- [Evaluation and Results](#evaluation-and-results)
- [Future Scope](#future-scope)

---

## Problem Statement

Running an unfamiliar GitHub repository can require significant manual effort. Developers often need to:

- Identify the programming language and framework.
- Understand project dependencies.
- Find the application entry point.
- Identify the correct Python version and execution command.
- Write a suitable Dockerfile.
- Build a Docker image.
- Run and debug the application inside a container.

This process becomes more difficult when repository documentation is incomplete or outdated.

Gitcontainer aims to simplify this process through AI-assisted repository analysis and automated Docker operations, while validating important results through deterministic checks.

## Project Overview

Gitcontainer follows a structured workflow:

1. Clone a GitHub repository.
2. Analyze source files and project configuration.
3. Generate a structured project profile using an LLM.
4. Validate the generated profile against repository evidence.
5. Test supported Python dependencies in an isolated Docker environment.
6. Generate a repository-specific Dockerfile.
7. Build a Docker image.
8. Start and inspect the container.
9. Verify application health where configured.

The project is designed as a proof of concept. It does not claim that every repository or programming language can currently be containerized successfully.

## Key Features

- **GitHub Repository Analysis:** Clone and inspect GitHub repositories.
- **AI-Assisted Analysis:** Use Gemini or Groq models to understand project structure.
- **Profile Validation:** Check AI-generated information against actual repository files.
- **Dependency Testing:** Test supported Python requirements inside Docker.
- **Dockerfile Generation:** Generate a Dockerfile using validated project information.
- **Docker Image Building:** Build images and capture build logs.
- **Container Runtime Verification:** Start containers and inspect their status.
- **Application Health Checks:** Check Docker health status and application reachability where configured.
- **Run History:** Store intermediate outputs and results for debugging.

## System Workflow

```mermaid
flowchart TD
    A[GitHub Repository URL] --> B[Clone Repository]
    B --> C[Analyze Project Files]
    C --> D[AI Repository Analysis]
    D --> E[Generate Structured Profile]
    E --> F[Validate Profile]
    F --> G[Dependency Testing]
    G --> H[Dockerfile Generation]
    H --> I[Docker Image Building]
    I --> J[Container Startup]
    J --> K[Runtime Verification]
    K --> L[Application Health Check]
    L --> M[Save Results and Logs]
```

## Four Verification Levels

Gitcontainer separates verification into four levels instead of showing one general success result.

| Level | Verification | Purpose |
|---|---|---|
| L1 | Dependency Installability | Check whether supported dependencies install successfully and pass `pip check`. |
| L2 | Image Build | Verify whether Docker can build an image using the generated Dockerfile. |
| L3 | Container Startup | Check whether the container starts and remains running. |
| L4 | Application Health | Check Docker health status and application reachability where configured. |

Each level can fail independently. For example, an image may build successfully while the application fails during startup.

## Dashboard Pages

The Streamlit dashboard contains six main pages.

| Page | Description |
|---|---|
| Gitcontainer Dashboard | Displays project overview, run information, and analysis history. |
| Repository Analysis | Clones GitHub repositories, performs AI analysis, and validates project profiles. |
| Dependency Testing | Tests supported Python dependencies in an isolated Docker environment. |
| Dockerfile Generator | Generates a Dockerfile using validated repository information. |
| Docker Image Builder | Builds Docker images and displays build logs and attempts. |
| Container Runtime Verification | Starts containers and checks their runtime and health status. |

## Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.10+ | Main programming language |
| Streamlit | Web dashboard and user interface |
| Pydantic | Structured data models and validation |
| Docker | Dependency testing, image building, and container execution |
| Git | Repository cloning |
| Gemini API | AI-assisted repository analysis |
| Groq API | AI-assisted repository analysis |
| Python Subprocess | Executing Git and Docker commands |
| python-dotenv | Environment configuration |
| JSON | Storing intermediate results and run artifacts |
| pip / pip check | Python dependency installation and consistency checks |

## Project Architecture

The project uses a modular Python architecture.

| Module | Responsibility |
|---|---|
| `models.py` | Defines Pydantic schemas such as repository profiles and run results. |
| `pipeline.py` | Coordinates the different workflow stages. |
| `profile_validator.py` | Validates AI-generated profile information against repository evidence. |
| `dependency_tester.py` | Tests supported Python dependencies in Docker. |
| `build.py` | Handles Docker image building and build logs. |
| `docker_runner.py` | Handles Docker container operations. |
| `streamlit_app.py` | Main Streamlit application. |
| `pages/` | Contains individual dashboard pages. |

### Run Artifacts

Each analysis run stores intermediate information under:

```text
output/
└── analysis/
    └── <run_id>/
        ├── metadata.json
        ├── profile.json
        ├── validation.json
        ├── dependency_test.json
        ├── Dockerfile.generated
        └── build_logs/
```

The exact files depend on which stages have completed.

## Getting Started

### Prerequisites

Before running Gitcontainer, install:

- Python 3.10 or newer
- Git
- Docker Desktop or Docker Engine
- Gemini or Groq API key
- Sufficient disk space for Docker images and dependencies

### 1. Clone the Repository

```powershell
git clone <YOUR-GITCONTAINER-REPOSITORY-URL>
cd <PROJECT-FOLDER>
```

Replace the placeholders with your actual repository URL and folder name.

### 2. Create a Virtual Environment

```powershell
py -3.10 -m venv venv_clean
```

### 3. Activate the Environment

```powershell
.\venv_clean\Scripts\Activate.ps1
```

### 4. Install Dependencies

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 5. Configure Environment Variables

Create or update your `.env` file using the variable names expected by the project's configuration module or `.env.example`.

Example:

```env
GROQ_API_KEY=your_groq_api_key
GEMINI_API_KEY=your_gemini_api_key
```

Use only the credentials and provider settings supported by your configuration. Never commit your actual API keys to GitHub.

### 6. Verify Docker

Make sure Docker Desktop is running.

```powershell
docker version
docker run --rm hello-world
```

### 7. Run Gitcontainer

```powershell
python -m streamlit run streamlit_app.py
```

The dashboard will usually open at:

```text
http://localhost:8501
```

## Configuration

Gitcontainer supports configurable LLM access and Docker settings.

Configuration includes:

- LLM provider and model selection.
- API credentials.
- Docker executable.
- Docker build timeout.
- Maximum retry settings.
- Docker build network.
- Recent run retention.

Refer to the project's configuration module and `.env.example` for the exact supported environment variables and default values.

## Security Considerations

Gitcontainer processes code from external repositories, so repositories must be treated as untrusted input.

The documented dependency-testing stage includes safeguards such as:

- Disposable Docker containers.
- Non-root execution.
- Read-only root filesystem with temporary writable mounts.
- CPU, memory, and process limits.
- No host Docker socket mounted into the dependency-testing container.
- Rejection of unsupported requirement syntax.
- Cleanup of temporary resources.

These measures reduce some risks but do not guarantee complete security. Docker containers share the host kernel, and dependency installation requires network access.

**Important:** Run this proof of concept in a disposable development environment. Do not treat it as a production platform for executing untrusted repositories.

## Current Limitations

- Dependency testing focuses on supported Python requirements.
- Editable local installations such as `-e .` are not supported by the current requirements parser.
- Broad compatibility with other programming languages has not been established.
- Large dependency sets can fail because of disk-space or resource limitations.
- AI-generated profiles may contain incorrect information.
- A successful image build does not guarantee successful application startup.
- A running container does not guarantee complete application functionality.
- Applications requiring databases, external APIs, or message brokers may need additional configuration.
- The complete automatic AI diagnosis-and-repair cycle has not been validated end to end.
- Formal benchmarking has not yet established accuracy, success rates, or time savings.

## Evaluation and Results

The project paper documents qualitative proof-of-concept observations using Docker Desktop on a local development machine.

| Test | Observation |
|---|---|
| Docker Environment | Docker version and `hello-world` tests completed. |
| Dependency Testing | At least one supported dependency set installed successfully and passed `pip check`. |
| Editable Installation | `-e .` was rejected because the parser does not support it. |
| Large Dependency Set | Installation encountered a `No space left on device` error. |
| Dockerfile Generation | A Dockerfile was generated for a Streamlit sample application. |
| Docker Image Build | The sample image was built successfully. |
| Container Startup | The sample container started and was reported as running. |
| Application Health | Docker reported healthy status, and the sample application was reachable through its mapped host port. |

These observations demonstrate a proof of concept, not general compatibility or measured performance.

## Future Scope

The following improvements are planned:

- Support for Node.js, Java, Go, PHP, Ruby, and .NET.
- Better repository analysis and evidence validation.
- Improved dependency compatibility testing.
- Advanced application-level health checks.
- AI-assisted error diagnosis and bounded automatic repair.
- Dockerfile security and policy validation.
- Image vulnerability scanning.
- Better disk-space management and dependency caching.
- Docker Compose support for multi-service applications.
- Container registry and cloud deployment integration.
- Formal benchmarking across different repositories.

These are planned improvements and should not be considered completed features until implemented and tested.

## Academic Context

**Project Title:** Gitcontainer – An AI-Assisted Automated System for Repository Analysis, Dockerfile Generation, Containerization, and Deployment Verification.

**Department:** Computer Science and Information Technology (CSIT)

**Institution:** Acropolis Institute of Technology and Research, Indore.

The project combines AI-assisted repository understanding with deterministic validation and Docker-based verification to create a traceable workflow from GitHub repository to container execution.

---

<p align="center">
  <strong>Gitcontainer — From Repository to Runnable Application.</strong>
</p>
