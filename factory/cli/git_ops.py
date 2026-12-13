"""Isolated git worktree lifecycle, code-enforced owns validation, and review-gated merging."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from factory.cli.linters import matches_glob
from factory.cli.repo_config import load_repo_config
from factory.cli.models import VALID_VENDORS, StateError, ValidationError, utc_now_iso
from factory.cli.specs_and_reviews import (
    _find_task_in_yaml,
    get_available_vendors,
    resolve_role_agent,
    verify_review_approval,
)
from factory.cli.state import (
    append_event,
    load_pipeline_config,
    load_state,
    project_path,
    project_tmp,
    save_state,
    state_file_path,
)

_TEST_OUTPUT_LIMIT = 2000


def _run_git(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    error_prefix: str = "Git command failed",
    decoding_errors: str = "replace",
) -> str:
    """Execute a git command with explicit UTF-8 encoding and raise StateError on failure."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors=decoding_errors,
            env=env,
            check=False,
        )
    except OSError as exc:
        raise StateError(f"{error_prefix}: {exc}") from exc
    except UnicodeError as exc:
        raise StateError(f"{error_prefix}: Git did not return valid UTF-8.") from exc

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


def _write_temp_message_file(project_dir: Path, message: str) -> Path:
    """Write a multiline git commit/merge message to a temporary UTF-8 file."""
    fd, tmp_name = tempfile.mkstemp(dir=project_tmp(project_dir), prefix="git-msg-", suffix=".txt")
    tmp_path = Path(tmp_name)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(message)
    return tmp_path


PROJECT_GITIGNORE = """# Dependencies & build
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
.coverage
htmlcov/
node_modules/
dist/
build/
coverage/
*.egg-info/

# Runtime / local
*.db
*.db-journal
*.db-wal
*.sqlite
*.sqlite-*
.factory/tmp/
.factory/worktrees/
.sdd/specs/dry-run/
playwright-report/
test-results/
orca-mock.json
"""

PROJECT_README_TEMPLATE = """# {title}

Product repository produced by [Factory Farm](https://github.com/2garinz/Factory_farm) (SDD multi-agent factory).

## Layout

- `src/` — application code
- `tests/` — automated tests
- `.sdd/` — Spec-Driven Development artifacts (brief, spec, design, tasks, reviews, reports)

## Commands

```text
# From this repository in PowerShell, set $factoryRoot to the Factory Farm checkout.
$env:FACTORY_PROJECT_DIR = $PWD.Path
uv run --project $factoryRoot factory lint spec {slug}
uv run --project $factoryRoot factory lint tasks {slug}
uv run --project $factoryRoot factory trace {slug} --strict
```
"""


def resolve_repo_root(project_dir: Path) -> Path:
    """Resolve the **product** git root — must be the project directory itself.

    Each ``projects/<slug>/`` is its own repository (code + ``.sdd`` + tests).
    A parent Factory Farm monorepo must not be used as the product git root.
    """
    if not project_dir.exists():
        raise StateError(f"Project directory does not exist: {project_dir}")
    project_dir = project_dir.resolve()
    proc = _probe_git(["rev-parse", "--show-toplevel"], cwd=project_dir)
    if proc.returncode != 0 or not proc.stdout.strip():
        detail = (proc.stderr or proc.stdout or "not a git repository").strip()
        raise StateError(
            f"Project '{project_dir.name}' is not a git repository ({detail}). "
            "Run `uv run factory init` or `uv run factory repo ensure`."
        )
    root = Path(proc.stdout.strip()).resolve()
    if not _same_directory(root, project_dir):
        raise StateError(
            f"Project '{project_dir.name}' must be its own git repo, but git root is '{root}'. "
            "Run `uv run factory repo ensure <project>` to initialize a nested repository."
        )
    return root


