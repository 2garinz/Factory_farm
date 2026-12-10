"""Local settings for product repositories, shared by the CLI and launcher."""

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from factory.cli.models import StateError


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
