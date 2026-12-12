from pathlib import Path

import pytest
from typer.testing import CliRunner

from factory.cli.main import app
from factory.cli.models import StateError
from factory.cli.repo_config import AGENT_SESSION_MARKERS
from factory.cli.state import init_project, resolve_project_dir, validate_project_slug


@pytest.mark.parametrize("slug", ["", "slug", "<slug>", ".", "..", "../other", r"..\other",
                                  "nested/repo", "D:/repo", "NUL", "con.txt", ".sdd"])
def test_invalid_slug_cannot_create_project(tmp_path: Path, slug: str) -> None:
    with pytest.raises(StateError, match="project slug"):
        init_project(slug, projects_dir=tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("marker", AGENT_SESSION_MARKERS)
def test_agent_cannot_invent_project_or_force_reinit(tmp_path, monkeypatch, marker):
    monkeypatch.setenv(marker, "session")
    with pytest.raises(StateError, match="human"):
        init_project("coffee-memory", projects_dir=tmp_path, force=True, create_remote=False)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("command", [
    ["init", "coffee-memory", "--no-remote"],
    ["repo", "ensure", "coffee-memory", "--no-remote"],
    ["repo", "publish", "coffee-memory", "--public"],
])
def test_agent_cli_cannot_override_publication(tmp_path, monkeypatch, command):
    monkeypatch.setenv("CURSOR_AGENT", "1")
    result = CliRunner().invoke(app, [*command, "--projects-dir", str(tmp_path)])
    assert result.exit_code == 1
    assert "human" in result.stderr
    assert not list(tmp_path.iterdir())


def test_hub_can_create_even_when_launched_by_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCA_TERMINAL_HANDLE", "terminal")
    project = init_project("selected", projects_dir=tmp_path, from_hub=True, create_remote=False)
    assert (project / ".sdd" / "state.json").is_file()


def test_bound_project_uses_explicit_root_and_rejects_other_directories(tmp_path, monkeypatch):
    slug = validate_project_slug("legacy_project")
    project = tmp_path / "custom" / slug
    monkeypatch.setenv("FACTORY_PROJECT_DIR", str(project))
    assert resolve_project_dir(slug) == project
    assert resolve_project_dir(project) == project
    for candidate in [tmp_path / slug, project.parent / "other", "other"]:
        with pytest.raises(StateError, match="bound"):
            resolve_project_dir(candidate)
    with pytest.raises(StateError, match="bound"):
        resolve_project_dir(slug, projects_dir=tmp_path)
    with pytest.raises(StateError, match="human"):
        init_project(slug, projects_dir=tmp_path, from_hub=True)
