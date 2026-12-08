"""Tests for isolated git worktrees, owns-enforced commits, agent attribution, and review-gated merges."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from factory.cli.git_ops import resolve_repo_root
from factory.cli.main import app
from factory.cli.models import StateError, ValidationError
from factory.cli.orca_client import plan_to_orca
from factory.cli.state import init_project, load_state, read_events, save_state


runner = CliRunner()


def _git(args: list[str], cwd: Path) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo_with_project(
    repo_root: Path,
    slug: str = "demo",
    *,
    nested_projects: bool = True,
) -> tuple[Path, Path]:
    repo_root.mkdir(parents=True, exist_ok=True)
    _git(["init", "-b", "main"], repo_root)
    _git(["config", "user.email", "setup@factory-farm.ai"], repo_root)
    _git(["config", "user.name", "Repo Setup"], repo_root)

    if nested_projects:
        projects_dir = repo_root / "projects"
        proj_dir = init_project(slug, projects_dir=projects_dir)
    else:
        projects_dir = repo_root.parent
        proj_dir = init_project(repo_root.name, projects_dir=projects_dir, force=True)

    (proj_dir / ".sdd" / "01-spec.md").write_text(
        """# Spec: Demo
## 1. Context & Goals
Demo service.
## 3. Functional Requirements
### REQ-001 Auth Login [MUST]
User can log in.
- AC-001.1 Given valid PIN When submitting Then HTTP 200 session is created
## 4. Non-Functional Requirements
### NFR-001 Latency — p95 < 100 ms
""",
        encoding="utf-8",
    )
    (proj_dir / ".sdd" / "04-tasks.yaml").write_text(
        """epics:
  - id: E-01
    title: Auth Epic
    reqs: [REQ-001]
    tasks:
      - id: T-001
        title: Implement Login
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: M
        deps: []
        author_vendor: codex
        owns: ["src/auth/**", "tests/test_auth.py"]
        dod: ["tests pass"]
        subtasks: []
      - id: T-002
        title: Followup Docs
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: S
        deps: [T-001]
        author_vendor: claude
        owns: ["src/docs/**"]
        dod: ["docs ready"]
        subtasks: []
