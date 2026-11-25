"""Read-only deterministic checks for an AI-generated repository profile."""
from __future__ import annotations
import ast
import re
import shlex
from pathlib import Path
from typing import Any


def _read(path: Path, limit: int = 262144) -> str:
    try:
        raw = path.read_bytes()[:limit]

        # Detect UTF-16 using its byte-order mark.
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw.decode("utf-16", errors="replace")

        # Handle UTF-8 BOM and regular UTF-8.
        return raw.decode("utf-8-sig", errors="replace")

    except OSError:
        return ""


def _safe(root: Path, path: Path) -> bool:
    try:
        root = root.resolve(strict=True)
        current = path
        while current != root and root in current.parents:
            if current.is_symlink():
                return False
            current = current.parent
        resolved = path.resolve(strict=True)
        return resolved == root or root in resolved.parents
    except (OSError, RuntimeError):
        return False

def _value(profile: Any, name: str, default: Any = None) -> Any:
    return profile.get(name, default) if isinstance(profile, dict) else getattr(profile, name, default)

def _entrypoint(command: str | None) -> str | None:
    if not command:
        return None
    try:
        tokens = shlex.split(command, posix=False)
    except ValueError:
        tokens = command.split()
    tokens = [t.strip("\"'") for t in tokens]
    for i, token in enumerate(tokens[:-1]):
        if token.lower() == "run" and i > 0 and tokens[i - 1].lower() == "streamlit":
            return tokens[i + 1]
    for i, token in enumerate(tokens[:-1]):
        if Path(token).name.lower() in {"python", "python.exe", "python3", "python3.exe"}:
            if tokens[i + 1].lower().endswith(".py"):
                return tokens[i + 1]
    return None


def _versions(root: Path, profile: Any = None) -> dict[str, str]:
    result = {}

    # Source 1 and 2: Repository configuration files
    for filename in ("runtime.txt", "Dockerfile"):
        path = root / filename

        if not path.is_file() or not _safe(root, path):
            continue

        text = _read(path)

        if filename == "runtime.txt":
            match = re.search(
                r"python[-= ]?(\d+\.\d+(?:\.\d+)?)",
                text,
                re.I,
            )
        else:
            match = re.search(
                r"^\s*FROM\s+(?:--platform=\S+\s+)?python:(\d+\.\d+(?:\.\d+)?)(?:[-@\s]|$)",
                text,
                re.I | re.M,
            )

        if match:
            result[filename] = match.group(1)

    # Source 3: AI-generated base image suggestion
    base_image = _value(profile, "base_image_hint")

    if base_image:
        match = re.search(
            r"python:(\d+\.\d+(?:\.\d+)?)",
            base_image,
            re.I,
        )

        if match:
            result["AI profile"] = match.group(1)

    return result


def _dependency_versions(root: Path) -> dict[str, str]:
    """Extract package version constraints from requirements files."""

    result = {}

    for filename in ("requirements.txt", "requirements-prod.txt"):
        path = root / filename

        if not path.is_file() or not _safe(root, path):
            continue

        for line in _read(path).splitlines():
            line = line.strip()

            if not line or line.startswith(("#", "-", "git+", "http:")):
                continue

            match = re.match(
                r"^\s*([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*(.*)$",
                line,
            )

            if not match:
                continue

            package = re.sub(
                r"[-_.]+", "-", match.group(1)
            ).lower()

            version_specifier = match.group(2).split(";")[0].strip()

            result[package] = version_specifier or "Unpinned"

    return result


