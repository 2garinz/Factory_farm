"""Cross-vendor reviewer selection and self-contained worker spec rendering."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from factory.cli.models import (
    CIRCULAR_REVIEW_MAP,
    PACKAGE_ROOT,
    VALID_VENDORS,
    StateError,
    ValidationError,
    utc_now_iso,
)
from factory.cli.state import (
    append_event,
    atomic_write_text,
    load_pipeline_config,
    load_state,
    save_state,
    state_file_path,
)


DEFAULT_ROLE_HINTS: dict[str, str] = {
    "coordinator": "Manage SDD stage progression, Orca DAG orchestration, gates, and state.json sync.",
    "analyst": "Author and refine .sdd/01-spec.md with REQ-xxx [MUST|SHOULD|COULD|WONT] and Given/When/Then ACs.",
    "interrogator": "Challenge .sdd/01-spec.md for ambiguities, edge cases, and missing constraints; write .sdd/02-questions.md.",
    "architect": "Produce .sdd/03-design.md mapping components, contracts, ADRs, and test strategy to REQs.",
    "design_reviewer": "Verify every MUST REQ is covered in .sdd/03-design.md without overengineering.",
    "planner": "Decompose design into .sdd/04-tasks.yaml (Epics -> Tasks -> Subtasks) with disjoint parallel file ownership.",
    "developer": "Follow TDD: write tests referencing REQ/AC IDs first, then implement within owned files.",
    "reviewer": "Perform cross-vendor code review against ACs, design, tests, and security; write .sdd/reviews/<task>-r<N>.md.",
    "qa": "Execute integration and e2e tests covering ACs; log bugs and write .sdd/reports/test-report.md.",
    "auditor": "Verify traceability REQ->AC->Tasks->Tests, detect drift or scope creep; write .sdd/reports/sdd-audit.md.",
    "reporter": "Compile final delivery summary and metrics in .sdd/reports/final-report.md.",
}


def verify_review_approval(
    project_dir: Path,
    task_id: str,
    card: dict[str, Any],
    *,
    branch: str,
    commit_sha: str,
) -> Path:
    """Require the latest review artifact to approve the exact task branch tip."""
    directory = project_dir / ".sdd" / "reviews"
    pattern = re.compile(rf"{re.escape(task_id)}-r([1-9]\d*)\.md")
    reviews: dict[int, Path] = {}
    if directory.is_dir():
        for path in directory.iterdir():
            match = pattern.fullmatch(path.name)
            if match and path.is_file():
                reviews[int(match[1])] = path
    if not reviews:
        raise StateError(f"Cannot merge '{task_id}': missing a code review report in {directory}.")
    round_no = max(reviews)
    report = reviews[round_no]
    author = card.get("author_vendor")
    reviewer = card.get("reviewer_vendor")
    if card.get("review_round") not in (None, 0, round_no):
        raise StateError(f"Cannot merge '{task_id}': missing a report for the current review round.")

    text = report.read_text(encoding="utf-8-sig")
    current_header = f"# Review {task_id} round {round_no} - reviewer: {reviewer}, author: {author}"
    pilot_header = rf"# Code Review {re.escape(task_id)}\s*[—-]\s*round {round_no} \(reviewer: {re.escape(str(reviewer))}, author: {re.escape(str(author))}\)"
    first_line = text.strip().split("\n", 1)[0].strip()
    if first_line != current_header and not re.fullmatch(pilot_header, first_line):
        raise StateError(f"Cannot merge '{task_id}': task, round, or vendors do not match {report.name}.")

    verdicts = re.findall(r"^Verdict:\s*([^\r\n]+)$", text, re.MULTILINE)
    branches = re.findall(r"^- \*\*Branch:\*\*\s*([^\r\n]+)$", text, re.MULTILINE)
    commits = re.findall(r"^- \*\*Commit:\*\*\s*([^\r\n]+)$", text, re.MULTILINE)
    expected_commit = rf"`?{commit_sha}`?(?:\s+\(`?{commit_sha[:7]}`?\))?"
    if len(verdicts) != 1 or verdicts[0].strip() != "approve":
        raise StateError(f"Cannot merge '{task_id}': latest report {report.name} does not approve.")
    if len(branches) != 1 or branches[0].strip().strip('`') != branch:
        raise StateError(f"Cannot merge '{task_id}': review in {report.name} is for another branch.")
    if len(commits) != 1 or not re.fullmatch(expected_commit, commits[0].strip()):
        raise StateError(f"Cannot merge '{task_id}': review in {report.name} is for another commit SHA.")

    dispatch = card.get("review_dispatch")
    if dispatch is not None and (
        not isinstance(dispatch, dict)
        or dispatch.get("round") != round_no
        or dispatch.get("sha") != commit_sha
        or dispatch.get("author_vendor") != author
        or dispatch.get("reviewer_vendor") != reviewer
        or not dispatch.get("task_id")
        or not dispatch.get("dispatch_id")
    ):
        raise StateError(f"Cannot merge '{task_id}': report does not match the recorded review dispatch.")
    return report


def get_cross_review_map() -> dict[str, str]:
    """Load cross_review_map from pipeline.yaml (SSOT), else CIRCULAR_REVIEW_MAP."""
    cfg = load_pipeline_config()
    raw = cfg.get("cross_review_map")
    if not isinstance(raw, dict):
        policy = cfg.get("review_policy")
        raw = policy.get("cross_review_map") if isinstance(policy, dict) else None
    if not isinstance(raw, dict) or not raw:
        return dict(CIRCULAR_REVIEW_MAP)

    normalized: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            return dict(CIRCULAR_REVIEW_MAP)
        author = key.strip().lower()
        reviewer = value.strip().lower()
        if author not in VALID_VENDORS or reviewer not in VALID_VENDORS or author == reviewer:
            return dict(CIRCULAR_REVIEW_MAP)
        normalized[author] = reviewer
    return normalized if normalized else dict(CIRCULAR_REVIEW_MAP)


def pick_reviewer(author_vendor: str) -> str:
    """Return a distinct reviewer vendor for a given author via cross_review_map."""
    normalized = author_vendor.strip().lower()
    review_map = get_cross_review_map()
    if normalized not in review_map:
        raise ValidationError(
            f"Unknown vendor '{author_vendor}'. Expected one of: {', '.join(VALID_VENDORS)}"
        )
    reviewer = review_map[normalized]
    assert reviewer != normalized
    return reviewer


def _find_task_in_yaml(project_dir: Path, task_id: str) -> dict[str, Any] | None:
    """Locate an epic, task, or subtask entry in .sdd/04-tasks.yaml by ID."""
    tasks_path = project_dir / ".sdd" / "04-tasks.yaml"
    if not tasks_path.is_file():
        return None
    data = yaml.safe_load(tasks_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return None
    for epic in data.get("epics") or []:
        if not isinstance(epic, dict):
            continue
        if epic.get("id") == task_id:
            return {"_type": "epic", **epic}
        for task in epic.get("tasks") or []:
            if not isinstance(task, dict):
                continue
            if task.get("id") == task_id:
                return {"_type": "task", "parent": epic.get("id"), **task}
            for sub in task.get("subtasks") or []:
                if isinstance(sub, dict) and sub.get("id") == task_id:
                    return {
                        "_type": "subtask",
                        "parent": task.get("id"),
                        "reqs": task.get("reqs", []),
                        "acs": task.get("acs", []),
                        "owns": task.get("owns", []),
                        "dod": task.get("dod", []),
                        **sub,
                    }
    return None


def pick_reviewer_for_task(
    project_dir: Path,
    task_id: str | None = None,
    author_vendor: str | None = None,
) -> str:
    """Pick and persist a cross-vendor reviewer for a task card in state.json."""
    if task_id is None:
        if not author_vendor:
            raise ValidationError("Provide either --author <vendor> or --task <task_id>.")
        return pick_reviewer(author_vendor)

    state = load_state(project_dir)
    cards = state.setdefault("cards", {})
    card = cards.get(task_id)

    if (
        author_vendor
        and isinstance(card, dict)
        and card.get("commit_sha")
        and author_vendor.strip().lower() != card.get("author_vendor")
    ):
        raise StateError(f"Author vendor cannot change after task '{task_id}' has a recorded commit.")

    resolved_author = author_vendor
    if not resolved_author and isinstance(card, dict):
        resolved_author = card.get("author_vendor")
    if not resolved_author:
        yaml_item = _find_task_in_yaml(project_dir, task_id)
        if yaml_item:
            resolved_author = yaml_item.get("author_vendor")

    if not resolved_author:
        raise StateError(
            f"Cannot determine author_vendor for task '{task_id}'. "
            "Pass --author <vendor> or run `plan-to-orca` first."
        )

    review_dispatch = card.get("review_dispatch") if isinstance(card, dict) else None
    reviewer = pick_reviewer(resolved_author)
    if (
        isinstance(review_dispatch, dict)
        and review_dispatch.get("author_vendor") == resolved_author
        and review_dispatch.get("reviewer_vendor") in VALID_VENDORS
        and review_dispatch["reviewer_vendor"] != resolved_author
    ):
        reviewer = review_dispatch["reviewer_vendor"]
    if card is not None:
        card["author_vendor"] = resolved_author.strip().lower()
        card["reviewer_vendor"] = reviewer
        card["updated_at"] = utc_now_iso()
        save_state(project_dir, state)
        append_event(
            project_dir,
            action="reviewer_assigned",
            message=f"Assigned cross-vendor reviewer '{reviewer}' (author='{card['author_vendor']}') for {task_id}",
            stage=state.get("current_stage"),
            card_id=task_id,
            role="reviewer",
            vendor=reviewer,
        )
    return reviewer


def _default_vendor_for_role(role: str) -> str | None:
    """Look up default vendor for a role from factory/pipeline.yaml if configured."""
    cfg = load_pipeline_config()
    agents = cfg.get("agents")
    if isinstance(agents, dict):
        role_cfg = agents.get(role)
        if isinstance(role_cfg, dict) and isinstance(role_cfg.get("agent"), str):
            return role_cfg["agent"]
    return None


def render_worker_spec(
    project_dir: Path,
    role: str,
    task_id: str | None = None,
    vendor: str | None = None,
    output_path: Path | None = None,
) -> Path:
    """Render a self-contained worker spec combining role instructions and task context."""
    clean_role = role.strip().lower()
    if not clean_role:
        raise ValidationError("Role name cannot be empty.")

    state: dict[str, Any] = {}
    if state_file_path(project_dir).is_file():
        state = load_state(project_dir)

    project_slug = state.get("project") or project_dir.name
    project_title = state.get("title") or project_slug

    task_info: dict[str, Any] = {}
    if task_id:
        card = (state.get("cards") or {}).get(task_id)
        if isinstance(card, dict):
            task_info = dict(card)
        else:
            yaml_item = _find_task_in_yaml(project_dir, task_id)
            if yaml_item:
                task_info = yaml_item
            else:
                raise StateError(
                    f"Task '{task_id}' not found in state.json or .sdd/04-tasks.yaml"
                )

    resolved_vendor = (
        vendor
        or task_info.get("author_vendor")
        or _default_vendor_for_role(clean_role)
        or "unspecified"
    )
    if clean_role == "reviewer" and not vendor and task_info.get("reviewer_vendor"):
        resolved_vendor = task_info["reviewer_vendor"]

    role_prompt_path = PACKAGE_ROOT / "roles" / f"{clean_role}.md"
    if role_prompt_path.is_file():
        role_instructions = role_prompt_path.read_text(encoding="utf-8").strip()
    else:
        role_instructions = DEFAULT_ROLE_HINTS.get(
            clean_role,
            f"Execute SDD role '{clean_role}' strictly from .sdd/ artifacts.",
        )

    sdd_root = project_dir / ".sdd"
    read_refs: list[str] = []
    for doc_name in (
        "00-brief.md",
        "01-spec.md",
        "02-questions.md",
        "03-design.md",
        "04-tasks.yaml",
    ):
        if (sdd_root / doc_name).is_file():
            read_refs.append(f".sdd/{doc_name}")
    if not read_refs:
        read_refs = [".sdd/01-spec.md", ".sdd/03-design.md"]

    reqs = task_info.get("reqs") or []
    acs = task_info.get("acs") or []
    owns = task_info.get("owns") or []
    dod = task_info.get("dod") or []
    parent = task_info.get("parent")
    task_title = task_info.get("title") or task_id

    lines: list[str] = [
        f"# Worker Spec: {clean_role.upper()}" + (f" — {task_id}" if task_id else ""),
        "",
        f"- **ROLE:** {clean_role}",
        f"- **VENDOR:** {resolved_vendor}",
        f"- **PROJECT:** {project_slug} ({project_title})",
    ]
    if task_id:
        lines.append(
            f"- **TASK:** {task_id} — {task_title}"
            + (f" (parent: {parent})" if parent else "")
        )
        lines.append(f"- **REQS:** {', '.join(reqs) if reqs else 'none'}")
        lines.append(f"- **ACS:** {', '.join(acs) if acs else 'none'}")
        lines.append(f"- **OWN FILES:** {', '.join(owns) if owns else 'follow task scope'}")
        lines.append(f"- **DONE WHEN:** {'; '.join(dod) if dod else 'tests green, lint ok'}")
    lines.append(f"- **READ:** {', '.join(read_refs)}")
    lines.extend(
        [
            "",
            "---",
            "",
            f"## Role Instructions (`{clean_role}`)",
            "",
            role_instructions,
            "",
        ]
    )

    if output_path is not None:
        target_path = Path(output_path)
    elif task_id:
        safe_id = task_id.replace("/", "_").replace("\\", "_")
        target_path = sdd_root / "specs" / f"{safe_id}-{clean_role}.md"
    else:
        target_path = sdd_root / "specs" / f"{clean_role}.md"

    atomic_write_text(target_path, "\n".join(lines))
    return target_path