""",
        encoding="utf-8",
    )
    plan_to_orca(proj_dir, live=False)

    _git(["add", "."], repo_root)
    _git(["commit", "-m", "chore: initial project setup"], repo_root)
    return proj_dir, projects_dir


def test_worktree_create_commit_owns_and_merge_lifecycle(tmp_path: Path) -> None:
    repo_root = tmp_path / "factory-repo"
    proj_dir, projects_dir = _init_git_repo_with_project(repo_root, slug="demo")
    assert resolve_repo_root(proj_dir) == repo_root.resolve()

    # 1. Create isolated worktree
    r_create = runner.invoke(
        app,
        ["worktree", "create", "demo", "T-001", "--projects-dir", str(projects_dir)],
    )
    assert r_create.exit_code == 0, r_create.stderr

    expected_wt = repo_root / ".factory" / "worktrees" / "demo-T-001"
    assert expected_wt.is_dir()

    st = load_state(proj_dir)
    card = st["cards"]["T-001"]
    assert card["worktree_path"] == expected_wt.resolve().as_posix()
    assert card["branch"] == "task/demo-T-001"
    assert card["column"] == "in_progress"
    assert card["started_at"] is not None

    # 2. List worktrees --json
    r_list = runner.invoke(
        app,
        ["worktree", "list", "demo", "--json", "--projects-dir", str(projects_dir)],
    )
    assert r_list.exit_code == 0, r_list.stderr
    wt_items = json.loads(r_list.stdout)
    assert any(
        w.get("branch") == "task/demo-T-001" and w.get("card_id") == "T-001"
        for w in wt_items
    )

    # 3. Code-enforced owns check rejects unauthorized file inside project AND outside project
    bad_inside = expected_wt / "projects" / "demo" / "src" / "billing" / "charge.py"
    bad_inside.parent.mkdir(parents=True, exist_ok=True)
    bad_inside.write_text("# unauthorized inside project\n", encoding="utf-8")

    r_bad_inside = runner.invoke(
        app,
        [
            "worktree",
            "commit",
            "demo",
            "T-001",
            "--summary",
            "Sneak billing change",
            "--projects-dir",
            str(projects_dir),
        ],
    )
    assert r_bad_inside.exit_code != 0
    assert "Unauthorized file changes" in r_bad_inside.stderr
    bad_inside.unlink()

    bad_outside = expected_wt / "outside_root.txt"
    bad_outside.write_text("unauthorized outside project\n", encoding="utf-8")
    r_bad_outside = runner.invoke(
        app,
        [
            "worktree",
            "commit",
            "demo",
            "T-001",
            "--summary",
            "Touch root",
            "--projects-dir",
            str(projects_dir),
        ],
    )
    assert r_bad_outside.exit_code != 0
    assert "outside_root.txt" in r_bad_outside.stderr
    bad_outside.unlink()

    # 4. Write authorized files and commit with agent attribution & git trailers
    auth_file = expected_wt / "projects" / "demo" / "src" / "auth" / "login.py"
    auth_file.parent.mkdir(parents=True, exist_ok=True)
    auth_file.write_text('"""REQ-001 auth."""\ndef login():\n    return 200\n', encoding="utf-8")
    test_file = expected_wt / "projects" / "demo" / "tests" / "test_auth.py"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text('"""AC-001.1."""\ndef test_login():\n    assert True\n', encoding="utf-8")

    r_commit = runner.invoke(
        app,
        [
            "worktree",
            "commit",
            "demo",
            "T-001",
            "--summary",
            "Add PIN login endpoint",
            "--type",
            "feat",
            "--projects-dir",
            str(projects_dir),
        ],
    )
    assert r_commit.exit_code == 0, r_commit.stderr

    log_meta = _git(["log", "-1", "--format=%an|%ae|%cn|%ce|%s|%b"], expected_wt)
    assert "Factory Developer (codex)|codex-dev@factory-farm.ai|" in log_meta
    assert "feat(REQ-001): Add PIN login endpoint" in log_meta
    assert "REQ: REQ-001" in log_meta
    assert "Task: T-001" in log_meta
    assert "Author-Vendor: codex" in log_meta

    st_after_commit = load_state(proj_dir)
    assert st_after_commit["cards"]["T-001"]["commit_sha"] == _git(["rev-parse", "HEAD"], expected_wt)

    # 5. Review gate blocks merge until verdict == approve and reviewer != author
    r_merge_unapproved = runner.invoke(
        app, ["merge", "demo", "T-001", "--projects-dir", str(projects_dir)]
    )
    assert r_merge_unapproved.exit_code != 0
    assert "verdict" in r_merge_unapproved.stderr.lower()

    st_gate = load_state(proj_dir)
    st_gate["cards"]["T-001"]["verdict"] = "approve"
    st_gate["cards"]["T-001"]["reviewer_vendor"] = "codex"  # same as author_vendor!
    save_state(proj_dir, st_gate)
    r_merge_same_vendor = runner.invoke(
        app, ["merge", "demo", "T-001", "--projects-dir", str(projects_dir)]
    )
    assert r_merge_same_vendor.exit_code != 0
    assert "must differ from author_vendor" in r_merge_same_vendor.stderr

    # Assign proper cross-vendor reviewer -> merge succeeds with --no-ff and cleanup
    r_pick = runner.invoke(
        app, ["pick-reviewer", "demo", "--task", "T-001", "--projects-dir", str(projects_dir)]
    )
    assert r_pick.exit_code == 0
    assert r_pick.stdout.strip() == "antigravity"

    r_merge = runner.invoke(
        app, ["merge", "demo", "T-001", "--target", "main", "--projects-dir", str(projects_dir)]
    )
    assert r_merge.exit_code == 0, r_merge.stderr

    # Verify --no-ff merge commit (2 parents), Integrator attribution, trailers, and cleanup
    parents = _git(["rev-list", "--parents", "-n", "1", "HEAD"], repo_root).split()
    assert len(parents) == 3  # commit + 2 parents => --no-ff
    merge_meta = _git(["log", "-1", "--format=%an|%ae|%cn|%ce|%B"], repo_root)
    assert "Factory Integrator (coordinator)|coordinator@factory-farm.ai|" in merge_meta
    assert "Reviewer-Vendor: antigravity" in merge_meta
    assert "Author-Vendor: codex" in merge_meta
    assert "REQ: REQ-001" in merge_meta
    assert "Task: T-001" in merge_meta

    assert not expected_wt.exists()
    branches = _git(["branch", "--list", "task/demo-T-001"], repo_root)
    assert branches == ""
    assert (proj_dir / "src" / "auth" / "login.py").is_file()

    st_done = load_state(proj_dir)
    assert st_done["cards"]["T-001"]["column"] == "done"
    assert st_done["cards"]["T-001"]["merged_commit"] == parents[0]
    assert st_done["cards"]["T-001"]["worktree_path"] is None

    events = read_events(proj_dir)
    ev_actions = {e["action"] for e in events}
    assert {"worktree_created", "worktree_committed", "task_merged"}.issubset(ev_actions)


def test_worktree_attach_existing_branch_and_no_cleanup_merge(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo-attach"
    proj_dir, projects_dir = _init_git_repo_with_project(repo_root, slug="demo")

    # Create worktree, commit, then remove worktree keeping branch
    r1 = runner.invoke(
        app, ["worktree", "create", "demo", "T-002", "--projects-dir", str(projects_dir)]
    )
    assert r1.exit_code == 0, r1.stderr
    wt_dir = repo_root / ".factory" / "worktrees" / "demo-T-002"
    _git(["worktree", "remove", "--force", str(wt_dir)], repo_root)
    assert not wt_dir.exists()

    # Re-creating attaches cleanly to existing un-checked-out branch
    r2 = runner.invoke(
        app, ["worktree", "create", "demo", "T-002", "--projects-dir", str(projects_dir)]
    )
    assert r2.exit_code == 0, r2.stderr
    assert wt_dir.is_dir()

    doc_file = wt_dir / "projects" / "demo" / "src" / "docs" / "guide.md"
    doc_file.parent.mkdir(parents=True, exist_ok=True)
    doc_file.write_text("# Guide\n", encoding="utf-8")
    r_com = runner.invoke(
        app,
        [
            "worktree",
            "commit",
            "demo",
            "T-002",
            "--summary",
            "Add guide",
            "--type",
            "fix",
            "--projects-dir",
            str(projects_dir),
        ],
    )
    assert r_com.exit_code == 0, r_com.stderr

    st = load_state(proj_dir)
    st["cards"]["T-002"]["verdict"] = "approve"
    st["cards"]["T-002"]["reviewer_vendor"] = "codex"
    save_state(proj_dir, st)

    r_merge_keep = runner.invoke(
        app,
        [
            "merge",
            "demo",
            "T-002",
            "--no-cleanup",
            "--projects-dir",
            str(projects_dir),
        ],
    )
    assert r_merge_keep.exit_code == 0, r_merge_keep.stderr
    assert wt_dir.exists()
    assert _git(["branch", "--list", "task/demo-T-002"], repo_root) != ""
    # Cleanup explicitly afterwards so tmp_path teardown has no trouble
    _git(["worktree", "remove", "--force", str(wt_dir)], repo_root)


def test_worktree_direct_project_repo_root_and_errors(tmp_path: Path) -> None:
    non_git = tmp_path / "plain-dir"
    init_project("plain", projects_dir=non_git)
    with pytest.raises(StateError):
        resolve_repo_root(non_git / "plain")

    # Project whose own directory IS the git repo root (rel_proj == ".")
    proj_root = tmp_path / "direct-proj"
    proj_dir, projects_dir = _init_git_repo_with_project(
        proj_root, slug="direct-proj", nested_projects=False
    )
    r_wt = runner.invoke(
        app,
        ["worktree", "create", str(proj_dir), "T-001"],
    )
    assert r_wt.exit_code == 0, r_wt.stderr
    wt_dir = proj_root / ".factory" / "worktrees" / "direct-proj-T-001"
    (wt_dir / "src" / "auth").mkdir(parents=True, exist_ok=True)
    (wt_dir / "src" / "auth" / "direct.py").write_text("ok = True\n", encoding="utf-8")

    r_c = runner.invoke(
        app,
        ["worktree", "commit", str(proj_dir), "T-001", "--summary", "Direct root commit"],
    )
    assert r_c.exit_code == 0, r_c.stderr

    # Verify ValidationError when commit_task_worktree gets bad type
    from factory.cli.git_ops import commit_task_worktree

    with pytest.raises(ValidationError):
        commit_task_worktree(proj_dir, "T-001", summary="Bad", commit_type="chore")
