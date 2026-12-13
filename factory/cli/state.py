"""Project state management, atomic JSON persistence, and stage/gate/card transitions."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

from factory.cli.models import (
    ALLOWED_LOOPBACKS,
    AUTONOMY_MODES,
    CARD_TYPES,
    GATE_IDS,
    KANBAN_COLUMN_SET,
    PACKAGE_ROOT,
    STAGE_BY_ID,
    STAGE_IDS,
    STAGE_INDEX,
    STAGES,
    VALID_VENDORS,
    StateError,
    parse_iso_datetime,
    utc_now_iso,
)
from factory.cli.repo_config import load_repo_config, require_human_repo_action


def resolve_projects_dir(projects_dir: Path | str | None = None) -> Path:
    """Resolve base projects directory from argument, env var, or default."""
    if projects_dir is not None:
        return Path(projects_dir)
    env_val = os.environ.get("FACTORY_PROJECTS_DIR")
    if env_val:
        return Path(env_val)
    return load_repo_config().projects_dir


def resolve_project_dir(project: str | Path, projects_dir: Path | str | None = None) -> Path:
    """Resolve project root directory for a project slug or explicit path."""
    proj_path = Path(project)
    binding = os.getenv("FACTORY_PROJECT_DIR")
    if binding:
        bound = Path(binding)
        if not bound.is_absolute():
            raise StateError("FACTORY_PROJECT_DIR must be an absolute project path.")
        if projects_dir is None and proj_path == Path(bound.name):
            return bound.resolve()
    if not binding and projects_dir is None and not os.getenv("FACTORY_PROJECTS_DIR"):
        # A CLI invoked from a product subdirectory should find that product by slug.
        cwd = Path.cwd()
        for root in (cwd, *cwd.parents):
            if (root / ".sdd/state.json").is_file() and proj_path == Path(root.name):
                return root
    if not proj_path.is_absolute() and not (proj_path / ".sdd").is_dir():
        proj_path = resolve_projects_dir(projects_dir) / proj_path
    if binding and proj_path.resolve() != bound.resolve():
        raise StateError(f"Session is bound to '{bound}'. Cannot switch to '{proj_path}'.")
    return proj_path


def validate_project_slug(project: str) -> str:
    """Keep legacy CLI names while requiring a single, portable directory component."""
    slug = project.strip()
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", slug)
        or slug.endswith(".")
        or slug.lower() == "slug"
        or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])", slug.split(".")[0])
    ):
        raise StateError("Choose a concrete project slug, for example 'my-project', without a path.")
    return slug


def project_path(project_dir: Path, relative: str | Path) -> Path:
    """Resolve a product output, including linked parents, within its repository."""
    root = project_dir.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path == root:
        raise StateError(f"Output must be inside the product repository '{root}': {relative}")
    return path


def project_tmp(project_dir: Path) -> Path:
    directory = project_path(project_dir, ".factory/tmp")
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def sdd_dir(project_dir: Path) -> Path:
    """Return the .sdd metadata directory for a project."""
    project_path(project_dir, ".sdd")
    return project_dir / ".sdd"


def state_file_path(project_dir: Path) -> Path:
    """Return path to state.json inside a project's .sdd directory."""
    return sdd_dir(project_dir) / "state.json"


def events_file_path(project_dir: Path) -> Path:
    """Return path to events.jsonl inside a project's .sdd directory."""
    return sdd_dir(project_dir) / "events.jsonl"


