import os
import subprocess

import pytest

from factory.cli import git_ops
from factory.cli.models import StateError
from factory.cli.state import init_project, resolve_projects_dir


def test_configured_local_init_and_directory_overrides(tmp_path, monkeypatch):
    profile = tmp_path / "work.toml"
    profile.write_text('projects_dir = "products"\npublish = false\n', encoding="utf-8")
    monkeypatch.setenv("FACTORY_REPO_CONFIG", str(profile))
    monkeypatch.delenv("FACTORY_PROJECTS_DIR", raising=False)
    monkeypatch.delenv("FACTORY_SKIP_GITHUB", raising=False)
    project = init_project("demo")
    assert project == tmp_path / "products" / "demo"
    assert git_ops.resolve_repo_root(project) == project
    monkeypatch.setenv("FACTORY_PROJECTS_DIR", str(tmp_path / "personal"))
    assert resolve_projects_dir() == tmp_path / "personal"
    assert resolve_projects_dir(tmp_path) == tmp_path


def test_owner_visibility_and_credentials_for_publish(tmp_path, monkeypatch):
    profile = tmp_path / "work.toml"
    profile.write_text('owner = "org"\nprivate = true\ntoken_env = "WORK_TOKEN"\n', encoding="utf-8")
    monkeypatch.setenv("FACTORY_REPO_CONFIG", str(profile))
    monkeypatch.delenv("WORK_TOKEN", raising=False)
    project = init_project("demo", projects_dir=tmp_path, create_remote=False)
    with pytest.raises(StateError, match="WORK_TOKEN"):
        git_ops.publish_project_github(project)
    monkeypatch.setenv("WORK_TOKEN", "test-only")
    monkeypatch.setenv("GH_TOKEN", "ambient")
    run = subprocess.run
    publications = []

    def fake_publish(cmd, **kwargs):
        if cmd[:3] == ["gh", "repo", "create"] or cmd[:2] == ["git", "push"]:
            assert kwargs["env"]["GH_TOKEN"] == "test-only"
            publications.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return run(cmd, **kwargs)

    monkeypatch.setattr(subprocess, "run", fake_publish)
    git_ops.publish_project_github(project)
    assert publications[-1][3:5] == ["org/demo", "--private"]
    git_ops.publish_project_github(project, private=False)
    assert "--public" in publications[-1]
    git_ops._run_git(["remote", "add", "origin", "https://github.com/original/demo.git"], cwd=project)
    result = git_ops.publish_project_github(project)
    assert result["url"] == "https://github.com/original/demo.git"
    assert publications[-1] == ["git", "push", "-u", "origin", "HEAD"]
    assert os.environ["GH_TOKEN"] == "ambient"
