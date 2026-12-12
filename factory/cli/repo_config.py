"""Local settings for product repositories, shared by the CLI and launcher."""

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from factory.cli.models import StateError


# Session-specific markers only. A CLI install path or API key also occurs in human shells.
AGENT_SESSION_MARKERS = (
    "ORCA_TERMINAL_HANDLE", "ORCA_RUN_ID", "ORCA_DISPATCH_ID", "ORCA_TASK_ID",
    "CURSOR_AGENT", "CURSOR_AGENT_ID", "CURSOR_TRACE_ID",
    "CODEX_THREAD_ID", "CODEX_SESSION_ID", "CLAUDECODE", "GEMINI_CLI", "ANTIGRAVITY_AGENT",
)


def require_human_repo_action() -> None:
    """Keep creation and GitHub publishing out of automated project runs."""
    marker = next((name for name in ("FACTORY_PROJECT_DIR", *AGENT_SESSION_MARKERS)
                   if os.getenv(name)), None)
    if marker:
        raise StateError(
            f"Repository creation and publication require a human outside an agent session ({marker} set). "
            "Use a separate PowerShell session or create the project in the Factory hub."
        )


@dataclass(frozen=True)
class RepoConfig:
    projects_dir: Path = Path("projects")
    owner: str = ""
    token_env: str = ""
    publish: bool = True
    private: bool = False


def load_repo_config() -> RepoConfig:
    override = os.getenv("FACTORY_REPO_CONFIG")
    path = Path(override or "factory-repos.toml").expanduser()
    try:
        settings = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        if override:
            raise StateError(f"Repository configuration not found: {path}") from exc
        return RepoConfig()
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise StateError(f"Cannot read repository configuration {path}: {exc}") from exc

    for key, value in settings.items():
        if key in {"private", "publish"} and isinstance(value, bool):
            continue
        if key in {"projects_dir", "owner", "token_env"} and isinstance(value, str) and value.strip():
            continue
        raise StateError(f"Unknown or invalid setting '{key}' in {path}")
    if "owner" in settings and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", settings["owner"]):
        raise StateError(f"Invalid GitHub owner in {path}")
    if "token_env" in settings and not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", settings["token_env"]):
        raise StateError(f"Expected an environment variable name for token_env in {path}")
    if "projects_dir" in settings:
        settings["projects_dir"] = path.resolve().parent / Path(settings["projects_dir"]).expanduser()
    return RepoConfig(**settings)
