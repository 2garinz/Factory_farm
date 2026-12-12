"""Tests for isolated git worktrees, owns-enforced commits, agent attribution, and review-gated merges."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from factory.cli import git_ops
from factory.cli.git_ops import merge_task, resolve_repo_root
from factory.cli.main import app
from factory.cli.models import StateError, ValidationError
from factory.cli.orca_client import dispatch_task, plan_to_orca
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


def _write_review(
    project_dir: Path,
    task_id: str,
    *,
    round_no: int = 1,
    verdict: str = "approve",
    sha: str | None = None,
) -> Path:
    card = load_state(project_dir)["cards"][task_id]
    directory = project_dir / ".sdd" / "reviews"
    directory.mkdir(exist_ok=True)
    review = directory / f"{task_id}-r{round_no}.md"
    review.write_text(
        f"# Review {task_id} round {round_no} - reviewer: {card['reviewer_vendor']}, author: {card['author_vendor']}\n\n"
        f"- **Branch:** `{card['branch']}`\n"
        f"- **Commit:** `{sha or card['commit_sha']}`\n\n"
        f"Verdict: {verdict}\n",
        encoding="utf-8",
    )
    return review


def _init_git_repo_with_project(
    repo_root: Path,
    slug: str = "demo",
    *,
    nested_projects: bool = True,
) -> tuple[Path, Path]:
    """Create a product project that is its own git repository under projects_dir."""
    if nested_projects:
        projects_dir = repo_root / "projects"
        projects_dir.mkdir(parents=True, exist_ok=True)
        proj_dir = init_project(slug, projects_dir=projects_dir, create_remote=False)
    else:
        projects_dir = repo_root.parent
        projects_dir.mkdir(parents=True, exist_ok=True)
        proj_dir = init_project(
            repo_root.name, projects_dir=projects_dir, force=True, create_remote=False
        )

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

    # Commit task plan onto the product repo (init already created the first commit).
    _git(["add", "-A"], proj_dir)
    status = _git(["status", "--porcelain"], proj_dir)
    if status.strip():
        _git(["commit", "-m", "chore: add demo spec and tasks"], proj_dir)
    return proj_dir, projects_dir


def test_worktree_create_commit_owns_and_merge_lifecycle(tmp_path: Path) -> None:
    factory_checkout = tmp_path / "factory-repo"
    proj_dir, projects_dir = _init_git_repo_with_project(factory_checkout, slug="demo")
    assert resolve_repo_root(proj_dir) == proj_dir.resolve()

    # 1. Create isolated worktree
    r_create = runner.invoke(
        app,
        ["worktree", "create", "demo", "T-001", "--projects-dir", str(projects_dir)],
    )
    assert r_create.exit_code == 0, r_create.stderr

    expected_wt = proj_dir / ".factory" / "worktrees" / "demo-T-001"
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
    bad_inside = expected_wt / "src" / "billing" / "charge.py"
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
    auth_file = expected_wt / "src" / "auth" / "login.py"
    auth_file.parent.mkdir(parents=True, exist_ok=True)
    auth_file.write_text('"""REQ-001 auth."""\ndef login():\n    return 200\n', encoding="utf-8")
    test_file = expected_wt / "tests" / "test_auth.py"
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
    assert r_pick.stdout.strip() == "cursor"

    with pytest.raises(StateError, match="missing a code review report"):
        merge_task(proj_dir, "T-001")
    _write_review(proj_dir, "T-001", sha="0" * 40)
    with pytest.raises(StateError, match="another commit SHA"):
        merge_task(proj_dir, "T-001")
    _write_review(proj_dir, "T-001")
    newer_review = _write_review(proj_dir, "T-001", round_no=2, verdict="changes_requested")
    with pytest.raises(StateError, match="latest report .* does not approve"):
        merge_task(proj_dir, "T-001")
    newer_review.unlink()

    recorded = load_state(proj_dir)
    review_dispatch = {
        "sha": recorded["cards"]["T-001"]["commit_sha"],
        "round": 1,
        "author_vendor": "codex",
        "reviewer_vendor": "claude",
        "task_id": "orca_review",
        "dispatch_id": "dispatch_review",
    }
    recorded["cards"]["T-001"]["review_dispatch"] = review_dispatch
    save_state(proj_dir, recorded)
    with pytest.raises(StateError, match="recorded review dispatch"):
        merge_task(proj_dir, "T-001")
    review_dispatch["reviewer_vendor"] = "cursor"
    save_state(proj_dir, recorded)

    r_merge = runner.invoke(
        app, ["merge", "demo", "T-001", "--target", "main", "--projects-dir", str(projects_dir)]
    )
    assert r_merge.exit_code == 0, r_merge.stderr

    # Verify --no-ff merge commit (2 parents), Integrator attribution, trailers, and cleanup
    parents = _git(["rev-list", "--parents", "-n", "1", "HEAD"], proj_dir).split()
    assert len(parents) == 3  # commit + 2 parents => --no-ff
    merge_meta = _git(["log", "-1", "--format=%an|%ae|%cn|%ce|%B"], proj_dir)
    assert "Factory Integrator (coordinator)|coordinator@factory-farm.ai|" in merge_meta
    assert "Reviewer-Vendor: cursor" in merge_meta
    assert "Author-Vendor: codex" in merge_meta
    assert "REQ: REQ-001" in merge_meta
    assert "Task: T-001" in merge_meta

    assert not expected_wt.exists()
    branches = _git(["branch", "--list", "task/demo-T-001"], proj_dir)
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
    wt_dir = proj_dir / ".factory" / "worktrees" / "demo-T-002"
    _git(["worktree", "remove", "--force", str(wt_dir)], proj_dir)
    assert not wt_dir.exists()

    # Re-creating attaches cleanly to existing un-checked-out branch
    r2 = runner.invoke(
        app, ["worktree", "create", "demo", "T-002", "--projects-dir", str(projects_dir)]
    )
    assert r2.exit_code == 0, r2.stderr
    assert wt_dir.is_dir()

    doc_file = wt_dir / "src" / "docs" / "guide.md"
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
    _write_review(proj_dir, "T-002")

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
    assert _git(["branch", "--list", "task/demo-T-002"], proj_dir) != ""
    # Cleanup explicitly afterwards so tmp_path teardown has no trouble
    _git(["worktree", "remove", "--force", str(wt_dir)], proj_dir)


def _approve_for_merge(proj_dir: Path, task_id: str, reviewer: str = "antigravity") -> None:
    st = load_state(proj_dir)
    st["cards"][task_id].update(verdict="approve", reviewer_vendor=reviewer)
    save_state(proj_dir, st)
    _write_review(proj_dir, task_id)


def test_merge_rebases_when_main_advanced_and_preserves_dirty_worktree(tmp_path: Path) -> None:
    repo_root = tmp_path / "merge"
    proj_dir, projects_dir = _init_git_repo_with_project(repo_root)
    args = ["--projects-dir", str(projects_dir)]
    creation = runner.invoke(app, ["worktree", "create", "demo", "T-001", *args])
    assert creation.exit_code == 0, creation.stderr
    worktree = proj_dir / ".factory" / "worktrees" / "demo-T-001"
    source = worktree / "src" / "auth" / "login.py"
    source.parent.mkdir(parents=True)
    source.write_text("before = 1\n", encoding="utf-8")
    commit = runner.invoke(app, ["worktree", "commit", "demo", "T-001", "--summary", "First", *args])
    assert commit.exit_code == 0, commit.stderr
    st = load_state(proj_dir)
    st["cards"]["T-001"].update(verdict="approve", reviewer_vendor="antigravity")
    old_sha = st["cards"]["T-001"]["commit_sha"]
    save_state(proj_dir, st)
    _write_review(proj_dir, "T-001")

    source.write_text("after = 2\n", encoding="utf-8")
    commit = runner.invoke(app, ["worktree", "commit", "demo", "T-001", "--summary", "Second", *args])
    assert commit.exit_code == 0, commit.stderr
    st = load_state(proj_dir)
    assert st["cards"]["T-001"]["verdict"] is None
    st["cards"]["T-001"]["verdict"] = "approve"
    save_state(proj_dir, st)
    with pytest.raises(StateError, match="another commit SHA"):
        merge_task(proj_dir, "T-001")

    reviewed_sha = _git(["rev-parse", "HEAD"], worktree)
    _write_review(proj_dir, "T-001", round_no=2, sha=reviewed_sha)

    # Unrelated advance on main: merge must rebase onto current main automatically.
    _git(["commit", "--allow-empty", "-m", "chore: advance main"], proj_dir)
    main_sha = _git(["rev-parse", "main"], proj_dir)
    assert not git_ops._is_ancestor(proj_dir, main_sha, reviewed_sha)

    local_file = worktree / "local-work.txt"
    local_file.write_text("keep me", encoding="utf-8")
    # Dirty worktree blocks rebase — clear, actionable error (not left mid-rebase).
    with pytest.raises(StateError, match="local changes"):
        merge_task(proj_dir, "T-001")
    assert not git_ops._rebase_in_progress(worktree)
    local_file.unlink()

    result = merge_task(proj_dir, "T-001")
    assert result["rebased"] is True
    assert result["reviewed_sha"] == reviewed_sha
    assert result["tip_sha"] != old_sha
    assert result["tip_sha"] != reviewed_sha
    assert git_ops._is_ancestor(proj_dir, main_sha, result["tip_sha"])
    assert load_state(proj_dir)["cards"]["T-001"]["column"] == "done"

    # Recreate a dirty worktree scenario for cleanup preservation (already based on main).
    # Use T-002 path below via dedicated assert on cleanup_note from a follow-up file.
    # Here verify merge commit parents and that cleanup removed the clean worktree.
    assert result["cleaned_up"] is True
    assert not worktree.exists()


def test_merge_preserves_dirty_worktree_on_cleanup(tmp_path: Path) -> None:
    repo_root = tmp_path / "merge-dirty"
    proj_dir, projects_dir = _init_git_repo_with_project(repo_root)
    args = ["--projects-dir", str(projects_dir)]
    creation = runner.invoke(app, ["worktree", "create", "demo", "T-001", *args])
    assert creation.exit_code == 0, creation.stderr
    worktree = proj_dir / ".factory" / "worktrees" / "demo-T-001"
    source = worktree / "src" / "auth" / "login.py"
    source.parent.mkdir(parents=True)
    source.write_text("value = 1\n", encoding="utf-8")
    commit = runner.invoke(app, ["worktree", "commit", "demo", "T-001", "--summary", "Auth", *args])
    assert commit.exit_code == 0, commit.stderr
    _approve_for_merge(proj_dir, "T-001")

    local_file = worktree / "local-work.txt"
    local_file.write_text("keep me", encoding="utf-8")
    result = merge_task(proj_dir, "T-001")
    assert result["rebased"] is False
    assert not result["cleaned_up"]
    assert "Preserved worktree" in (result["cleanup_note"] or "")
    assert local_file.read_text(encoding="utf-8") == "keep me"
    assert load_state(proj_dir)["cards"]["T-001"]["column"] == "done"


def test_merge_refuses_when_tests_fail_after_rebase(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo_root = tmp_path / "merge-tests"
    proj_dir, projects_dir = _init_git_repo_with_project(repo_root)
    args = ["--projects-dir", str(projects_dir)]
    creation = runner.invoke(app, ["worktree", "create", "demo", "T-001", *args])
    assert creation.exit_code == 0, creation.stderr
    worktree = proj_dir / ".factory" / "worktrees" / "demo-T-001"
    source = worktree / "src" / "auth" / "login.py"
    source.parent.mkdir(parents=True)
    source.write_text("value = 1\n", encoding="utf-8")
    commit = runner.invoke(app, ["worktree", "commit", "demo", "T-001", "--summary", "Auth", *args])
    assert commit.exit_code == 0, commit.stderr
    _approve_for_merge(proj_dir, "T-001")

    _git(["commit", "--allow-empty", "-m", "chore: advance main"], proj_dir)

    calls: list[Path] = []

    def _failing_tests(project_dir: Path) -> dict[str, Any]:
        calls.append(project_dir)
        raise StateError(
            "Pre-merge tests failed for stub "
            "(exit 1, command: uv run pytest):\nFAILED tests/test_auth.py::test_login"
        )

    monkeypatch.setattr(git_ops, "run_project_tests", _failing_tests)

    with pytest.raises(StateError, match="Pre-merge tests failed"):
        merge_task(proj_dir, "T-001")
    assert calls, "expected pre-merge tests to run after rebase"
    # Branch tip should already be rebased onto main, but main must stay unmerged.
    tip = _git(["rev-parse", f"task/demo-T-001"], proj_dir)
    main_sha = _git(["rev-parse", "main"], proj_dir)
    assert git_ops._is_ancestor(proj_dir, main_sha, tip)
    assert _git(["rev-parse", "main"], proj_dir) == main_sha
    parents = _git(["rev-list", "--parents", "-n", "1", "main"], proj_dir).split()
    assert len(parents) == 2  # still a regular commit, not a merge


def test_merge_rebase_conflict_aborts_cleanly(tmp_path: Path) -> None:
    repo_root = tmp_path / "merge-conflict"
    proj_dir, projects_dir = _init_git_repo_with_project(repo_root)
    args = ["--projects-dir", str(projects_dir)]
    creation = runner.invoke(app, ["worktree", "create", "demo", "T-001", *args])
    assert creation.exit_code == 0, creation.stderr
    worktree = proj_dir / ".factory" / "worktrees" / "demo-T-001"

    conflict_rel = Path("src") / "auth" / "login.py"
    wt_file = worktree / conflict_rel
    wt_file.parent.mkdir(parents=True)
    wt_file.write_text("branch_version = 1\n", encoding="utf-8")
    commit = runner.invoke(app, ["worktree", "commit", "demo", "T-001", "--summary", "Branch edit", *args])
    assert commit.exit_code == 0, commit.stderr
    _approve_for_merge(proj_dir, "T-001")

    main_file = proj_dir / conflict_rel
    main_file.parent.mkdir(parents=True, exist_ok=True)
    main_file.write_text("main_version = 2\n", encoding="utf-8")
    _git(["add", str(conflict_rel.as_posix())], proj_dir)
    _git(["commit", "-m", "chore: conflicting main edit"], proj_dir)

    with pytest.raises(StateError, match="hit conflicts and was aborted"):
        merge_task(proj_dir, "T-001")

    assert not git_ops._rebase_in_progress(worktree)
    assert not git_ops._rebase_in_progress(proj_dir)
    status = _git(["status", "--porcelain"], worktree)
    assert status == ""
    # Main must remain unmerged with the task branch.
    merge_base = _git(["merge-base", "main", "task/demo-T-001"], proj_dir)
    tip = _git(["rev-parse", "task/demo-T-001"], proj_dir)
    assert merge_base != tip
    assert load_state(proj_dir)["cards"]["T-001"]["column"] != "done"


def test_developer_dispatch_attaches_orca_to_one_product_worktree(
    tmp_path: Path,
) -> None:
    """Orca attaches to the existing branch on initial dispatch and retry."""
    repo_root = tmp_path / "dispatch-wt"
    proj_dir, _projects_dir = _init_git_repo_with_project(repo_root, slug="demo")
    expected_wt = proj_dir / ".factory" / "worktrees" / "demo-T-001"
    assert not expected_wt.exists()

    result = dispatch_task(proj_dir, "T-001", agent="codex")
    assert expected_wt.is_dir()
    card = load_state(proj_dir)["cards"]["T-001"]
    assert card["branch"] == "task/demo-T-001"
    assert card["worktree_path"] == expected_wt.resolve().as_posix()

    mock = json.loads((proj_dir / ".sdd" / "orca-mock.json").read_text(encoding="utf-8"))
    worker = mock["workers"][result["dispatch_id"]]
    assert worker["worktree"] == f"path:{card['worktree_path']}"
    assert worker["name"] is None
    spec = Path(result["spec_file"]).read_text(encoding="utf-8")
    assert card["worktree_path"] in spec
    assert card["branch"] in spec
    retry = dispatch_task(
        proj_dir, "T-001", agent="codex", worktree="new-child", retry_of=result["dispatch_id"]
    )
    mock = json.loads((proj_dir / ".sdd" / "orca-mock.json").read_text(encoding="utf-8"))
    retry_worker = mock["workers"][retry["dispatch_id"]]
    assert retry_worker["worktree"] == worker["worktree"]
    assert retry_worker["name"] is None
    assert len(git_ops.list_worktrees(proj_dir)) == 2

    # ensure_task_worktree reuses the existing directory without error.
    reused = git_ops.ensure_task_worktree(proj_dir, "T-001")
    assert reused["reused"] is True
    assert reused["worktree_path"] == expected_wt.resolve().as_posix()
    assert reused["name"] == "demo-T-001"


def test_developer_rejects_foreign_or_unregistered_workspace(tmp_path: Path) -> None:
    proj_dir, _ = _init_git_repo_with_project(tmp_path / "dispatch", slug="demo")
    for selector in ("current", "new-top-level", f"path:{tmp_path.as_posix()}"):
        with pytest.raises(StateError, match="product worktree"):
            dispatch_task(proj_dir, "T-001", agent="codex", worktree=selector)
    state = load_state(proj_dir)
    state["cards"]["T-001"]["worktree_path"] = tmp_path.as_posix()
    save_state(proj_dir, state)
    with pytest.raises(StateError, match="product worktree"):
        dispatch_task(proj_dir, "T-001", agent="codex")
    assert len(git_ops.list_worktrees(proj_dir)) == 1


def test_worktree_direct_project_repo_root_and_errors(tmp_path: Path) -> None:
    non_git = tmp_path / "plain-dir"
    plain = init_project("plain", projects_dir=non_git, create_remote=False)
    assert resolve_repo_root(plain) == plain.resolve()

    missing = tmp_path / "missing-proj"
    missing.mkdir()
    with pytest.raises(StateError):
        resolve_repo_root(missing)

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