def _skip_github_requested() -> bool:
    return os.environ.get("FACTORY_SKIP_GITHUB", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def ensure_project_git_repo(
    project_dir: Path,
    *,
    slug: str | None = None,
    title: str | None = None,
    create_remote: bool = True,
    private: bool | None = None,
) -> dict[str, Any]:
    """Ensure ``project_dir`` is a standalone git repo with scaffold + optional GitHub remote.

    Layout committed on first init: ``src/``, ``tests/``, ``.sdd/``, README, ``.gitignore``.
    """
    project_dir = project_dir.resolve()
    if not project_dir.is_dir():
        raise StateError(f"Project directory does not exist: {project_dir}")

    project_slug = slug or project_dir.name
    project_title = title or project_slug.replace("-", " ").replace("_", " ").title()
    created_git = False
    initial_commit = False

    git_dir = project_dir / ".git"
    if not git_dir.exists():
        _run_git(
            ["init", "-b", "main"],
            cwd=project_dir,
            error_prefix="Failed to git init project repository",
        )
        _run_git(["config", "user.email", "factory-bot@users.noreply.github.com"], cwd=project_dir)
        _run_git(["config", "user.name", "Factory Farm"], cwd=project_dir)
        created_git = True

    gitignore = project_dir / ".gitignore"
    if not gitignore.is_file():
        gitignore.write_text(PROJECT_GITIGNORE, encoding="utf-8", newline="\n")
    readme = project_dir / "README.md"
    if not readme.is_file():
        readme.write_text(
            PROJECT_README_TEMPLATE.format(title=project_title, slug=project_slug),
            encoding="utf-8",
            newline="\n",
        )
    (project_dir / "src").mkdir(parents=True, exist_ok=True)
    (project_dir / "tests").mkdir(parents=True, exist_ok=True)
    (project_dir / ".sdd").mkdir(parents=True, exist_ok=True)

    status = _probe_git(["status", "--porcelain"], cwd=project_dir)
    if status.returncode == 0 and status.stdout.strip():
        _run_git(["add", "-A"], cwd=project_dir, error_prefix="Failed to stage project files")
        msg_path = _write_temp_message_file(
            project_dir,
            f"chore: initialize {project_slug} product repository\n\n"
            "Includes src/, tests/, and .sdd/ SDD workspace.\n"
        )
        try:
            _run_git(
                ["commit", "-F", str(msg_path)],
                cwd=project_dir,
                error_prefix="Failed to create initial project commit",
            )
        finally:
            msg_path.unlink(missing_ok=True)
        initial_commit = True

    remote_url: str | None = None
    remote_created = False
    want_remote = create_remote and not _skip_github_requested() and load_repo_config().publish
    if want_remote:
        remote_info = publish_project_github(project_dir, private=private, repo_name=project_slug)
        remote_url = remote_info.get("url")
        remote_created = bool(remote_info.get("created"))

    return {
        "project_dir": project_dir.as_posix(),
        "slug": project_slug,
        "created_git": created_git,
        "initial_commit": initial_commit,
        "remote_url": remote_url,
        "remote_created": remote_created,
        "skipped_github": not want_remote,
    }


def publish_project_github(
    project_dir: Path,
    *,
    private: bool | None = None,
    repo_name: str | None = None,
) -> dict[str, Any]:
    """Create or attach a GitHub remote for the product repo via ``gh`` and push ``main``."""
    project_dir = resolve_repo_root(project_dir)
    name = repo_name or project_dir.name
    config = load_repo_config()
    env = None
    if config.token_env:
        token = os.environ.get(config.token_env)
        if not token:
            raise StateError(f"Set {config.token_env} to the publishing account's GitHub token.")
        env = {**os.environ, "GH_TOKEN": token, "GH_HOST": "github.com"}
        # Use the same identity for gh and its child git push, including SSH-style origins.
        options = [
            ("credential.https://github.com.helper", ""),
            ("credential.https://github.com.helper", "!gh auth git-credential"),
            ("url.https://github.com/.insteadOf", "git@github.com:"),
            ("url.https://github.com/.insteadOf", "ssh://git@github.com/"),
        ]
        offset = int(env.get("GIT_CONFIG_COUNT", "0"))
        for i, (key, value) in enumerate(options, offset):
            env[f"GIT_CONFIG_KEY_{i}"] = key
            env[f"GIT_CONFIG_VALUE_{i}"] = value
        env["GIT_CONFIG_COUNT"] = str(offset + len(options))

    remote = _probe_git(["remote", "get-url", "origin"], cwd=project_dir)
    if remote.returncode == 0 and remote.stdout.strip():
        url = remote.stdout.strip()
        _run_git(
            ["push", "-u", "origin", "HEAD"], cwd=project_dir, env=env,
            error_prefix=f"origin exists ({url}) but push failed",
        )
        return {"url": url, "created": False, "pushed": True}

    if private is None:
        private = config.private
    visibility = "--private" if private else "--public"
    cmd = [
        "gh",
        "repo",
        "create",
        f"{config.owner}/{name}" if config.owner else name,
        visibility,
        "--source",
        str(project_dir),
        "--remote",
        "origin",
        "--push",
    ]
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise StateError(
            f"Failed to run `gh` ({exc}). Install GitHub CLI and run `gh auth login`."
        ) from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        raise StateError(
            "GitHub repo create failed. Run `gh auth login`, then "
            f"`uv run factory repo publish {name}`.\n{detail}"
        )

    url_proc = _probe_git(["remote", "get-url", "origin"], cwd=project_dir)
    url = (url_proc.stdout or "").strip() or None
    # gh often prints the https URL on stdout
    if not url:
        for line in (proc.stdout or "").splitlines():
            line = line.strip()
            if line.startswith("https://") or line.startswith("git@"):
                url = line
                break
    return {"url": url, "created": True, "pushed": True, "gh_stdout": (proc.stdout or "").strip()}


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
    default_branch, basename = task_worktree_identity(project_slug, task_id)
    target_branch = branch or default_branch
    worktree_dir = project_path(repo_root, Path(".factory/worktrees") / basename)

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


def task_worktree_identity(project_slug: str, task_id: str) -> tuple[str, str]:
    """Return (branch, worktree_dir_basename) using factory naming.

    Convention:
    - branch: ``task/{project_slug}-{task_id}``
    - directory: ``{project_slug}-{task_id}``
    - path: ``.factory/worktrees/{project_slug}-{task_id}``
    """
    safe_id = task_id.replace("/", "_").replace("\\", "_")
    basename = f"{project_slug}-{safe_id}"
    return f"task/{basename}", basename


def _same_directory(left: Path, right: Path) -> bool:
    """Compare directory identities, including Windows extended and short paths."""
    try:
        return left.samefile(right)
    except OSError:
        return False  # Git may still list a removed worktree.


def task_worktree_path(project_dir: Path, basename: str, card: dict[str, Any]) -> Path:
    """Resolve the same location for the exported task spec, provisioning and dispatch."""
    saved = card.get("worktree_path")
    if saved and Path(saved).is_dir():
        resolved = Path(saved).resolve()
        for parent in resolved.parents:
            if _same_directory(parent, project_dir):
                return project_dir.resolve() / resolved.relative_to(parent)
        raise StateError(f"Expected product worktree inside '{project_dir}', got '{saved}'.")
    return project_path(project_dir, Path(".factory/worktrees") / basename)


def ensure_task_worktree(
    project_dir: Path,
    task_id: str,
    *,
    base: str = "main",
    allow_record_only: bool = False,
) -> dict[str, Any]:
    """Create or reuse the factory worktree for a task; always persist branch naming on the card.

    Dry-run sandboxes without a Git repository may explicitly allow recording only the branch.
    """
    state = load_state(project_dir)
    cards = state.setdefault("cards", {})
    card = cards.get(task_id)
    if card is None:
        raise StateError(
            f"Task card '{task_id}' not found in state.json. Run `plan-to-orca` or `card add` first."
        )

    project_slug = state.get("project") or project_dir.name
    branch, basename = task_worktree_identity(project_slug, task_id)
    target_branch = card.get("branch") or branch

    try:
        repo_root = resolve_repo_root(project_dir)
    except StateError:
        if not allow_record_only:
            raise
        card["branch"] = target_branch
        card["updated_at"] = utc_now_iso()
        save_state(project_dir, state)
        return {
            "task_id": task_id,
            "branch": target_branch,
            "worktree_path": None,
            "name": basename,
            "base": base,
            "reused": False,
            "recorded_only": True,
        }

    worktree_dir = task_worktree_path(repo_root, basename, card)
    if worktree_dir.is_dir():
        # A saved path may point at an old Orca child of the factory itself.
        if _same_directory(worktree_dir, repo_root) or not any(
            wt["branch"] == target_branch and _same_directory(Path(wt["path"]), worktree_dir)
            for wt in list_worktrees(repo_root)
        ):
            raise StateError(
                f"Expected product worktree for branch '{target_branch}' at '{worktree_dir}'."
            )
        resolve_repo_root(worktree_dir)
        now = utc_now_iso()
        wt_posix = worktree_dir.resolve().as_posix()
        card["worktree_path"] = wt_posix
        card["branch"] = target_branch
        if card.get("column") not in {"in_progress", "review", "done"}:
            card["column"] = "in_progress"
        if not card.get("started_at"):
            card["started_at"] = now
        card["updated_at"] = now
        save_state(project_dir, state)
        return {
            "task_id": task_id,
            "branch": target_branch,
            "worktree_path": wt_posix,
            "name": basename,
            "base": base,
            "reused": True,
        }

    created = create_task_worktree(
        project_dir, task_id, base=base, branch=target_branch,
    )
    return {
        **created,
        "name": basename,
        "reused": False,
    }


def _changed_paths(cwd: Path, *diff_args: str) -> list[str]:
    """List actual index or branch changes with both sides of renames represented."""
    output = _run_git(
        ["diff", "--name-only", "--no-renames", "--ignore-submodules=none", "-z", *diff_args, "--"],
        cwd=cwd,
        error_prefix="Failed to inspect changed paths",
        decoding_errors="strict",
    )
    return output.split("\0")[:-1]


def validate_task_owns(
    project_dir: Path,
    repo_root: Path,
    task_id: str,
    card: dict[str, Any],
    changed_paths: list[str],
) -> None:
    """Reject paths outside task owns using the configured project or repository paths."""
    proj_resolved = project_dir.resolve()
    if not proj_resolved.is_relative_to(repo_root):
        raise StateError(f"Project directory {project_dir} is outside repo root {repo_root}.")
    rel_proj = proj_resolved.relative_to(repo_root).as_posix()
    prefix = f"{rel_proj}/"

    owns_patterns = [p for p in (card.get("owns") or []) if isinstance(p, str) and p.strip()]
    if not owns_patterns:
        yaml_item = _find_task_in_yaml(project_dir, task_id)
        if yaml_item:
            owns_patterns = [
                p for p in (yaml_item.get("owns") or []) if isinstance(p, str) and p.strip()
            ]

    unauthorized = []
    for path in changed_paths:
        project_path = path.removeprefix(prefix) if rel_proj != "." else path
        # A Git path containing a literal backslash or surrounding whitespace must not
        # match another path after the glob matcher's normalization.
        candidates = [
            p for p in {path, project_path} if p == p.strip() and "\\" not in p and "\n" not in p
        ]
        if not any(matches_glob(p, pattern) for p in candidates for pattern in owns_patterns):
            unauthorized.append(path)

    if unauthorized:
        raise ValidationError(
            f"Unauthorized file changes outside task '{task_id}' owns {owns_patterns}: "
            f"{', '.join(sorted(set(unauthorized)))}"
        )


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
    _, basename = task_worktree_identity(project_slug, task_id)
    worktree_dir = task_worktree_path(repo_root, basename, card)
    if not worktree_dir.is_dir():
        raise StateError(
            f"Worktree directory not found for '{task_id}': {worktree_dir}. Run `worktree create` first."
        )

    status_out = _run_git(
        ["status", "--porcelain=v1", "--no-renames", "--ignore-submodules=none", "-z", "-uall"],
        cwd=worktree_dir,
        error_prefix=f"Failed to inspect git status in {worktree_dir}",
        decoding_errors="strict",
    )
    entries = status_out.split("\0")[:-1]
    changed_paths = [entry[3:] for entry in entries]
    if not changed_paths:
        raise StateError(f"No modified or untracked files to commit in {worktree_dir}.")

    validate_task_owns(project_dir, repo_root, task_id, card, changed_paths)
    paths_to_stage = list(dict.fromkeys(entry[3:] for entry in entries if entry[1] != " "))
    if paths_to_stage:
        pathspec_file = _write_temp_message_file(repo_root, "\0".join(paths_to_stage) + "\0")
        try:
            _run_git(
                [
                    "--literal-pathspecs", "add", "-A",
                    f"--pathspec-from-file={pathspec_file}", "--pathspec-file-nul",
                ],
                cwd=worktree_dir,
                error_prefix=f"Failed to stage task changes in {worktree_dir}",
            )
        finally:
            pathspec_file.unlink(missing_ok=True)

    commit_candidates = _changed_paths(worktree_dir, "--cached")
    validate_task_owns(project_dir, repo_root, task_id, card, commit_candidates)
    if not commit_candidates:
        raise StateError(
            f"No staged changes to commit for '{task_id}' in {worktree_dir}."
        )

    reqs = [str(r) for r in (card.get("reqs") or []) if str(r).strip()]
    primary_req = reqs[0] if reqs else task_id
    reqs_line = ", ".join(reqs) if reqs else "none"
    vendor = (
        card.get("author_vendor")
        or (card.get("agent") or {}).get("vendor")
        or resolve_role_agent("developer")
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

    msg_file = _write_temp_message_file(repo_root, msg_body)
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
    card["verdict"] = None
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


def _truncate_output(text: str, limit: int = _TEST_OUTPUT_LIMIT) -> str:
    """Truncate long command output for error messages."""
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[:limit]}\n... (truncated, {len(cleaned)} chars total)"


def detect_project_test_command(project_dir: Path) -> list[str] | None:
    """Detect a deterministic project test command (pytest via uv, or npm/vitest)."""
    pyproject = project_dir / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(encoding="utf-8")
        lowered = text.lower()
        if "pytest" in lowered or "[tool.pytest" in lowered:
            return ["uv", "run", "pytest"]

    package_json = project_dir / "package.json"
    if package_json.is_file():
        try:
            payload = json.loads(package_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise StateError(f"Invalid package.json in {project_dir}: {exc}") from exc
        if not isinstance(payload, dict):
            raise StateError(f"Invalid package.json in {project_dir}: expected a JSON object.")
        scripts = payload.get("scripts") if isinstance(payload.get("scripts"), dict) else {}
        if "test" in scripts:
            # Windows CreateProcess without shell=True does not resolve PATHEXT (.cmd).
            npm = "npm.cmd" if os.name == "nt" else "npm"
            return [npm, "test"]
        deps: dict[str, Any] = {}
        for key in ("dependencies", "devDependencies"):
            section = payload.get(key)
            if isinstance(section, dict):
                deps.update(section)
        if "vitest" in deps:
            npx = "npx.cmd" if os.name == "nt" else "npx"
            return [npx, "vitest", "run"]
    return None


def run_project_tests(project_dir: Path) -> dict[str, Any]:
    """Run detected project tests; raise StateError on failure. Skip when no runner found."""
    command = detect_project_test_command(project_dir)
    if not command:
        return {"skipped": True, "command": None, "exit_code": None}

    try:
        proc = subprocess.run(
            command,
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise StateError(
            f"Pre-merge tests could not be started ({' '.join(command)}): {exc}"
        ) from exc

    if proc.returncode != 0:
        combined = "\n".join(
            part for part in (proc.stdout or "", proc.stderr or "") if part.strip()
        )
        detail = _truncate_output(combined or f"exit code {proc.returncode}")
        raise StateError(
            f"Pre-merge tests failed for {project_dir} "
            f"(exit {proc.returncode}, command: {' '.join(command)}):\n{detail}"
        )
    return {"skipped": False, "command": command, "exit_code": 0}


def _resolve_task_worktree(
    repo_root: Path,
    project_slug: str,
    task_id: str,
    card: dict[str, Any],
    branch: str,
) -> Path | None:
    """Return the task worktree path when it exists and checks out the task branch."""
    candidates: list[Path] = []
    raw = card.get("worktree_path")
    if raw:
        candidates.append(Path(raw))
    candidates.append(repo_root / ".factory" / "worktrees" / f"{project_slug}-{task_id}")

    seen: set[str] = set()
    for path in candidates:
        key = path.resolve().as_posix() if path.exists() else path.as_posix()
        if key in seen:
            continue
        seen.add(key)
        if not path.is_dir():
            continue
        head_branch = _probe_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=path)
        if head_branch.returncode == 0 and head_branch.stdout.strip() == branch:
            return path.resolve()
    return None


def _project_dir_in_worktree(
    project_dir: Path,
    repo_root: Path,
    worktree: Path | None,
) -> Path:
    """Map the project directory into a task worktree when one is available."""
    if worktree is None:
        return project_dir.resolve()
    proj_resolved = project_dir.resolve()
    if not proj_resolved.is_relative_to(repo_root):
        raise StateError(f"Project directory {project_dir} is outside repo root {repo_root}.")
    rel = proj_resolved.relative_to(repo_root)
    return (worktree / rel).resolve()


def _rebase_in_progress(cwd: Path) -> bool:
    """Return True when a rebase is in progress in the given git directory."""
    probe = _probe_git(["rev-parse", "--git-path", "rebase-merge"], cwd=cwd)
    if probe.returncode == 0:
        path = Path(probe.stdout.strip())
        if not path.is_absolute():
            path = cwd / path
        if path.is_dir():
            return True
    probe = _probe_git(["rev-parse", "--git-path", "rebase-apply"], cwd=cwd)
    if probe.returncode == 0:
        path = Path(probe.stdout.strip())
        if not path.is_absolute():
            path = cwd / path
        if path.is_dir():
            return True
    return False


def _abort_rebase(cwd: Path) -> None:
    """Abort an in-progress rebase; ignore when none is active."""
    if _rebase_in_progress(cwd):
        _probe_git(["rebase", "--abort"], cwd=cwd)


def rebase_task_onto_target(
    repo_root: Path,
    branch: str,
    target: str,
    *,
    task_id: str,
    worktree: Path | None,
) -> dict[str, Any]:
    """Rebase task branch onto current target HEAD. Abort cleanly on conflict."""
    target_sha = _run_git(
        ["rev-parse", "--verify", target],
        cwd=repo_root,
        error_prefix=f"Cannot resolve merge target '{target}'",
    ).strip()
    branch_sha = _run_git(
        ["rev-parse", "--verify", branch],
        cwd=repo_root,
        error_prefix=f"Cannot resolve task branch '{branch}'",
    ).strip()
    if branch_sha == target_sha:
        raise StateError(
            f"Cannot merge '{task_id}': branch '{branch}' has no commits beyond '{target}'."
        )
    if _is_ancestor(repo_root, target_sha, branch_sha):
        return {
            "rebased": False,
            "reviewed_sha": branch_sha,
            "tip_sha": branch_sha,
            "target_sha": target_sha,
            "rebase_cwd": str(worktree or repo_root),
        }

    rebase_cwd = worktree if worktree is not None else repo_root
    status = _run_git(
        ["status", "--porcelain", "--untracked-files=all"],
        cwd=rebase_cwd,
        error_prefix=f"Failed to inspect status before rebase in {rebase_cwd}",
    )
    if status.strip():
        raise StateError(
            f"Cannot merge '{task_id}': cannot rebase '{branch}' onto '{target}' because "
            f"{rebase_cwd} has local changes. Commit, stash, or remove them, then retry."
        )

    original_branch: str | None = None
    if worktree is None:
        original_branch = _run_git(
            ["rev-parse", "--abbrev-ref", "HEAD"],
            cwd=repo_root,
            error_prefix="Failed to detect current branch before rebase",
        ).strip()
        rebase_proc = _probe_git(["rebase", target, branch], cwd=repo_root)
    else:
        current = _run_git(
            ["rev-parse", "--abbrev-ref", "HEAD"],
            cwd=worktree,
            error_prefix=f"Failed to detect branch in worktree {worktree}",
        ).strip()
        if current != branch:
            _run_git(
                ["switch", "--", branch],
                cwd=worktree,
                error_prefix=f"Failed to switch worktree to '{branch}' before rebase",
            )
        rebase_proc = _probe_git(["rebase", target], cwd=worktree)

    if rebase_proc.returncode != 0:
        _abort_rebase(rebase_cwd)
        if worktree is None and original_branch:
            current = _probe_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
            if (
                current.returncode == 0
                and current.stdout.strip() not in {original_branch, "HEAD"}
                and not _rebase_in_progress(repo_root)
            ):
                _probe_git(["switch", "--", original_branch], cwd=repo_root)
        detail = _truncate_output(
            (rebase_proc.stderr or rebase_proc.stdout or f"exit code {rebase_proc.returncode}")
        )
        raise StateError(
            f"Cannot merge '{task_id}': rebase of '{branch}' onto '{target}' hit conflicts and was "
            f"aborted. Resolve conflicts in the task branch/worktree, re-test, get a fresh "
            f"cross-vendor review of the new tip, then retry `factory merge`. Detail: {detail}"
        )

    tip_sha = _run_git(
        ["rev-parse", "HEAD"],
        cwd=rebase_cwd,
        error_prefix=f"Failed to resolve rebased tip of '{branch}'",
    ).strip()
    if worktree is None and original_branch and original_branch != branch:
        _run_git(
            ["switch", "--", original_branch],
            cwd=repo_root,
            error_prefix=f"Failed to restore branch '{original_branch}' after rebase",
        )
    return {
        "rebased": True,
        "reviewed_sha": branch_sha,
        "tip_sha": tip_sha,
        "target_sha": target_sha,
        "rebase_cwd": str(rebase_cwd),
    }


def merge_task(
    project_dir: Path,
    task_id: str,
    *,
    target: str = "main",
    cleanup: bool = True,
) -> dict[str, Any]:
    """Verify cross-vendor approval, rebase onto target, run tests, then --no-ff merge."""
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
    if author_vendor not in VALID_VENDORS or reviewer_vendor not in VALID_VENDORS:
        raise StateError(
            f"Cannot merge '{task_id}': missing or invalid author/reviewer vendor."
        )
    if reviewer_vendor == author_vendor:
        cfg = load_pipeline_config()
        cfg_policy = cfg.get("review_policy") if isinstance(cfg.get("review_policy"), dict) else {}
        pool_lt = cfg_policy.get("allow_same_vendor_when_pool_lt", 2)
        try:
            threshold = int(pool_lt) if pool_lt is not None else 2
        except (TypeError, ValueError):
            threshold = 2
        pool = get_available_vendors(probe=False, excluded=state.get("degraded_vendors") or [])
        if len(pool) >= threshold:
            raise StateError(
                f"Cannot merge '{task_id}': reviewer_vendor '{reviewer_vendor}' "
                f"must differ from author_vendor '{author_vendor}'."
            )

    repo_root = resolve_repo_root(project_dir)
    project_slug = state.get("project") or project_dir.name
    branch = card.get("branch") or f"task/{project_slug}-{task_id}"
    reviewed_sha = _run_git(
        ["show-ref", "--verify", "--hash", f"refs/heads/{branch}"],
        cwd=repo_root,
        error_prefix=f"Cannot resolve task branch '{branch}'",
    ).strip()
    target_sha = _run_git(
        ["show-ref", "--verify", "--hash", f"refs/heads/{target}"],
        cwd=repo_root,
        error_prefix=f"Cannot resolve merge target '{target}'",
    ).strip()
    if reviewed_sha == target_sha:
        raise StateError(
            f"Cannot merge '{task_id}': branch '{branch}' has no commits beyond '{target}'."
        )

    review_path = verify_review_approval(
        project_dir, task_id, card, branch=branch, commit_sha=reviewed_sha
    )

    worktree = _resolve_task_worktree(repo_root, project_slug, task_id, card, branch)
    rebase_info = rebase_task_onto_target(
        repo_root,
        branch,
        target,
        task_id=task_id,
        worktree=worktree,
    )
    tip_sha = rebase_info["tip_sha"]
    target_sha = _run_git(
        ["show-ref", "--verify", "--hash", f"refs/heads/{target}"],
        cwd=repo_root,
        error_prefix=f"Cannot resolve merge target '{target}' after rebase",
    ).strip()
    if not _is_ancestor(repo_root, target_sha, tip_sha):
        raise StateError(
            f"Cannot merge '{task_id}': after rebase, '{target}' is still not an ancestor of '{branch}'."
        )

    validate_task_owns(
        project_dir, repo_root, task_id, card, _changed_paths(repo_root, target_sha, tip_sha)
    )

    test_cwd = _project_dir_in_worktree(project_dir, repo_root, worktree)
    test_result = run_project_tests(test_cwd)

    current_branch = _run_git(
        ["rev-parse", "--abbrev-ref", "HEAD"],
        cwd=repo_root,
        error_prefix="Failed to detect current branch",
    ).strip()
    if current_branch != target:
        _run_git(
            ["switch", "--", target],
            cwd=repo_root,
            error_prefix=f"Failed to checkout target branch '{target}'",
        )
    if _run_git(["rev-parse", "HEAD"], cwd=repo_root).strip() != target_sha:
        raise StateError(f"Cannot merge '{task_id}': merge target changed during validation. Retry.")
    if _probe_git(["rev-parse", "--verify", "--quiet", "MERGE_HEAD"], cwd=repo_root).returncode == 0:
        raise StateError(f"Cannot merge '{task_id}': finish the merge already in progress.")

    reqs = [str(r) for r in (card.get("reqs") or []) if str(r).strip()]
    primary_req = reqs[0] if reqs else task_id
    reqs_line = ", ".join(reqs) if reqs else "none"
    merge_msg = (
        f"Merge {branch} into {target} ({primary_req})\n\n"
        f"REQ: {reqs_line}\n"
        f"Task: {task_id}\n"
        f"Author-Vendor: {author_vendor or 'unknown'}\n"
        f"Reviewer-Vendor: {reviewer_vendor}\n"
        f"Reviewed-Commit: {reviewed_sha}\n"
        f"Merged-Tip: {tip_sha}\n"
        f"Review-Report: {review_path.relative_to(repo_root).as_posix()}\n"
    )

    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Factory Integrator (coordinator)"
    env["GIT_AUTHOR_EMAIL"] = "coordinator@factory-farm.ai"
    env["GIT_COMMITTER_NAME"] = "Factory Integrator (coordinator)"
    env["GIT_COMMITTER_EMAIL"] = "coordinator@factory-farm.ai"

    msg_file = _write_temp_message_file(repo_root, merge_msg)
    try:
        merge_proc = subprocess.run(
            ["git", "merge", "--no-ff", tip_sha, "-F", str(msg_file)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )
        if merge_proc.returncode != 0:
            merge_head = _probe_git(["rev-parse", "--verify", "--quiet", "MERGE_HEAD"], cwd=repo_root)
            if merge_head.returncode == 0 and merge_head.stdout.strip() == tip_sha:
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

    card["column"] = "done"
    card["commit_sha"] = tip_sha
    card["merged_commit"] = merged_commit
    card["orca_status"] = "completed"
    card["updated_at"] = utc_now_iso()
    save_state(project_dir, state)

    cleaned_up = False
    cleanup_note = None
    if cleanup:
        try:
            _clean_merged_worktree(repo_root, branch, tip_sha)
        except StateError as exc:
            cleanup_note = str(exc)
        else:
            cleaned_up = True
            card["worktree_path"] = None
            save_state(project_dir, state)

    append_event(
        project_dir,
        action="task_merged",
        message=(
            f"Merged '{branch}' into '{target}' ({merged_commit[:7]}; "
            f"author={author_vendor}, reviewer={reviewer_vendor}"
            f"{'; rebased' if rebase_info['rebased'] else ''}"
            f"{'; tests skipped' if test_result.get('skipped') else ''})"
            + (f". {cleanup_note}" if cleanup_note else "")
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
        "reviewed_sha": reviewed_sha,
        "tip_sha": tip_sha,
        "rebased": rebase_info["rebased"],
        "tests": test_result,
        "cleaned_up": cleaned_up,
        "cleanup_note": cleanup_note,
    }


def _is_ancestor(repo_root: Path, ancestor: str, descendant: str) -> bool:
    proc = _probe_git(["merge-base", "--is-ancestor", ancestor, descendant], cwd=repo_root)
    if proc.returncode not in (0, 1):
        raise StateError(f"Failed to find Git ancestry: {proc.stderr.strip()}")
    return proc.returncode == 0


def _clean_merged_worktree(repo_root: Path, branch: str, merged_sha: str) -> None:
    """Clean up only a still-reviewed branch and preserve local changes."""
    latest = _run_git(["show-ref", "--verify", "--hash", f"refs/heads/{branch}"], cwd=repo_root).strip()
    if latest != merged_sha:
        raise StateError(f"Preserved branch '{branch}' because it changed after review.")
    worktrees = _parse_worktree_porcelain(_run_git(["worktree", "list", "--porcelain"], cwd=repo_root))
    for worktree in worktrees:
        if worktree["branch"] != branch:
            continue
        path = Path(worktree["path"])
        if _run_git(["status", "--porcelain", "--untracked-files=all", "--ignored"], cwd=path):
            raise StateError(f"Preserved worktree '{path}' because it has local changes or files.")
        _run_git(["worktree", "remove", str(path)], cwd=repo_root, error_prefix=f"Preserved worktree '{path}'")
    _run_git(["branch", "-d", "--", branch], cwd=repo_root, error_prefix=f"Preserved branch '{branch}'")
