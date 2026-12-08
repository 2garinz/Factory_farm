"""Isolated git worktree lifecycle, code-enforced owns validation, and review-gated merging."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from factory.cli.linters import matches_glob
from factory.cli.models import StateError, ValidationError, utc_now_iso
from factory.cli.specs_and_reviews import _find_task_in_yaml
from factory.cli.state import append_event, load_state, save_state, state_file_path


def _run_git(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    error_prefix: str = "Git command failed",
) -> str:
    """Execute a git command with explicit UTF-8 encoding and raise StateError on failure."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )
    except OSError as exc:
        raise StateError(f"{error_prefix}: {exc}") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        raise StateError(f"{error_prefix}: {detail}")
    return proc.stdout


def _probe_git(args: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run a read-only git probe returning the CompletedProcess with UTF-8 decoding."""
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise StateError(f"Failed to execute git: {exc}") from exc


def _write_temp_message_file(message: str) -> Path:
    """Write a multiline git commit/merge message to a temporary UTF-8 file."""
    fd, tmp_name = tempfile.mkstemp(prefix="factory-git-msg-", suffix=".txt")
    tmp_path = Path(tmp_name)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(message)
    return tmp_path


def resolve_repo_root(project_dir: Path) -> Path:
    """Resolve git repository root via `git rev-parse --show-toplevel` from project_dir."""
    if not project_dir.exists():
        raise StateError(f"Project directory does not exist: {project_dir}")
    proc = _probe_git(["rev-parse", "--show-toplevel"], cwd=project_dir)
    if proc.returncode != 0 or not proc.stdout.strip():
        detail = (proc.stderr or proc.stdout or "not a git repository").strip()
        raise StateError(f"Cannot resolve git repository root from {project_dir}: {detail}")
    return Path(proc.stdout.strip()).resolve()


def _parse_worktree_porcelain(output: str) -> list[dict[str, Any]]:
    """Parse `git worktree list --porcelain` output into structured entries."""
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            if current is not None:
                entries.append(current)
                current = None
            continue
        if line.startswith("worktree "):
            if current is not None:
                entries.append(current)
            wt_path = Path(line[len("worktree ") :].strip()).resolve().as_posix()
            current = {"path": wt_path, "head": None, "branch": None, "detached": False}
        elif current is not None:
            if line.startswith("HEAD "):
                current["head"] = line[len("HEAD ") :].strip()
            elif line.startswith("branch "):
                ref = line[len("branch ") :].strip()
                if ref.startswith("refs/heads/"):
                    ref = ref[len("refs/heads/") :]
                current["branch"] = ref
            elif line == "detached":
                current["detached"] = True
    if current is not None:
        entries.append(current)
    return entries


def list_worktrees(project_dir: Path) -> list[dict[str, Any]]:
    """List git worktrees for the repo containing project_dir, annotated with card IDs."""
    repo_root = resolve_repo_root(project_dir)
    stdout = _run_git(
        ["worktree", "list", "--porcelain"],
        cwd=repo_root,
        error_prefix="Failed to list git worktrees",
    )
    entries = _parse_worktree_porcelain(stdout)

    cards: dict[str, Any] = {}
    if state_file_path(project_dir).is_file():
        cards = load_state(project_dir).get("cards") or {}

    by_path: dict[str, str] = {}
    by_branch: dict[str, str] = {}
    for cid, card in cards.items():
        if not isinstance(card, dict):
            continue
        wt = card.get("worktree_path")
        br = card.get("branch")
        if wt:
            by_path[Path(wt).resolve().as_posix()] = cid
        if br:
            by_branch[str(br)] = cid

    for item in entries:
        cid = by_path.get(item["path"]) or (by_branch.get(item["branch"]) if item["branch"] else None)
        item["card_id"] = cid
    return entries


def create_task_worktree(
    project_dir: Path,
    task_id: str,
    *,
    base: str = "main",
    branch: str | None = None,
) -> dict[str, Any]:
    """Create an isolated child git worktree for a task and update card state."""
    state = load_state(project_dir)
    cards = state.setdefault("cards", {})
    card = cards.get(task_id)
    if card is None:
        raise StateError(
            f"Task card '{task_id}' not found in state.json. Run `plan-to-orca` or `card add` first."
        )

    repo_root = resolve_repo_root(project_dir)
    project_slug = state.get("project") or project_dir.name
    target_branch = branch or f"task/{project_slug}-{task_id}"
    worktree_dir = repo_root / ".factory" / "worktrees" / f"{project_slug}-{task_id}"

    if worktree_dir.exists():
        raise StateError(f"Worktree directory already exists: {worktree_dir}")
    worktree_dir.parent.mkdir(parents=True, exist_ok=True)

    branch_probe = _probe_git(
        ["show-ref", "--verify", "--quiet", f"refs/heads/{target_branch}"],
        cwd=repo_root,
    )
    if branch_probe.returncode == 0:
        existing_wts = _parse_worktree_porcelain(
            _run_git(
                ["worktree", "list", "--porcelain"],
                cwd=repo_root,
                error_prefix="Failed to inspect existing worktrees",
            )
        )
        for wt in existing_wts:
            if wt.get("branch") == target_branch:
                raise StateError(
                    f"Branch '{target_branch}' is already checked out in worktree '{wt['path']}'."
                )
        _run_git(
            ["worktree", "add", str(worktree_dir), target_branch],
            cwd=repo_root,
            error_prefix=f"Failed to attach worktree for existing branch '{target_branch}'",
        )
    else:
        base_probe = _probe_git(["rev-parse", "--verify", "--quiet", base], cwd=repo_root)
        if base_probe.returncode != 0:
            raise StateError(f"Base ref '{base}' does not exist in git repository.")
        _run_git(
            ["worktree", "add", "-b", target_branch, str(worktree_dir), base],
            cwd=repo_root,
            error_prefix=f"Failed to create worktree '{worktree_dir}' on branch '{target_branch}'",
        )

    now = utc_now_iso()
    wt_posix = worktree_dir.resolve().as_posix()
    card["worktree_path"] = wt_posix
    card["branch"] = target_branch
    card["column"] = "in_progress"
    if not card.get("started_at"):
        card["started_at"] = now
    card["updated_at"] = now
    save_state(project_dir, state)

    append_event(
        project_dir,
        action="worktree_created",
        message=f"Created isolated worktree {wt_posix} (branch={target_branch}, base={base})",
        stage=state.get("current_stage"),
        card_id=task_id,
        role="coordinator",
        vendor=card.get("author_vendor"),
    )
    return {
        "task_id": task_id,
        "branch": target_branch,
        "worktree_path": wt_posix,
        "base": base,
    }


def _parse_porcelain_paths(output: str) -> list[str]:
    """Parse `git status --porcelain -uall` lines into repo-relative forward-slash paths."""
    paths: list[str] = []
    for raw_line in output.splitlines():
        if len(raw_line) < 4:
            continue
        xy = raw_line[:2]
        rest = raw_line[3:].strip()
        if not rest:
            continue
        if ("R" in xy or "C" in xy) and " -> " in rest:
            old_p, new_p = rest.split(" -> ", 1)
            for candidate in (old_p, new_p):
                cleaned = candidate.strip().strip('"').replace("\\", "/")
                if cleaned:
                    paths.append(cleaned)
        else:
            cleaned = rest.strip('"').replace("\\", "/")
            if cleaned:
                paths.append(cleaned)
    return paths


def commit_task_worktree(
    project_dir: Path,
    task_id: str,
    *,
    summary: str,
    commit_type: str = "feat",
) -> dict[str, Any]:
    """Validate changed files against card owns globs and commit with agent attribution & trailers."""
    clean_type = commit_type.strip().lower()
    if clean_type not in {"feat", "fix"}:
        raise ValidationError(
            f"Invalid commit type '{commit_type}'. Expected 'feat' or 'fix'."
        )
    clean_summary = summary.strip()
    if not clean_summary:
        raise ValidationError("Commit summary cannot be empty.")

    state = load_state(project_dir)
    card = (state.get("cards") or {}).get(task_id)
    if card is None:
        raise StateError(
            f"Task card '{task_id}' not found in state.json. Run `plan-to-orca` or `card add` first."
        )

    repo_root = resolve_repo_root(project_dir)
    project_slug = state.get("project") or project_dir.name
    raw_wt = card.get("worktree_path")
    worktree_dir = (
        Path(raw_wt)
        if raw_wt
        else (repo_root / ".factory" / "worktrees" / f"{project_slug}-{task_id}")
    )
    if not worktree_dir.is_dir():
        raise StateError(
            f"Worktree directory not found for '{task_id}': {worktree_dir}. Run `worktree create` first."
        )

    proj_resolved = project_dir.resolve()
    if not proj_resolved.is_relative_to(repo_root):
        raise StateError(f"Project directory {project_dir} is outside repo root {repo_root}.")
    rel_proj = proj_resolved.relative_to(repo_root).as_posix()

    status_out = _run_git(
        ["-c", "core.quotePath=false", "status", "--porcelain", "-uall"],
        cwd=worktree_dir,
        error_prefix=f"Failed to inspect git status in {worktree_dir}",
    )
    changed_paths = _parse_porcelain_paths(status_out)
    if not changed_paths:
        raise StateError(f"No modified or untracked files to commit in {worktree_dir}.")

    owns_patterns = [p for p in (card.get("owns") or []) if isinstance(p, str) and p.strip()]
    if not owns_patterns:
        yaml_item = _find_task_in_yaml(project_dir, task_id)
        if yaml_item:
            owns_patterns = [
                p for p in (yaml_item.get("owns") or []) if isinstance(p, str) and p.strip()
            ]

    unauthorized: list[str] = []
    commit_candidates: list[str] = []
    for repo_rel in changed_paths:
        norm_rel = repo_rel.lstrip("./")
        if rel_proj == ".":
            if norm_rel == ".sdd" or norm_rel.startswith(".sdd/"):
                continue
            if not any(matches_glob(norm_rel, pat) for pat in owns_patterns):
                unauthorized.append(norm_rel)
            else:
                commit_candidates.append(norm_rel)
        else:
            prefix = f"{rel_proj}/"
            if norm_rel == rel_proj or norm_rel.startswith(prefix):
                rel_in_proj = norm_rel[len(prefix) :] if norm_rel.startswith(prefix) else ""
                if rel_in_proj == ".sdd" or rel_in_proj.startswith(".sdd/"):
                    continue
                if not any(
                    matches_glob(rel_in_proj, pat) or matches_glob(norm_rel, pat)
                    for pat in owns_patterns
                ):
                    unauthorized.append(rel_in_proj or norm_rel)
                else:
                    commit_candidates.append(norm_rel)
            else:
                if not any(matches_glob(norm_rel, pat) for pat in owns_patterns):
                    unauthorized.append(norm_rel)
                else:
                    commit_candidates.append(norm_rel)

    if unauthorized:
        raise ValidationError(
            f"Unauthorized file changes outside task '{task_id}' owns {owns_patterns}: "
            f"{', '.join(sorted(set(unauthorized)))}"
        )
    if not commit_candidates:
        raise StateError(
            f"No authorized product files to commit for '{task_id}' in {worktree_dir}."
        )

    _run_git(
        ["add", "-A"],
        cwd=worktree_dir,
        error_prefix=f"Failed to stage changes in {worktree_dir}",
    )

    reqs = [str(r) for r in (card.get("reqs") or []) if str(r).strip()]
    primary_req = reqs[0] if reqs else task_id
    reqs_line = ", ".join(reqs) if reqs else "none"
    vendor = (
        card.get("author_vendor")
        or (card.get("agent") or {}).get("vendor")
        or "claude"
    )
    author_name = f"Factory Developer ({vendor})"
    author_email = f"{vendor}-dev@factory-farm.ai"
    msg_body = (
        f"{clean_type}({primary_req}): {clean_summary}\n\n"
        f"REQ: {reqs_line}\n"
        f"Task: {task_id}\n"
        f"Author-Vendor: {vendor}\n"
    )

    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = author_name
    env["GIT_AUTHOR_EMAIL"] = author_email
    env["GIT_COMMITTER_NAME"] = author_name
    env["GIT_COMMITTER_EMAIL"] = author_email

    msg_file = _write_temp_message_file(msg_body)
    try:
        _run_git(
            ["commit", "-F", str(msg_file)],
            cwd=worktree_dir,
            env=env,
            error_prefix=f"Failed to commit changes for '{task_id}'",
        )
    finally:
        msg_file.unlink(missing_ok=True)

    commit_sha = _run_git(
        ["rev-parse", "HEAD"],
        cwd=worktree_dir,
        error_prefix="Failed to resolve commit SHA",
    ).strip()

    card["commit_sha"] = commit_sha
    if not card.get("author_vendor"):
        card["author_vendor"] = vendor
    card["updated_at"] = utc_now_iso()
    save_state(project_dir, state)

    append_event(
        project_dir,
        action="worktree_committed",
        message=f"Committed {clean_type}({primary_req}) for {task_id} ({commit_sha[:7]})",
        stage=state.get("current_stage"),
        card_id=task_id,
        role="developer",
        vendor=vendor,
    )
    return {
        "task_id": task_id,
        "commit_sha": commit_sha,
        "author_vendor": vendor,
        "files": commit_candidates,
    }


def merge_task(
    project_dir: Path,
    task_id: str,
    *,
    target: str = "main",
    cleanup: bool = True,
) -> dict[str, Any]:
    """Verify cross-vendor approval gate and merge task branch with --no-ff into target branch."""
    state = load_state(project_dir)
    card = (state.get("cards") or {}).get(task_id)
    if card is None:
        raise StateError(
            f"Task card '{task_id}' not found in state.json. Run `plan-to-orca` or `card add` first."
        )

    verdict = card.get("verdict")
    author_vendor = card.get("author_vendor")
    reviewer_vendor = card.get("reviewer_vendor")
    if verdict != "approve":
        raise StateError(
            f"Cannot merge '{task_id}': review verdict is '{verdict}' (expected 'approve')."
        )
    if not reviewer_vendor:
        raise StateError(
            f"Cannot merge '{task_id}': missing cross-vendor reviewer_vendor."
        )
    if reviewer_vendor == author_vendor:
        raise StateError(
            f"Cannot merge '{task_id}': reviewer_vendor '{reviewer_vendor}' "
            f"must differ from author_vendor '{author_vendor}'."
        )

    repo_root = resolve_repo_root(project_dir)
    project_slug = state.get("project") or project_dir.name
    branch = card.get("branch") or f"task/{project_slug}-{task_id}"
    raw_wt = card.get("worktree_path")
    worktree_dir = (
        Path(raw_wt)
        if raw_wt
        else (repo_root / ".factory" / "worktrees" / f"{project_slug}-{task_id}")
    )

    branch_probe = _probe_git(
        ["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=repo_root,
    )
    if branch_probe.returncode != 0:
        raise StateError(f"Task branch '{branch}' does not exist in repository.")

    current_branch = _run_git(
        ["rev-parse", "--abbrev-ref", "HEAD"],
        cwd=repo_root,
        error_prefix="Failed to detect current branch",
    ).strip()
    if current_branch != target:
        _run_git(
            ["checkout", target],
            cwd=repo_root,
            error_prefix=f"Failed to checkout target branch '{target}'",
        )

    reqs = [str(r) for r in (card.get("reqs") or []) if str(r).strip()]
    primary_req = reqs[0] if reqs else task_id
    reqs_line = ", ".join(reqs) if reqs else "none"
    merge_msg = (
        f"Merge {branch} into {target} ({primary_req})\n\n"
        f"REQ: {reqs_line}\n"
        f"Task: {task_id}\n"
        f"Author-Vendor: {author_vendor or 'unknown'}\n"
        f"Reviewer-Vendor: {reviewer_vendor}\n"
    )

    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Factory Integrator (coordinator)"
    env["GIT_AUTHOR_EMAIL"] = "coordinator@factory-farm.ai"
    env["GIT_COMMITTER_NAME"] = "Factory Integrator (coordinator)"
    env["GIT_COMMITTER_EMAIL"] = "coordinator@factory-farm.ai"

    msg_file = _write_temp_message_file(merge_msg)
    try:
        merge_proc = subprocess.run(
            ["git", "merge", "--no-ff", branch, "-F", str(msg_file)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )
        if merge_proc.returncode != 0:
            _probe_git(["merge", "--abort"], cwd=repo_root)
            detail = (
                merge_proc.stderr or merge_proc.stdout or f"exit code {merge_proc.returncode}"
            ).strip()
            raise StateError(f"Failed to merge '{branch}' into '{target}': {detail}")
    finally:
        msg_file.unlink(missing_ok=True)

    merged_commit = _run_git(
        ["rev-parse", "HEAD"],
        cwd=repo_root,
        error_prefix="Failed to resolve merge commit SHA",
    ).strip()

    if cleanup:
        registered_paths = {
            wt["path"]
            for wt in _parse_worktree_porcelain(
                _run_git(
                    ["worktree", "list", "--porcelain"],
                    cwd=repo_root,
                    error_prefix="Failed to list worktrees for cleanup",
                )
            )
        }
        wt_posix = worktree_dir.resolve().as_posix()
        if worktree_dir.exists() or wt_posix in registered_paths:
            _run_git(
                ["worktree", "remove", "--force", str(worktree_dir)],
                cwd=repo_root,
                error_prefix=f"Failed to remove worktree '{worktree_dir}'",
            )
        _run_git(
            ["branch", "-d", branch],
            cwd=repo_root,
            error_prefix=f"Failed to delete branch '{branch}'",
        )
        card["worktree_path"] = None

    card["column"] = "done"
    card["merged_commit"] = merged_commit
    card["orca_status"] = "completed"
    card["updated_at"] = utc_now_iso()
    save_state(project_dir, state)

    append_event(
        project_dir,
        action="task_merged",
        message=(
            f"Merged '{branch}' into '{target}' ({merged_commit[:7]}; "
            f"author={author_vendor}, reviewer={reviewer_vendor})"
        ),
        stage=state.get("current_stage"),
        card_id=task_id,
        role="coordinator",
        vendor=reviewer_vendor,
    )
    return {
        "task_id": task_id,
        "branch": branch,
        "target": target,
        "merged_commit": merged_commit,
        "cleaned_up": cleanup,
    }