def load_pipeline_config(pipeline_path: Path | None = None) -> dict[str, Any]:
    """Load factory/pipeline.yaml if present, else return sensible defaults."""
    target = pipeline_path or (PACKAGE_ROOT / "pipeline.yaml")
    if target.is_file():
        data = yaml.safe_load(target.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {
        "autonomy": "gated",
        "review_policy": {"reviewer_must_differ_by": "vendor"},
    }


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text via a temporary sibling file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_json(path: Path, data: Any) -> None:
    """Atomically serialize data to UTF-8 JSON."""
    serialized = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    atomic_write_text(path, serialized)


def load_state(project_dir: Path) -> dict[str, Any]:
    """Load state.json for a project or raise StateError if missing/corrupt."""
    path = state_file_path(project_dir)
    if not path.is_file():
        raise StateError(
            f"Project state not found: {path}. Ask the user to select a project in the Factory hub."
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise StateError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise StateError(f"Expected JSON object in {path}")
    return data


def save_state(project_dir: Path, state: dict[str, Any]) -> None:
    """Update updated_at timestamp and persist state.json atomically."""
    state["updated_at"] = utc_now_iso()
    atomic_write_json(state_file_path(project_dir), state)


def append_event(
    project_dir: Path,
    action: str,
    message: str,
    *,
    stage: str | None = None,
    card_id: str | None = None,
    role: str | None = None,
    vendor: str | None = None,
    artifact: str | None = None,
) -> dict[str, Any]:
    """Append a structured event record to .sdd/events.jsonl."""
    path = events_file_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    if stage is None:
        st_path = state_file_path(project_dir)
        if st_path.is_file():
            try:
                stage = json.loads(st_path.read_text(encoding="utf-8")).get("current_stage")
            except (json.JSONDecodeError, OSError):
                stage = None

    event: dict[str, Any] = {
        "ts": utc_now_iso(),
        "stage": stage,
        "card_id": card_id,
        "role": role,
        "vendor": vendor,
        "action": action,
        "message": message,
        "artifact": artifact,
    }
    line = json.dumps(event, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()
    return event


def read_events(project_dir: Path) -> list[dict[str, Any]]:
    """Read all valid event JSON lines from .sdd/events.jsonl."""
    path = events_file_path(project_dir)
    if not path.is_file():
        return []
    events: list[dict[str, Any]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events


def _render_brief_template(project: str, title: str) -> str:
    """Load 00-brief.md template if available, else return clean default brief."""
    template_path = PACKAGE_ROOT / "templates" / "00-brief.md"
    if template_path.is_file():
        content = template_path.read_text(encoding="utf-8")
        today = utc_now_iso()[:10]
        replacements = {
            "{{project}}": project,
            "{{title}}": title,
            "{{PROJECT_NAME}}": project,
            "{{PROJECT_TITLE}}": title,
            "{{DATE}}": today,
            "{{PROBLEM_AND_GOAL}}": "<Describe product goal and problem statement>",
            "{{TARGET_USERS}}": "<Describe primary user personas>",
            "{{CORE_SCENARIOS}}": "<List core user journeys>",
            "{{CONSTRAINTS}}": "<Budget, timeline, platform, compliance>",
            "{{PREFERRED_STACK}}": "<Optional preferred stack>",
            "{{OUT_OF_SCOPE}}": "<Explicit non-goals>",
            "{{RAW_CLIENT_BRIEF}}": "<Paste original client brief>",
        }
        for placeholder, value in replacements.items():
            content = content.replace(placeholder, value)
        return content
    return (
        f"# Brief: {title}\n\n"
        f"- **Project slug:** `{project}`\n"
        "- **Goal:** <Describe product goal>\n"
        "- **Target users:** <Describe personas>\n"
        "- **Constraints:** <Budget, timeline, platform>\n"
        "- **Preferred stack:** <Optional>\n"
    )


def _initial_state(project: str, title: str, autonomy: str) -> dict[str, Any]:
    """Create initial state.json payload for a newly initialized project."""
    now = utc_now_iso()
    stages = {
        stage_def.id: {
            "id": stage_def.id,
            "number": stage_def.number,
            "label": stage_def.label,
            "status": "pending",
            "started_at": None,
            "completed_at": None,
            "duration_sec": None,
            "artifact": None,
            "loops": 0,
        }
        for stage_def in STAGES
    }
    gates = {
        "G1": {
            "id": "G1",
            "stage": "grill_me",
            "status": "pending",
            "mode": "human" if autonomy == "gated" else "auto",
            "task_id": None,
            "orca_gate_id": None,
            "note": None,
            "created_at": None,
            "resolved_at": None,
        },
        "G2": {
            "id": "G2",
            "stage": "design_review",
            "status": "pending",
            "mode": "human" if autonomy == "gated" else "auto",
            "task_id": None,
            "orca_gate_id": None,
            "note": None,
            "created_at": None,
            "resolved_at": None,
        },
        "G3": {
            "id": "G3",
            "stage": "report",
            "status": "pending",
            "mode": "human",
            "task_id": None,
            "orca_gate_id": None,
            "note": None,
            "created_at": None,
            "resolved_at": None,
        },
    }
    return {
        "project": project,
        "title": title,
        "autonomy": autonomy,
        "orca_run_id": None,
        "current_stage": "intake",
        "stages": stages,
        "loop_counts": {},
        "gates": gates,
        "cards": {},
        "orca_task_map": {},
        "ui_approval": None,
        "metrics": {
            "estimated_cost_usd": 0.0,
            "workers_started": 0,
        },
        "created_at": now,
        "updated_at": now,
    }


def init_project(
    project: str,
    *,
    projects_dir: Path | str | None = None,
    title: str | None = None,
    autonomy: str | None = None,
    force: bool = False,
    create_remote: bool = True,
    private: bool | None = None,
    from_hub: bool = False,
) -> Path:
    """Initialize a product folder as its own git repo: src/, tests/, .sdd/, optional GitHub remote."""
    clean_slug = validate_project_slug(project)
    if not from_hub or os.getenv("FACTORY_PROJECT_DIR"):
        require_human_repo_action()

    cfg = load_pipeline_config()
    raw_autonomy = cfg.get("autonomy", "gated")
    if isinstance(raw_autonomy, dict):
        raw_autonomy = raw_autonomy.get("default", "gated")
    resolved_autonomy = (autonomy or str(raw_autonomy)).strip().lower()
    if resolved_autonomy not in AUTONOMY_MODES:
        raise StateError(
            f"Invalid autonomy '{resolved_autonomy}'. Expected one of: {sorted(AUTONOMY_MODES)}"
        )

    base = resolve_projects_dir(projects_dir)
    project_dir = base / clean_slug
    if project_dir.resolve() != base.resolve() / clean_slug:
        raise StateError(f"Cannot initialize a project through a linked directory: {project_dir}")
    st_path = state_file_path(project_dir)
    if st_path.is_file() and not force:
        raise StateError(
            f"Project '{clean_slug}' is already initialized at {project_dir}. Use --force to overwrite."
        )

    sdd = sdd_dir(project_dir)
    for sub in ("reviews", "reports", "specs", "messages"):
        project_path(project_dir, f".sdd/{sub}").mkdir(parents=True, exist_ok=True)
    (project_dir / "src").mkdir(parents=True, exist_ok=True)
    (project_dir / "tests").mkdir(parents=True, exist_ok=True)

    resolved_title = title or clean_slug.replace("-", " ").replace("_", " ").title()
    brief_path = sdd / "00-brief.md"
    if not brief_path.is_file() or force:
        atomic_write_text(brief_path, _render_brief_template(clean_slug, resolved_title))

    state = _initial_state(clean_slug, resolved_title, resolved_autonomy)
    atomic_write_json(st_path, state)
    if force and events_file_path(project_dir).is_file():
        events_file_path(project_dir).unlink()
    append_event(
        project_dir,
        action="project_initialized",
        message=f"Initialized SDD project '{clean_slug}' (autonomy={resolved_autonomy})",
        stage="intake",
        role="coordinator",
        artifact="00-brief.md",
    )

    # Lazy import: git_ops depends on state helpers.
    from factory.cli.git_ops import ensure_project_git_repo

    repo_info = ensure_project_git_repo(
        project_dir,
        slug=clean_slug,
        title=resolved_title,
        create_remote=create_remote,
        private=private,
    )
    append_event(
        project_dir,
        action="project_repo_ready",
        message=(
            f"Product git repo ready (created_git={repo_info.get('created_git')}, "
            f"remote={repo_info.get('remote_url') or 'local-only'})"
        ),
        stage="intake",
        role="coordinator",
    )
    return project_dir


def _auto_advance_cards(
    state: dict[str, Any],
    stage_id: str,
    action_kind: str,
    now: str,
) -> list[tuple[str, str, str]]:
    """Automatically progress Kanban card columns at key SDD stage boundaries."""
    cards = state.get("cards") or {}
    if not isinstance(cards, dict):
        return []

    moved: list[tuple[str, str, str]] = []

    def _move(cid: str, card: dict[str, Any], target_col: str) -> None:
        old_col = str(card.get("column") or "backlog")
        if old_col == target_col:
            return
        card["column"] = target_col
        card["updated_at"] = now
        moved.append((cid, old_col, target_col))

    if action_kind == "start":
        if stage_id in {"spec", "grill_me"}:
            for cid, card in cards.items():
                if isinstance(card, dict) and card.get("type") == "epic" and card.get("column") == "backlog":
                    _move(cid, card, "spec")
        elif stage_id == "qa":
            for cid, card in cards.items():
                if not isinstance(card, dict):
                    continue
                col = card.get("column")
                ctype = card.get("type")
                if col == "blocked":
                    continue
                if ctype == "epic" or (ctype == "task" and (col == "done" or card.get("verdict") == "approve")):
                    _move(cid, card, "testing")
        elif stage_id == "sdd_audit":
            for cid, card in cards.items():
                if not isinstance(card, dict):
                    continue
                col = card.get("column")
                ctype = card.get("type")
                if col == "testing" or (ctype == "epic" and col != "blocked"):
                    _move(cid, card, "sdd_check")
        elif stage_id == "report":
            for cid, card in cards.items():
                if not isinstance(card, dict):
                    continue
                col = card.get("column")
                ctype = card.get("type")
                if col == "sdd_check" or (ctype == "epic" and col != "blocked"):
                    _move(cid, card, "done")
    elif action_kind == "done" and stage_id == "sdd_audit":
        for cid, card in cards.items():
            if not isinstance(card, dict):
                continue
            col = card.get("column")
            ctype = card.get("type")
            if col == "sdd_check" or (ctype == "epic" and col != "blocked"):
                _move(cid, card, "done")

    return moved


_STAGE_ARTIFACTS = {
    "intake": "00-brief.md",
    "spec": "01-spec.md",
    "grill_me": "02-questions.md",
    "design": "03-design.md",
    "design_review": "reviews/design-r1.md",
    "decompose": "04-tasks.yaml",
    "qa": "reports/test-report.md",
    "sdd_audit": "reports/sdd-audit.md",
    "report": "reports/final-report.md",
}
_GATE_STAGES = {"G1": "grill_me", "G2": "design_review", "G3": "report"}
_OPEN_BLOCKERS = re.compile(
    r"(?im)^\s*-?\s*\**Open `?blocker`? (?:questions|count):\**\s*`?(\d+)\b"
)
_GRILL_ME_ROUND = re.compile(r"(?im)^#+\s+Grill-me\b")
_ASSUMPTIONS_FROM_BLOCKERS = re.compile(
    r"(?im)^(?:#+\s*Assumptions from unresolved blockers\b|"
    r"\s*-?\s*\**Open blockers converted to assumptions:\**\s*`?\d+)"
)


def _read_stage_file(project_dir: Path, relative: str) -> Path:
    root = sdd_dir(project_dir).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size == 0:
        raise StateError(f"Missing, empty, or invalid stage artifact under .sdd/: {relative}")
    return path


def _stage_artifact(
    project_dir: Path,
    state: dict[str, Any],
    stage_id: str,
    override: str | None = None,
) -> Path | None:
    relative = override or state["stages"][stage_id].get("artifact") or _STAGE_ARTIFACTS.get(stage_id)
    return _read_stage_file(project_dir, relative) if relative else None


def _expect_status(content: str, label: str, expected: str) -> None:
    if not re.search(
        rf"(?im)^\s*-?\s*\**{re.escape(label)}:\**\s*`?{expected}`?\s*$", content
    ):
        raise StateError(f"Stage artifact must record '{label}: {expected}'.")


_QA_FUNCTIONAL_METHODS = frozenset({"manual-ui", "e2e", "feature"})
_QA_PASS_RESULTS = frozenset({"pass", "passed"})
_CHK_AC_ROW = re.compile(r"(?im)^\s*\|\s*`?(CHK-AC-\S+?)`?\s*\|")
_CHK_UX_ROW = re.compile(r"(?i)^\s*\|\s*`?CHK-UX-")
_AC_ID_TOKEN = re.compile(r"\bAC-\d+\.\d+\b", re.IGNORECASE)
_FENCE_LINE = re.compile(r"^\s*```")


def _clean_checklist_cell(cell: str) -> str:
    """Strip markdown noise (backticks, bold) and surrounding whitespace from a cell."""
    text = cell.strip()
    # Strip bold markers before peeling backticks so `` **`e2e`** `` → e2e.
    text = text.replace("**", "").strip()
    while len(text) >= 2 and text.startswith("`") and text.endswith("`"):
        text = text[1:-1].strip()
    return text


def _parse_checklist_cells(line: str) -> list[str] | None:
    """Split a markdown table row into cells; return None for non-rows / separators."""
    stripped = line.strip()
    if not stripped.startswith("|"):
        return None
    # Prefer split-and-trim of leading/trailing empties from `|...|` over strip("|"),
    # which collapses intentional empty edge cells when pipes are doubled.
    parts = stripped.split("|")
    if parts and parts[0].strip() == "":
        parts = parts[1:]
    if parts and parts[-1].strip() == "":
        parts = parts[:-1]
    cells = [_clean_checklist_cell(part) for part in parts]
    if not cells or all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
        return None
    return cells


def _checklist_rows(content: str, pattern: re.Pattern[str]) -> list[tuple[str, list[str]]]:
    """Return matching checklist table rows outside code fences."""
    rows: list[tuple[str, list[str]]] = []
    in_fence = False
    for line in content.splitlines():
        if _FENCE_LINE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not pattern.match(line):
            continue
        cells = _parse_checklist_cells(line)
        if not cells:
            continue
        rows.append((cells[0], cells))
    return rows


def _checklist_row_ac_ids(cells: list[str]) -> set[str]:
    """Collect AC-xxx.y IDs from Check ID / ID columns only (not Evidence/Given text)."""
    found: set[str] = set()
    # Prefer Check ID (col 1), then ID (col 0). Avoid scanning narrative columns
    # so a SHOULD row mentioning AC-001.1 in Evidence does not count as coverage.
    for cell in cells[:2]:
        for match in _AC_ID_TOKEN.finditer(cell):
            found.add(match.group(0).upper())
    return found


def _method_is_concrete_functional(method: str) -> bool:
    """True iff method is exactly one of manual-ui / e2e / feature (no placeholders)."""
    tokens = [tok for tok in re.split(r"[\s/,|]+", method.lower()) if tok]
    return len(tokens) == 1 and tokens[0] in _QA_FUNCTIONAL_METHODS


def _verify_qa_checklist(project_dir: Path) -> str:
    """Require executed qa-checklist.md with functional (non-unit) MUST AC evidence."""
    from factory.cli.linters import parse_spec_file

    checklist_path = _read_stage_file(project_dir, "reports/qa-checklist.md")
    content = checklist_path.read_text(encoding="utf-8")
    _expect_status(content, "Status", "executed")

    ac_rows = _checklist_rows(content, _CHK_AC_ROW)
    if not ac_rows:
        raise StateError(
            "QA checklist must include CHK-AC rows covering MUST acceptance criteria."
        )

    spec = parse_spec_file(_read_stage_file(project_dir, "01-spec.md"))
    must_acs: set[str] = set()
    for req in spec.reqs.values():
        if req.get("priority") == "MUST":
            must_acs.update(ac_id.upper() for ac_id in (req.get("acs") or []))

    covered_acs: set[str] = set()
    for _row_id, cells in ac_rows:
        covered_acs |= _checklist_row_ac_ids(cells)

    missing_acs = sorted(must_acs - covered_acs)
    if missing_acs:
        raise StateError(
            "QA checklist is missing MUST acceptance criteria from 01-spec.md: "
            f"{', '.join(missing_acs)}."
        )

    bad_result_ids: list[str] = []
    bad_method_ids: list[str] = []
    for row_id, cells in ac_rows:
        # Template columns: ID | Check ID | REQ | Priority | G/W/T | Method | Planned | Result | Evidence
        if len(cells) < 8:
            raise StateError(
                f"Malformed QA checklist row {row_id!r}: expected Method and Result columns."
            )
        priority = cells[3]
        method = cells[5].lower()
        result = cells[7].lower()
        row_acs = _checklist_row_ac_ids(cells)
        is_must_row = bool(re.search(r"\bMUST\b", priority, re.IGNORECASE)) or bool(
            row_acs & must_acs
        )
        if not is_must_row:
            continue
        if result not in _QA_PASS_RESULTS:
            bad_result_ids.append(row_id)
        if not _method_is_concrete_functional(method):
            bad_method_ids.append(row_id)

    if bad_result_ids:
        raise StateError(
            "QA checklist MUST AC rows require Result pass/passed "
            f"(rejected fail/blocked/empty/pending/n/a): {', '.join(bad_result_ids)}."
        )
    if bad_method_ids:
        raise StateError(
            "QA checklist MUST AC rows require a single concrete functional method "
            "(manual-ui, e2e, or feature), not unit-only or placeholders "
            f"({', '.join(bad_method_ids)})."
        )
    return content


def _ux_evidence(project_dir: Path, state: dict[str, Any], checklist: str) -> set[Path]:
    """Require browser/device walkthroughs for approved UI groups, including recovery."""
    from factory.cli.ui_approval import approved_ui_refs

    refs = approved_ui_refs(project_dir, state)
    if not refs:
        return set()
    files: set[Path] = set()
    coverage: dict[tuple[str, str], set[int]] = {}
    seen: set[str] = set()
    root = sdd_dir(project_dir).resolve() / "reports" / "ux"
    for row_id, cells in _checklist_rows(checklist, _CHK_UX_ROW):
        if len(cells) != 8 or row_id in seen:
            raise StateError(f"Expected a unique eight-column UX row: {row_id}.")
        seen.add(row_id)
        _, group, scenario, width, method, observation, result, evidence = cells
        if (scenario not in {"primary", "recovery"} or method not in {"manual-ui", "e2e"}
                or not re.fullmatch(r"[1-9]\d{0,4}", width) or not group
                or result.lower() not in _QA_PASS_RESULTS
                or observation.lower() in {"", "-", "n/a", "pass", "pending", "todo"}
                or "{{" in observation):
            raise StateError(f"{row_id}: record a passed UI walkthrough with width and observed behavior.")
        image = _read_stage_file(project_dir, evidence)
        if not image.is_relative_to(root) or image in files:
            raise StateError(f"{row_id}: supply a distinct screenshot under reports/ux/.")
        with image.open("rb") as stream:
            header = stream.read(16)
        if not header.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
            raise StateError(f"{row_id}: expected a PNG or JPEG screenshot.")
        files.add(image)
        coverage.setdefault((group, scenario), set()).add(int(width))

    def read_object(relative: str) -> dict[str, Any]:
        path = _read_stage_file(project_dir, relative)
        files.add(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise StateError(f"Invalid UI JSON: {relative}") from exc
        if not isinstance(data, dict):
            raise StateError(f"Expected a UI JSON object: {relative}")
        return data

    for ref in refs:
        group = ref["group"]
        decision = read_object(ref["decision"])
        if decision.get("group", group) != group:
            raise StateError(f"UI decision does not match group {group}.")
        primary = coverage.get((group, "primary"), set())
        if not primary or not coverage.get((group, "recovery")):
            raise StateError(f"Missing CHK-UX primary or recovery walkthrough for {group}.")
        manifest_path = decision.get("manifest_path")
        if manifest_path:
            if not isinstance(manifest_path, str):
                raise StateError(f"Invalid manifest_path for {group}.")
            widths = read_object(manifest_path).get("breakpoints_px", [])
            if not isinstance(widths, list) or any(type(w) is not int or w <= 0 for w in widths):
                raise StateError(f"Invalid breakpoints_px for {group}.")
            if widths and not {min(widths), max(widths)} <= primary:
                raise StateError(f"Run the primary journey for {group} at {min(widths)} and {max(widths)} px.")
    return files


def _task_cards(project_dir: Path, state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    plan_path = _read_stage_file(project_dir, "04-tasks.yaml")
    try:
        plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
        planned_ids = {task["id"] for epic in plan["epics"] for task in epic["tasks"]}
    except (yaml.YAMLError, KeyError, TypeError) as exc:
        raise StateError("Invalid 04-tasks.yaml. Run factory lint tasks.") from exc
    cards = state.get("cards") or {}
    if not planned_ids or any(task_id not in cards for task_id in planned_ids):
        raise StateError("All planned tasks need cards. Run factory plan-to-orca.")
    return {
        task_id: card
        for task_id, card in cards.items()
        if task_id in planned_ids or card.get("type") in {"bug", "gap"}
    }


def _verify_stage_exit(
    project_dir: Path, state: dict[str, Any], stage_id: str, artifact: str | None = None
) -> Path | None:
    """Check durable stage evidence before marking a transition complete."""
    from factory.cli.linters import lint_spec, lint_tasks, parse_spec_file

    path = _stage_artifact(project_dir, state, stage_id, artifact)
    content = path.read_text(encoding="utf-8") if path else ""
    if stage_id == "intake":
        if not any(card.get("type") == "epic" for card in state["cards"].values()):
            raise StateError("Intake requires an epic card and saved brief.")
    elif stage_id in {"spec", "decompose"}:
        lint = lint_spec(project_dir) if stage_id == "spec" else lint_tasks(project_dir)
        if not lint.ok:
            raise StateError(f"Cannot complete {stage_id}: " + "; ".join(lint.errors))
    elif stage_id == "grill_me":
        # Exit: no_unresolved_blockers_or_round_limit_reached.
        # 02-questions.md can retain earlier rounds for the audit trail.
        latest_round = _GRILL_ME_ROUND.split(content)[-1]
        counts = _OPEN_BLOCKERS.findall(latest_round)
        if not counts:
            raise StateError("The Grill-me artifact must record the current count of open blocker questions.")
        if any(int(count) != 0 for count in counts):
            max_rounds = ALLOWED_LOOPBACKS[("grill_me", "spec")]
            used_loops = int(state.get("loop_counts", {}).get("grill_me->spec", 0))
            artifact_rounds = len(_GRILL_ME_ROUND.findall(content))
            round_limit_reached = used_loops >= max_rounds or artifact_rounds >= max_rounds
            if not round_limit_reached:
                raise StateError("Grill-me still has unresolved blocker questions.")
            if not _ASSUMPTIONS_FROM_BLOCKERS.search(latest_round):
                raise StateError(
                    "Grill-me round limit reached but remaining blockers were not "
                    "recorded as assumptions in 02-questions.md."
                )
    elif stage_id == "design":
        from factory.cli.ui_approval import approved_ui_refs

        spec = parse_spec_file(_read_stage_file(project_dir, "01-spec.md"))
        missing = [
            req_id for req_id, req in spec.reqs.items()
            if req["priority"] == "MUST" and not re.search(rf"\b{re.escape(req_id)}\b", content)
        ]
        if missing or not re.search(r"(?m)^#+\s+ADR-\d+\b", content):
            raise StateError("Design must map all MUST requirements and document ADRs. "
                             f"Missing requirements: {', '.join(missing) or 'none'}.")
        missing_ui = [
            item["group"]
            for item in approved_ui_refs(project_dir, state)
            if item["decision"] not in content.replace("\\", "/")
        ]
        if missing_ui:
            raise StateError("Design must reference the approved UI decisions for: " + ", ".join(missing_ui))
    elif stage_id == "design_review":
        _expect_status(content, "Verdict", "approve")
        vendors = re.search(
            r"(?im)^#+ .*?reviewer:\s*`?(\w+)`?,\s*author:\s*`?(\w+)", content
        )
        if not vendors or any(vendor not in VALID_VENDORS for vendor in vendors.groups()):
            raise StateError(
                "Design review must record an author and reviewer from available vendors."
            )
        if vendors[1] == vendors[2]:
            # Match merge/dispatch waiver: same-vendor OK when live pool is below threshold.
            from factory.cli.specs_and_reviews import get_available_vendors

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
                    "Design review must record an author and reviewer from different vendors."
                )
    elif stage_id in {"implement", "code_review"}:
        for task_id, card in _task_cards(project_dir, state).items():
            if not (card.get("commit_sha") or card.get("merged_commit")):
                raise StateError(f"{task_id} has no implementation commit.")
            if stage_id == "code_review":
                author = card.get("author_vendor")
                reviewer = card.get("reviewer_vendor")
                same_vendor = (
                    isinstance(author, str)
                    and isinstance(reviewer, str)
                    and author == reviewer
                )
                if (
                    card.get("verdict") != "approve"
                    or not card.get("merged_commit")
                    or author not in VALID_VENDORS
                    or reviewer not in VALID_VENDORS
                ):
                    raise StateError(
                        f"{task_id} must have cross-vendor approval and be merged before QA."
                    )
                if same_vendor:
                    # Match merge/dispatch waiver: same-vendor OK when live pool is below threshold.
                    from factory.cli.specs_and_reviews import get_available_vendors

                    cfg = load_pipeline_config()
                    cfg_policy = (
                        cfg.get("review_policy")
                        if isinstance(cfg.get("review_policy"), dict)
                        else {}
                    )
                    pool_lt = cfg_policy.get("allow_same_vendor_when_pool_lt", 2)
                    try:
                        threshold = int(pool_lt) if pool_lt is not None else 2
                    except (TypeError, ValueError):
                        threshold = 2
                    pool = get_available_vendors(
                        probe=False, excluded=state.get("degraded_vendors") or []
                    )
                    if len(pool) >= threshold:
                        raise StateError(
                            f"{task_id} must have cross-vendor approval and be merged before QA."
                        )
    elif stage_id == "qa":
        _expect_status(content, "Overall Status", "pass")
        _ux_evidence(project_dir, state, _verify_qa_checklist(project_dir))
        if not re.search(r"(?i)qa-checklist", content):
            raise StateError("Test report must reference reports/qa-checklist.md.")
    elif stage_id == "sdd_audit":
        _expect_status(content, "Verdict", "compliant")
        from factory.cli.traceability import build_traceability, strict_trace_failures

        matrix = build_traceability(project_dir, strict=True, write_output=False)
        failures = strict_trace_failures(matrix)
        if failures:
            raise StateError("Strict traceability failed: " + "; ".join(failures))
        _ux_evidence(project_dir, state, _verify_qa_checklist(project_dir))
    elif stage_id == "report":
        _read_stage_file(project_dir, "reports/final-report.html")
    return path


def _gate_snapshot(project_dir: Path, state: dict[str, Any], gate_id: str) -> dict[str, Any]:
    stage_ids = {
        "G1": ("spec", "grill_me"),
        "G2": ("design", "design_review"),
        "G3": ("qa", "sdd_audit", "report"),
    }
    paths = [_stage_artifact(project_dir, state, stage_id) for stage_id in stage_ids[gate_id]]
    if gate_id == "G2":
        api = sdd_dir(project_dir) / "openapi.yaml"
        if api.is_file():
            paths.append(_read_stage_file(project_dir, "openapi.yaml"))
    if gate_id == "G3":
        paths.append(_read_stage_file(project_dir, "reports/final-report.html"))
        checklist = sdd_dir(project_dir) / "reports" / "qa-checklist.md"
        checklist_text = ""
        if checklist.is_file() and checklist.stat().st_size > 0:
            checklist = _read_stage_file(project_dir, "reports/qa-checklist.md")
            paths.append(checklist)
            checklist_text = checklist.read_text(encoding="utf-8")
        paths.extend(sorted(_ux_evidence(project_dir, state, checklist_text)))
    root = sdd_dir(project_dir).resolve()
    return {
        "run_id": state.get("orca_run_id"),
        "artifacts": {
            path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths if path
        },
    }


def _snapshots_match(old: dict[str, Any] | None, new: dict[str, Any]) -> bool:
    # A local project can receive its first Orca run ID after spec and design.
    return bool(
        old and old.get("artifacts") == new["artifacts"]
        and (old.get("run_id") is None or old["run_id"] == new["run_id"])
    )


def _require_gate_approved(project_dir: Path, state: dict[str, Any], gate_id: str) -> None:
    gate = state["gates"][gate_id]
    if gate.get("status") != "approved":
        raise StateError(f"Gate {gate_id} must be approved before advancing.")
    if not _snapshots_match(gate.get("snapshot"), _gate_snapshot(project_dir, state, gate_id)):
        raise StateError(f"Gate {gate_id} approval is stale. Review and approve the current artifacts.")


def _require_prior_gates(project_dir: Path, state: dict[str, Any], stage_id: str) -> None:
    for gate_id, gate_stage in _GATE_STAGES.items():
        if STAGE_INDEX[gate_stage] < STAGE_INDEX[stage_id]:
            _require_gate_approved(project_dir, state, gate_id)
    if STAGE_INDEX[stage_id] >= STAGE_INDEX["design"]:
        from factory.cli.ui_approval import require_ui_approval

        require_ui_approval(project_dir, state)


def transition_stage(
    project_dir: Path,
    stage_id: str,
    *,
    start: bool = False,
    done: bool = False,
    loop_to: str | None = None,
    artifact: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Validate and execute a stage start, completion, or allowed loopback."""
    actions_selected = int(start) + int(done) + int(loop_to is not None)
    if actions_selected != 1:
        raise StateError(
            "Specify exactly one of --start, --done, or --loop-to <target>."
        )

    if stage_id not in STAGE_BY_ID:
        raise StateError(
            f"Unknown stage '{stage_id}'. Valid stages: {', '.join(STAGE_IDS)}"
        )

    state = load_state(project_dir)
    stages = state["stages"]
    current_stage = state["current_stage"]
    target_rec = stages[stage_id]
    now = utc_now_iso()

    if start:
        idx = STAGE_INDEX[stage_id]
        if idx == 0:
            if target_rec["status"] == "done":
                raise StateError("Stage 'intake' is already done.")
            if current_stage != "intake":
                raise StateError(
                    f"Cannot start 'intake' while current_stage is '{current_stage}'."
                )
        else:
            prev_id = STAGE_IDS[idx - 1]
            # Allow re-entering current_stage cleanly if a loopback already positioned it as in_progress.
            if stage_id == current_stage and target_rec["status"] == "in_progress":
                _require_prior_gates(project_dir, state, stage_id)
                if artifact:
                    target_rec["artifact"] = artifact
                moved_cards = _auto_advance_cards(state, stage_id, "start", now)
                save_state(project_dir, state)
                for cid, old_col, new_col in moved_cards:
                    append_event(
                        project_dir,
                        action="card_moved",
                        message=f"Auto-moved {cid} ({old_col} -> {new_col}) on stage {stage_id}",
                        stage=stage_id,
                        card_id=cid,
                        role="coordinator",
                    )
                return state
            if current_stage != prev_id or stages[prev_id]["status"] != "done":
                raise StateError(
                    f"Illegal stage transition: cannot start '{stage_id}' from "
                    f"current_stage='{current_stage}' (status='{stages[current_stage]['status']}'). "
                    f"Previous stage '{prev_id}' must be 'done'."
                )
            if target_rec["status"] == "done":
                raise StateError(
                    f"Stage '{stage_id}' is already done; use an allowed loopback instead."
                )
            _require_prior_gates(project_dir, state, stage_id)

        state["current_stage"] = stage_id
        target_rec["status"] = "in_progress"
        target_rec["started_at"] = now
        target_rec["completed_at"] = None
        target_rec["duration_sec"] = None
        if artifact:
            target_rec["artifact"] = artifact
        moved_cards = _auto_advance_cards(state, stage_id, "start", now)
        save_state(project_dir, state)
        append_event(
            project_dir,
            action="stage_started",
            message=note or f"Started stage {STAGE_BY_ID[stage_id].number}. {stage_id}",
            stage=stage_id,
            role="coordinator",
            artifact=artifact,
        )
        for cid, old_col, new_col in moved_cards:
            append_event(
                project_dir,
                action="card_moved",
                message=f"Auto-moved {cid} ({old_col} -> {new_col}) on stage {stage_id}",
                stage=stage_id,
                card_id=cid,
                role="coordinator",
            )
        return state

    if done:
        if current_stage != stage_id or target_rec["status"] != "in_progress":
            raise StateError(
                f"Cannot complete stage '{stage_id}': current_stage='{current_stage}', "
                f"status='{target_rec['status']}' (expected 'in_progress')."
            )
        _require_prior_gates(project_dir, state, stage_id)
        checked_artifact = _verify_stage_exit(project_dir, state, stage_id, artifact)
        target_rec["status"] = "done"
        target_rec["completed_at"] = now
        started_dt = parse_iso_datetime(target_rec.get("started_at"))
        completed_dt = parse_iso_datetime(now)
        if started_dt and completed_dt:
            target_rec["duration_sec"] = round(
                max(0.0, (completed_dt - started_dt).total_seconds()), 3
            )
        if checked_artifact:
            target_rec["artifact"] = checked_artifact.relative_to(sdd_dir(project_dir).resolve()).as_posix()
        completed_gate = next((gid for gid, stage in _GATE_STAGES.items() if stage == stage_id), None)
        if completed_gate:
            target_rec["completion_snapshot"] = _gate_snapshot(project_dir, state, completed_gate)
        moved_cards = _auto_advance_cards(state, stage_id, "done", now)
        save_state(project_dir, state)
        append_event(
            project_dir,
            action="stage_completed",
            message=note or f"Completed stage {STAGE_BY_ID[stage_id].number}. {stage_id}",
            stage=stage_id,
            role="coordinator",
            artifact=artifact or target_rec.get("artifact"),
        )
        for cid, old_col, new_col in moved_cards:
            append_event(
                project_dir,
                action="card_moved",
                message=f"Auto-moved {cid} ({old_col} -> {new_col}) on stage {stage_id}",
                stage=stage_id,
                card_id=cid,
                role="coordinator",
            )
        return state

    assert loop_to is not None
    if loop_to not in STAGE_BY_ID:
        raise StateError(
            f"Unknown loopback target '{loop_to}'. Valid stages: {', '.join(STAGE_IDS)}"
        )
    if current_stage != stage_id:
        raise StateError(
            f"Cannot loopback from '{stage_id}' while current_stage is '{current_stage}'."
        )
    if target_rec["status"] == "pending":
        raise StateError(
            f"Cannot loopback from '{stage_id}' before it has been started."
        )

    edge = (stage_id, loop_to)
    if edge not in ALLOWED_LOOPBACKS:
        allowed_desc = ", ".join(f"{a}->{b} (max {m})" for (a, b), m in ALLOWED_LOOPBACKS.items())
        raise StateError(
            f"Illegal loopback '{stage_id}->{loop_to}'. Allowed loopbacks: {allowed_desc}"
        )

    max_loops = ALLOWED_LOOPBACKS[edge]
    loop_counts = state.setdefault("loop_counts", {})
    edge_key = f"{stage_id}->{loop_to}"
    used_loops = int(loop_counts.get(edge_key, 0))
    if stage_id == "code_review":
        _count_review_returns(project_dir, state, max_loops, now)
    elif used_loops >= max_loops:
        raise StateError(
            f"Loopback limit exceeded for '{edge_key}': {used_loops}/{max_loops} already used. "
            "Escalate to human intervention."
        )

    loop_counts[edge_key] = used_loops + 1
    target_rec["loops"] = int(target_rec.get("loops", 0)) + 1

    target_idx = STAGE_INDEX[loop_to]
    for reset_idx in range(target_idx + 1, len(STAGE_IDS)):
        reset_id = STAGE_IDS[reset_idx]
        stages[reset_id]["status"] = "pending"
        stages[reset_id]["completed_at"] = None
        stages[reset_id]["started_at"] = None
        stages[reset_id]["duration_sec"] = None
        stages[reset_id]["artifact"] = None
        stages[reset_id].pop("completion_snapshot", None)

    invalidated = []
    for gate_id, gate in state["gates"].items():
        if STAGE_INDEX[gate["stage"]] >= target_idx and (gate.get("snapshot") or gate.get("resolved_at")):
            invalidated.append(gate_id)
            _reset_gate(gate)

    # Loopback into intake/spec/grill_me invalidates prior G-UI disposition
    # (sdd_audit->spec, grill_me->spec). Design must re-run skip/require.
    ui_invalidated = False
    if target_idx <= STAGE_INDEX["grill_me"] and state.get("ui_approval") is not None:
        state["ui_approval"] = None
        ui_invalidated = True

    dest_rec = stages[loop_to]
    dest_rec["status"] = "in_progress"
    dest_rec["started_at"] = now
    dest_rec["completed_at"] = None
    dest_rec["duration_sec"] = None
    dest_rec.pop("completion_snapshot", None)
    if artifact:
        target_rec["artifact"] = artifact
    state["current_stage"] = loop_to

    save_state(project_dir, state)
    append_event(
        project_dir,
        action="stage_loopback",
        message=note or (
            f"Loopback {edge_key} ({used_loops + 1} overall, cap {max_loops} per task)"
            if stage_id == "code_review" else f"Loopback {edge_key} ({used_loops + 1}/{max_loops})"
        ),
        stage=loop_to,
        role="coordinator",
        artifact=artifact,
    )
    for gate_id in invalidated:
        append_event(project_dir, "gate_invalidated", f"{gate_id} invalidated by {edge_key}",
                     stage=loop_to, role="coordinator")
    if ui_invalidated:
        append_event(
            project_dir,
            "gate_invalidated",
            f"G-UI invalidated by {edge_key} (ui_approval reset)",
            stage=loop_to,
            role="coordinator",
        )
    return state


def _count_review_returns(project_dir: Path, state: dict[str, Any], limit: int, now: str) -> None:
    requested = {
        task_id: card for task_id, card in state["cards"].items()
        if card.get("verdict") == "changes_requested" and card.get("column") != "blocked"
        and card.get("last_returned_review_round") != (card.get("review_round") or 0)
    }
    if not requested:
        raise StateError("Code review loopback requires a task with a new changes_requested verdict.")
    eligible = 0
    for task_id, card in requested.items():
        used = int(card.get("review_returns") or 0)
        if used >= limit:
            card["column"] = "blocked"
            card["updated_at"] = now
            append_event(project_dir, "review_limit_exceeded",
                         f"{task_id} reached {limit} review returns. Escalate to human intervention.",
                         card_id=task_id, role="coordinator")
        else:
            card["review_returns"] = used + 1
            card["last_returned_review_round"] = card.get("review_round") or 0
            eligible += 1
    if not eligible:
        save_state(project_dir, state)
        raise StateError(f"Code review loopback limit exceeded for affected tasks ({limit} each).")


def _reset_gate(gate: dict[str, Any]) -> None:
    for key in ("task_id", "orca_gate_id", "note", "created_at", "resolved_at",
                "snapshot", "decision_source", "orca_receipt", "orca_mode", "release_tag"):
        gate.pop(key, None)
    gate["status"] = "pending"


def update_gate(
    project_dir: Path,
    gate_id: str,
    *,
    approve: bool = False,
    reject: bool = False,
    create: bool = False,
    task_id: str | None = None,
    note: str | None = None,
    tag: str | None = None,
    force_tag: bool = False,
    live: bool = False,
    local: bool = False,
    orca_client: Any | None = None,
) -> dict[str, Any]:
    """Create, approve, or reject a human decision gate (G1, G2, G3)."""
    norm_gate = gate_id.strip().upper()
    if norm_gate not in GATE_IDS:
        raise StateError(f"Unknown gate '{gate_id}'. Valid gates: {', '.join(GATE_IDS)}")

    actions_selected = int(approve) + int(reject) + int(create)
    if actions_selected != 1:
        raise StateError("Specify exactly one of --create, --approve, or --reject.")
    if live and local:
        raise StateError("Specify at most one of --live or --local.")

    state = load_state(project_dir)
    # Fail-closed: a real Orca run implies live gate ops unless --local escape hatch.
    run_id = state.get("orca_run_id")
    has_live_run = bool(run_id) and not str(run_id).startswith("run_dry_")
    if has_live_run and not local:
        live = True

    gate = state["gates"][norm_gate]
    stage_id = _GATE_STAGES[norm_gate]
    stage = state["stages"][stage_id]
    if state["current_stage"] != stage_id or stage["status"] not in {"in_progress", "done"}:
        raise StateError(f"Gate {norm_gate} is only active during {stage_id}.")
    if norm_gate == "G3" and stage["status"] != "done":
        raise StateError("Gate G3 requires a completed report before release acceptance.")
    if tag is not None and (not approve or norm_gate != "G3" or not tag.strip()):
        raise StateError("A nonempty release tag requires Gate G3 approval.")
    if live and create and not task_id:
        raise StateError("Live gate creation requires an Orca task ID.")
    if live and task_id and (task_id.startswith("orca_t_") or task_id.startswith("run_dry_")):
        raise StateError("A dry-run identifier cannot be used to open a live gate.")
    remote_mode = "live" if live else "dry-run"
    if gate.get("orca_gate_id") and (
        gate.get("orca_mode", "dry-run" if gate["orca_gate_id"].startswith("gate_dry_") else "live")
        != remote_mode
    ):
        raise StateError(f"Gate {norm_gate} belongs to a different Orca execution mode.")

    snapshot = _gate_snapshot(project_dir, state, norm_gate)
    if stage["status"] == "done" and not _snapshots_match(stage.get("completion_snapshot"), snapshot):
        raise StateError(f"Gate {norm_gate} does not match the artifacts at {stage_id} completion.")
    if approve:
        _verify_stage_exit(project_dir, state, stage_id)
        _require_prior_gates(project_dir, state, stage_id)
        if gate.get("created_at") and not _snapshots_match(gate.get("snapshot"), snapshot):
            raise StateError(f"Gate {norm_gate} was opened for older artifacts. Open a new decision.")
    if live and not create and not gate.get("orca_gate_id"):
        raise StateError(
            f"Open Gate {norm_gate} in live Orca before resolving it "
            f"(missing orca_gate_id while orca_run_id={run_id!r}). "
            "Use --create --live first, or pass --local to approve without an Orca receipt."
        )
    now = utc_now_iso()

    client = orca_client
    if client is None and (live or gate.get("orca_gate_id") or create):
        from factory.cli.orca_client import DryRunOrcaClient, OrcaClient

        client = OrcaClient(project_dir=project_dir) if live else DryRunOrcaClient(project_dir)

    if live:
        from factory.cli.orca_client import require_live_run

        require_live_run(project_dir, client)

    if create:
        if (
            gate.get("status") == "pending" and gate.get("created_at")
            and _snapshots_match(gate.get("snapshot"), snapshot)
            and gate.get("task_id") == task_id
            and (not live or gate.get("orca_gate_id"))
        ):
            return state
        resolved_orca_task = task_id
        if resolved_orca_task and resolved_orca_task in state.get("orca_task_map", {}):
            resolved_orca_task = state["orca_task_map"][resolved_orca_task]
        if live and resolved_orca_task and resolved_orca_task.startswith("orca_t_"):
            raise StateError("A dry-run task mapping cannot be used to open a live gate.")

        _reset_gate(gate)
        gate["task_id"] = task_id
        gate["note"] = note
        gate["created_at"] = now
        gate["resolved_at"] = None
        gate["snapshot"] = snapshot

        if live:
            if client is None or not resolved_orca_task:
                raise StateError("Live gate creation requires an Orca task ID and client.")
            question = note or f"Decision gate {norm_gate} at stage {gate['stage']}"
            options = load_pipeline_config().get("gates", {}).get(norm_gate, {}).get("options")
            receipt = client.gate_create(
                task_id=resolved_orca_task,
                question=question,
                options=options or ["approve", "reject"],
            )
            orca_id = receipt.get("id") or receipt.get("gateId")
            if not orca_id:
                raise StateError(f"Orca did not return an ID for {norm_gate}.")
            gate["orca_gate_id"] = orca_id
            gate["orca_mode"] = remote_mode
        elif client is not None and resolved_orca_task:
            question = note or f"Decision gate {norm_gate} at stage {gate['stage']}"
            options = load_pipeline_config().get("gates", {}).get(norm_gate, {}).get("options")
            receipt = client.gate_create(
                task_id=resolved_orca_task,
                question=question,
                options=options or ["approve", "reject"],
            )
            if not (receipt.get("id") or receipt.get("gateId")):
                raise StateError(f"Orca did not return an ID for {norm_gate}.")
            gate["orca_gate_id"] = receipt.get("id") or receipt["gateId"]
            gate["orca_mode"] = remote_mode

        save_state(project_dir, state)
        append_event(
            project_dir,
            action="gate_created",
            message=note or f"Gate {norm_gate} created",
            stage=gate["stage"],
            card_id=task_id,
            role="coordinator",
        )
        return state

    resolution = ("accept" if norm_gate == "G3" else "approve") if approve else "reject"
    if live:
        orca_task = gate.get("task_id")
        mapped_task = (state.get("orca_task_map") or {}).get(orca_task, orca_task)
        records = client.gate_list(task_id=mapped_task, run_id=state.get("orca_run_id"))
        receipt = next(
            (record for record in records if (record.get("id") or record.get("gateId")) == gate["orca_gate_id"]),
            None,
        )
        if not receipt or receipt.get("status") != "resolved":
            raise StateError(f"Gate {norm_gate} is awaiting resolution in Orca.")
        actual = receipt.get("resolution")
        non_approving_options = {
            "G1": {"answers-provided", "reject"},
            "G2": {"changes-requested", "reject"},
            "G3": {"request-fixes", "reject"},
        }
        accepted = {resolution} if approve else non_approving_options[norm_gate]
        if actual not in accepted:
            raise StateError(
                f"Gate {norm_gate} resolved as {actual!r} in Orca, expected one of {sorted(accepted)}."
            )
        gate["orca_receipt"] = receipt
    gate["status"] = "approved" if approve else "rejected"
    gate["resolved_at"] = now
    gate["snapshot"] = snapshot
    gate["decision_source"] = (
        "orca" if live else "automatic" if approve and gate.get("mode") == "auto" else "local"
    )
    if note is not None:
        gate["note"] = note
    if task_id is not None:
        gate["task_id"] = task_id

    if not live and client is not None and gate.get("orca_gate_id"):
        gate["orca_receipt"] = client.gate_resolve(gate_id=gate["orca_gate_id"], resolution=resolution)

    tagged_name: str | None = None
    if norm_gate == "G3" and approve and tag is not None:
        clean_tag = tag.strip()
        if not clean_tag:
            raise StateError("Release tag cannot be empty.")
        project_slug = state.get("project") or project_dir.name
        tag_msg = f"Release {project_slug} {clean_tag} (Gate G3 approved)"
        cmd = ["git", "tag"]
        if force_tag:
            cmd.append("-f")
        cmd.extend(["-a", clean_tag, "-m", tag_msg])
        env = os.environ.copy()
        cfg_proc = subprocess.run(
            ["git", "config", "--get", "user.name"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if not (cfg_proc.returncode == 0 and cfg_proc.stdout.strip()):
            env.setdefault("GIT_COMMITTER_NAME", "Factory Integrator (coordinator)")
            env.setdefault("GIT_COMMITTER_EMAIL", "coordinator@factory-farm.ai")
            env.setdefault("GIT_AUTHOR_NAME", "Factory Integrator (coordinator)")
            env.setdefault("GIT_AUTHOR_EMAIL", "coordinator@factory-farm.ai")
        try:
            tag_proc = subprocess.run(
                cmd,
                cwd=str(project_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                check=False,
            )
        except OSError as exc:
            raise StateError(f"Failed to execute git tag '{clean_tag}': {exc}") from exc
        if tag_proc.returncode != 0:
            detail = (tag_proc.stderr or tag_proc.stdout or f"exit code {tag_proc.returncode}").strip()
            raise StateError(f"Failed to create git release tag '{clean_tag}': {detail}")
        gate["release_tag"] = clean_tag
        state["release_tag"] = clean_tag
        tagged_name = clean_tag

    save_state(project_dir, state)
    append_event(
        project_dir,
        action=f"gate_{gate['status']}",
        message=note or f"Gate {norm_gate} {gate['status']}",
        stage=gate["stage"],
        card_id=gate.get("task_id"),
        role={"orca": "orca", "automatic": "coordinator", "local": "human"}[gate["decision_source"]],
    )
    if tagged_name is not None:
        append_event(
            project_dir,
            action="release_tagged",
            message=f"Created release git tag '{tagged_name}' on Gate G3 approval",
            stage=gate["stage"],
            card_id=gate.get("task_id"),
            role="coordinator",
        )
    return state


def _default_card(card_id: str, card_type: str = "task", title: str | None = None) -> dict[str, Any]:
    """Construct a canonical card record with all expected Kanban fields."""
    now = utc_now_iso()
    return {
        "id": card_id,
        "type": card_type,
        "title": title or card_id,
        "parent": None,
        "children": [],
        "column": "backlog",
        "author_vendor": None,
        "reviewer_vendor": None,
        "review_round": 0,
        "subtasks": {},
        "artifacts": [],
        "agent": None,
        "started_at": None,
        "updated_at": now,
        "reqs": [],
        "acs": [],
        "size": None,
        "deps": [],
        "owns": [],
        "dod": [],
        "orca_task_id": None,
        "orca_status": None,
        "verdict": None,
        "retry_count": 0,
        "worktree_path": None,
        "branch": None,
        "commit_sha": None,
        "merged_commit": None,
    }


def upsert_card(
    project_dir: Path,
    card_id: str,
    *,
    create_only: bool = False,
    update_only: bool = False,
    column: str | None = None,
    card_type: str | None = None,
    title: str | None = None,
    parent: str | None = None,
    author_vendor: str | None = None,
    reviewer_vendor: str | None = None,
    review_round: int | None = None,
    verdict: str | None = None,
    subtasks: list[str] | None = None,
    artifacts: list[str] | None = None,
    agent_role: str | None = None,
    agent_vendor: str | None = None,
    reqs: list[str] | None = None,
    acs: list[str] | None = None,
) -> dict[str, Any]:
    """Add or update a Kanban card in state.json and log a corresponding event."""
    state = load_state(project_dir)
    cards = state.setdefault("cards", {})
    exists = card_id in cards

    if create_only and exists:
        raise StateError(f"Card '{card_id}' already exists.")
    if update_only and not exists:
        raise StateError(f"Card '{card_id}' does not exist.")

    if column is not None and column not in KANBAN_COLUMN_SET:
        raise StateError(
            f"Invalid column '{column}'. Valid columns: {', '.join(sorted(KANBAN_COLUMN_SET))}"
        )
    if card_type is not None and card_type not in CARD_TYPES:
        raise StateError(
            f"Invalid card type '{card_type}'. Valid types: {', '.join(sorted(CARD_TYPES))}"
        )
    if author_vendor is not None and author_vendor not in VALID_VENDORS:
        raise StateError(
            f"Invalid author_vendor '{author_vendor}'. Valid vendors: {', '.join(VALID_VENDORS)}"
        )
    if reviewer_vendor is not None and reviewer_vendor not in VALID_VENDORS:
        raise StateError(
            f"Invalid reviewer_vendor '{reviewer_vendor}'. Valid vendors: {', '.join(VALID_VENDORS)}"
        )

    now = utc_now_iso()
    card = cards.get(card_id)
    if card is None:
        card = _default_card(card_id, card_type=card_type or "task", title=title)
        cards[card_id] = card

    if card_type is not None:
        card["type"] = card_type
    if title is not None:
        card["title"] = title
    if parent is not None:
        card["parent"] = parent
    if column is not None:
        card["column"] = column
        if column == "in_progress" and not card.get("started_at"):
            card["started_at"] = now
    if author_vendor is not None:
        card["author_vendor"] = author_vendor
    if reviewer_vendor is not None:
        card["reviewer_vendor"] = reviewer_vendor
    if review_round is not None:
        card["review_round"] = review_round
    if verdict is not None:
        card["verdict"] = verdict
    if reqs is not None:
        card["reqs"] = reqs
    if acs is not None:
        card["acs"] = acs

    if agent_role is not None or agent_vendor is not None:
        agent_meta = dict(card.get("agent") or {})
        if agent_role is not None:
            agent_meta["role"] = agent_role
        if agent_vendor is not None:
            agent_meta["vendor"] = agent_vendor
        card["agent"] = agent_meta

    if artifacts:
        existing_artifacts = list(card.get("artifacts") or [])
        for art in artifacts:
            if art not in existing_artifacts:
                existing_artifacts.append(art)
        card["artifacts"] = existing_artifacts

    if subtasks:
        sub_map = dict(card.get("subtasks") or {})
        children = list(card.get("children") or [])
        for entry in subtasks:
            if "=" not in entry:
                raise StateError(
                    f"Invalid subtask assignment '{entry}'. Expected format '<subtask_id>=<status>'."
                )
            sub_id, sub_status = (part.strip() for part in entry.split("=", 1))
            sub_rec = dict(sub_map.get(sub_id) or {"id": sub_id, "title": sub_id})
            sub_rec["status"] = sub_status
            sub_map[sub_id] = sub_rec
            if sub_id not in children:
                children.append(sub_id)
        card["subtasks"] = sub_map
        card["children"] = children

    card["updated_at"] = now
    save_state(project_dir, state)

    action = "card_created" if not exists else "card_updated"
    if verdict == "changes_requested":
        action = "changes_requested"
    append_event(
        project_dir,
        action=action,
        message=f"Card {card_id} -> column={card['column']}"
        + (f", verdict={verdict}" if verdict else ""),
        stage=state.get("current_stage"),
        card_id=card_id,
        role=(card.get("agent") or {}).get("role"),
        vendor=(card.get("agent") or {}).get("vendor") or card.get("author_vendor"),
        artifact=artifacts[-1] if artifacts else None,
    )
    return card