def _check_dependency_compatibility(
    dependencies: dict[str, str],
    python_version: str | None,
) -> dict[str, Any]:
    """Check known Python/package compatibility constraints."""

    results = []

    # Initial rules based on known package metadata.
    rules = {
        "numpy": {
            "min_python": (3, 9),
            "max_python": (3, 13),
        },
        "pandas": {
            "min_python": (3, 9),
            "max_python": (3, 13),
        },
        "scikit-learn": {
            "min_python": (3, 9),
            "max_python": (3, 13),
        },
        "streamlit": {
            "min_python": (3, 8),
            "max_python": None,
        },
        "matplotlib": {
            "min_python": (3, 9),
            "max_python": None,
        },
        "seaborn": {
            "min_python": (3, 8),
            "max_python": None,
        },
    }

    if not python_version:
        return {
            "status": "unknown",
            "results": [],
            "summary": "Python version is unavailable.",
        }

    try:
        current_python = tuple(
            int(part) for part in python_version.split(".")[:2]
        )
    except ValueError:
        return {
            "status": "unknown",
            "results": [],
            "summary": "Python version could not be parsed.",
        }

    for package, constraint in dependencies.items():
        rule = rules.get(package)

        if not rule:
            results.append({
                "package": package,
                "constraint": constraint,
                "status": "unknown",
                "detail": "No compatibility rule available.",
            })
            continue

        minimum = rule["min_python"]
        maximum = rule["max_python"]

        compatible = (
            minimum <= current_python
            and (
                maximum is None
                or current_python <= maximum
            )
        )

        results.append({
            "package": package,
            "constraint": constraint,
            "status": "compatible" if compatible else "review",
            "detail": (
                "Within the configured Python version range."
                if compatible
                else "Outside the configured Python version range."
            ),
        })

    statuses = {item["status"] for item in results}

    if "review" in statuses:
        overall = "review"
    elif "unknown" in statuses:
        overall = "partial"
    else:
        overall = "compatible"

    return {
        "status": overall,
        "python_version": python_version,
        "results": results,
        "summary": f"Compatibility assessment: {overall}",
    }


def _recommend_python_version(versions: dict[str, str]) -> dict[str, Any]:
    """
    Recommend a Python version using repository evidence.

    Priority:
    1. runtime.txt
    2. Dockerfile
    3. AI-generated profile
    """

    priority = ("runtime.txt", "Dockerfile", "AI profile")

    selected_source = None
    recommended_version = None

    for source in priority:
        if versions.get(source):
            selected_source = source
            recommended_version = versions[source]
            break

    conflicts = len(set(versions.values())) > 1

    if not recommended_version:
        return {
            "recommended_version": None,
            "selected_source": None,
            "conflict_detected": False,
            "reason": "No Python version evidence was found.",
        }

    return {
        "recommended_version": recommended_version,
        "selected_source": selected_source,
        "conflict_detected": conflicts,
        "reason": (
            f"Selected Python {recommended_version} from "
            f"{selected_source} based on source priority."
        ),
    }

def _dependencies(root: Path) -> set[str]:
    result = set()
    for filename in ("requirements.txt", "requirements-prod.txt"):
        path = root / filename
        if not path.is_file() or not _safe(root, path):
            continue
        for line in _read(path).splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "-")):
                continue
            match = re.match(r"([A-Za-z0-9_.-]+)", line)
            if match:
                result.add(re.sub(r"[-_.]+", "-", match.group(1)).lower())
    return result

def validate_profile(repo_dir: Path, profile: Any) -> dict[str, Any]:
    """Validate profile evidence without executing or modifying repository files."""
    root = Path(repo_dir).resolve(strict=True)
    checks, warnings, errors = [], [], []
    evidence = {}
    def add(status: str, name: str, detail: str) -> None:
        checks.append({"status": status, "check": name, "detail": detail})

    command = _value(profile, "run_command")
    entry = _entrypoint(command)
    evidence["command_entrypoint"] = entry
    if entry:
        path = root / entry
        if path.is_file() and _safe(root, path):
            add("passed", "entrypoint_exists", f"{entry} exists")
        else:
            errors.append(f"Startup command references missing or unsafe entry point: {entry}")
            add("failed", "entrypoint_exists", f"{entry} was not found safely")
    else:
        warnings.append("Could not extract a script path from the startup command.")
        add("warning", "entrypoint_exists", "No supported script path extracted")

    syntax_files = []
    if entry:
        p = root / entry
        if p.is_file() and p.suffix == ".py" and _safe(root, p):
            syntax_files.append(p)
    for name in ("run_streamlit.py", "run_flask.py"):
        p = root / name
        if p.is_file() and _safe(root, p):
            syntax_files.append(p)
    syntax_errors = []
    for p in syntax_files:
        try:
            ast.parse(_read(p), filename=p.name)
        except SyntaxError as exc:
            syntax_errors.append(f"{p.relative_to(root).as_posix()}: syntax error at line {exc.lineno}")
    if syntax_errors:
        warnings.extend(syntax_errors)
        add("warning", "python_syntax", "; ".join(syntax_errors))
    elif syntax_files:
        add("passed", "python_syntax", f"Parsed {len(syntax_files)} Python file(s)")
    else:
        add("warning", "python_syntax", "No Python files checked")

    framework = (_value(profile, "framework") or "").lower()
    required = {"streamlit": "streamlit", "flask": "flask", "fastapi": "fastapi", "django": "django"}.get(framework)
    deps = _dependencies(root)
    evidence["declared_dependencies"] = sorted(deps)

    dependency_versions = _dependency_versions(root)

    evidence["dependency_versions"] = dependency_versions



    if required and required in deps:
        add("passed", "framework_dependency", f"{required} is declared")
    elif required:
        warnings.append(f"Profile framework is {framework}, but {required} is absent from inspected requirements files.")
        add("warning", "framework_dependency", f"{required} not found")
    else:
        add("warning", "framework_dependency", "No supported framework dependency check applies")

    versions = _versions(root, profile)
    evidence["python_versions"] = versions
    version_recommendation = _recommend_python_version(versions)

    evidence["python_version_recommendation"] = version_recommendation

