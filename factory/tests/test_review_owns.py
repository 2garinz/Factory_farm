"""Regression coverage for owns validation in the worktree and Git index."""

from pathlib import Path

import pytest

from factory.cli import git_ops
from factory.cli.models import ValidationError
from factory.cli.state import load_state, save_state
from test_worktree_and_merge import _git, _init_git_repo_with_project


@pytest.mark.parametrize("staged", [False, True])
def test_commit_rejects_spec_changes_alongside_owned_source(tmp_path: Path, staged: bool) -> None:
    project_dir, _ = _init_git_repo_with_project(tmp_path / "repo")
    worktree = Path(git_ops.create_task_worktree(project_dir, "T-001")["worktree_path"])
    spec = worktree / "projects/demo/.sdd/01-spec.md"
    spec.write_text("# Unplanned spec edit", encoding="utf-8")
    source = worktree / "projects/demo/src/auth/login.py"
    source.parent.mkdir(parents=True)
    source.write_text("# Allowed source edit", encoding="utf-8")
    if staged:
        _git(["add", "projects/demo/.sdd/01-spec.md"], worktree)
    original_head = _git(["rev-parse", "HEAD"], worktree)
    original_index = _git(["diff", "--cached", "--name-only"], worktree)

    with pytest.raises(ValidationError, match=r"\.sdd/01-spec\.md"):
        git_ops.commit_task_worktree(project_dir, "T-001", summary="Edit login")

    assert _git(["rev-parse", "HEAD"], worktree) == original_head
    assert _git(["diff", "--cached", "--name-only"], worktree) == original_index
    assert load_state(project_dir)["cards"]["T-001"].get("commit_sha") is None


@pytest.mark.parametrize("owned_source", [False, True])
def test_commit_checks_both_sides_of_staged_rename(tmp_path: Path, owned_source: bool) -> None:
    repo = tmp_path / "repo"
    project_dir, _ = _init_git_repo_with_project(repo)
    owned_path = "projects/demo/src/auth/recipe.py"
    other_path = "projects/demo/src/billing/recipe.py"
    source_path, target_path = (owned_path, other_path) if owned_source else (other_path, owned_path)
    (repo / source_path).parent.mkdir(parents=True)
    (repo / source_path).write_text("# existing source", encoding="utf-8")
    _git(["add", source_path], repo)
    _git(["commit", "-m", "Add existing source"], repo)
    worktree = Path(git_ops.create_task_worktree(project_dir, "T-001")["worktree_path"])
    (worktree / target_path).parent.mkdir(parents=True)
    _git(["mv", source_path, target_path], worktree)

    with pytest.raises(ValidationError, match="src/billing/recipe.py"):
        git_ops.commit_task_worktree(project_dir, "T-001", summary="Move module")


def test_commit_checks_index_after_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project_dir, _ = _init_git_repo_with_project(tmp_path / "repo")
    worktree = Path(git_ops.create_task_worktree(project_dir, "T-001")["worktree_path"])
    source = worktree / "projects/demo/src/auth/login.py"
    source.parent.mkdir(parents=True)
    source.write_text("# Allowed source edit", encoding="utf-8")
    original_run_git = git_ops._run_git

    def stage_extra_change(args: list[str], **kwargs) -> str:
        result = original_run_git(args, **kwargs)
        if args[:2] == ["--literal-pathspecs", "add"]:
            spec = worktree / "projects/demo/.sdd/01-spec.md"
            spec.write_text("# Staged during the commit operation", encoding="utf-8")
            _git(["add", "projects/demo/.sdd/01-spec.md"], worktree)
        return result

    monkeypatch.setattr(git_ops, "_run_git", stage_extra_change)
    with pytest.raises(ValidationError, match=r"\.sdd/01-spec\.md"):
        git_ops.commit_task_worktree(project_dir, "T-001", summary="Edit login")
    assert load_state(project_dir)["cards"]["T-001"].get("commit_sha") is None


def test_commit_reports_exact_git_paths_including_dotfiles_and_deletions(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    project_dir, _ = _init_git_repo_with_project(repo, nested_projects=False)
    (repo / ".dockerignore").write_text("dist/", encoding="utf-8")
    _git(["add", ".dockerignore"], repo)
    _git(["commit", "-m", "Add ignore file"], repo)
    state = load_state(project_dir)
    state["cards"]["T-001"]["owns"] = [".dockerignore", "src/auth/**"]
    save_state(project_dir, state)
    worktree = Path(git_ops.create_task_worktree(project_dir, "T-001")["worktree_path"])
    _git(["rm", ".dockerignore"], worktree)
    source = worktree / "src/auth/файл login.py"
    source.parent.mkdir(parents=True)
    source.write_text("# Allowed source edit", encoding="utf-8")

    result = git_ops.commit_task_worktree(project_dir, "T-001", summary="Update login")

    assert result["files"] == [".dockerignore", "src/auth/файл login.py"]
    assert git_ops._changed_paths(worktree, "HEAD^", "HEAD") == result["files"]