# 1. Extract dependencies
    deps = _dependencies(root)
    evidence["declared_dependencies"] = sorted(deps)

    dependency_versions = _dependency_versions(root)
    evidence["dependency_versions"] = dependency_versions

# 2. Detect Python versions
    versions = _versions(root, profile)
    evidence["python_versions"] = versions

# 3. Recommend Python version
    version_recommendation = _recommend_python_version(versions)
    evidence["python_version_recommendation"] = version_recommendation

# 4. Check dependency compatibility
    recommended_python = version_recommendation.get("recommended_version")

    compatibility = _check_dependency_compatibility(
        dependency_versions,
        recommended_python,
    )

    evidence["dependency_compatibility"] = compatibility

    if len(set(versions.values())) > 1:
        warnings.append("Python version conflict: " + ", ".join(f"{k}={v}" for k, v in versions.items()))
        add("warning", "python_version", "Conflicting versions in runtime.txt and Dockerfile")
    elif versions:
        add("passed", "python_version", f"Configured version: {next(iter(versions.values()))}")
    else:
        warnings.append("No Python version found in runtime.txt or Dockerfile.")
        add("warning", "python_version", "No configured Python version found")

    app_paths = ("streamlit_app/app.py", "flask_app/app.py")
    apps = [name for name in app_paths if (root / name).is_file() and _safe(root, root / name)]
    evidence["application_entrypoints"] = apps
    if len(apps) > 1:
        warnings.append("Multiple application entry points found: " + ", ".join(apps))
        add("warning", "multiple_applications", "Both Streamlit and Flask app files exist")
    else:
        add("passed", "multiple_applications", "No competing known entry points found")

    compose = ""
    for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
        p = root / name
        if p.is_file() and _safe(root, p):
            compose += "\n" + _read(p)
    mappings = sorted(set(re.findall(r'["\']?(\d{2,5}):(\d{2,5})["\']?', compose)))
    evidence["compose_port_mappings"] = [f"{a}:{b}" for a, b in mappings]
    port = _value(profile, "exposed_port")
    if port is not None and mappings:
        container_ports = {int(b) for _, b in mappings}
        if int(port) in container_ports:
            add("passed", "exposed_port", f"Profile port {port} appears in Compose")
        else:
            warnings.append(f"Profile port {port} differs from Compose container ports {sorted(container_ports)}.")
            add("warning", "exposed_port", "Profile and Compose port differ")
    elif port is None:
        warnings.append("Profile does not specify an exposed port.")
        add("warning", "exposed_port", "No profile port specified")
    else:
        add("warning", "exposed_port", "No Compose mapping available for cross-check")

    return {
        "valid": not errors,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "evidence": evidence,
        "summary": {
            "passed": sum(x["status"] == "passed" for x in checks),
            "warnings": sum(x["status"] == "warning" for x in checks),
            "failed": sum(x["status"] == "failed" for x in checks),
        },
    }
