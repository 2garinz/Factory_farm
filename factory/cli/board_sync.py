"""Kanban board synchronization and standalone HTML snapshot exporter."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from factory.cli.models import (
    KANBAN_COLUMNS,
    KANBAN_COLUMN_SET,
    OrcaError,
    PACKAGE_ROOT,
    STAGES,
    VALID_VENDORS,
    StateError,
    utc_now_iso,
)
from factory.cli.orca_client import OrcaClient, OrcaClientProtocol, check_local_run
from factory.cli.state import (
    atomic_write_json,
    atomic_write_text,
    load_state,
    project_path,
    read_events,
)
from factory.cli.traceability import build_traceability


COLUMN_LABELS: dict[str, str] = {
    "backlog": "Backlog",
    "spec": "Spec",
    "ready": "Ready",
    "in_progress": "In Progress",
    "review": "Review",
    "changes_requested": "Changes Requested",
    "testing": "Testing",
    "sdd_check": "SDD Check",
    "done": "Done",
    "blocked": "Blocked / Needs Human",
}

GATE_TITLES: dict[str, str] = {
    "G1": "Approve Product Specification",
    "G-UI": "UI Variant Approved",
    "G2": "Approve Architecture & ADR",
    "G3": "Final Release Acceptance",
}


def _compute_metrics(
    state: dict[str, Any],
    cards: dict[str, dict[str, Any]],
    events: list[dict[str, Any]],
    reqs_map: dict[str, dict[str, Any]],
    trace_summary: dict[str, Any],
) -> dict[str, Any]:
    """Compute portfolio & operational metrics for board.json and reporting."""
    total_cards = len(cards)
    done_cards = sum(1 for c in cards.values() if c.get("column") == "done")

    total_subtasks = 0
    done_subtasks = 0
    review_rounds_total = 0
    bugs_found = 0
    gaps_found = 0
    cross_reviews: list[dict[str, Any]] = []

    vendor_activity: dict[str, int] = {v: 0 for v in VALID_VENDORS}

    for cid, card in cards.items():
        sub_map = card.get("subtasks") or {}
        if isinstance(sub_map, dict):
            total_subtasks += len(sub_map)
            done_subtasks += sum(
                1 for sub in sub_map.values() if isinstance(sub, dict) and sub.get("status") == "done"
            )
        elif isinstance(sub_map, list):
            total_subtasks += len(sub_map)
            done_subtasks += sum(
                1 for sub in sub_map if isinstance(sub, dict) and sub.get("status") == "done"
            )

        rounds = int(card.get("review_round") or 0)
        review_rounds_total += rounds

        ctype = card.get("type")
        if ctype == "bug":
            bugs_found += 1
        elif ctype == "gap":
            gaps_found += 1

        author = card.get("author_vendor")
        reviewer = card.get("reviewer_vendor")
        if author in vendor_activity:
            vendor_activity[author] += 1
        if reviewer in vendor_activity and reviewer != author:
            vendor_activity[reviewer] += 1

        if reviewer or rounds > 0 or card.get("verdict"):
            cross_reviews.append(
                {
                    "task_id": cid,
                    "title": card.get("title", cid),
                    "author": author,
                    "reviewer": reviewer,
                    "rounds": rounds,
                    "verdict": card.get("verdict") or "pending",
                }
            )

    changes_requested_events = 0
    for ev in events:
        vendor = ev.get("vendor")
        if vendor in vendor_activity:
            vendor_activity[vendor] += 1
        action = str(ev.get("action") or "").lower()
        msg = str(ev.get("message") or "").lower()
        if "changes_requested" in action or "verdict=changes_requested" in msg:
            changes_requested_events += 1

    changes_requested_cards = sum(
        1
        for c in cards.values()
        if c.get("column") == "changes_requested" or c.get("verdict") == "changes_requested"
    )
    changes_requested_count = max(changes_requested_events, changes_requested_cards)

    stages = state.get("stages") or {}
    total_duration_sec = round(
        sum(
            float(st["duration_sec"])
            for st in stages.values()
            if isinstance(st, dict) and st.get("duration_sec") is not None
        ),
        3,
    )

    must_reqs_total = int(
        trace_summary.get(
            "must_reqs_total",
            sum(1 for r in reqs_map.values() if r.get("priority") == "MUST"),
        )
    )
    must_reqs_passed = int(
        trace_summary.get(
            "must_reqs_passed",
            sum(
                1
                for r in reqs_map.values()
                if r.get("priority") == "MUST" and r.get("status") == "passed"
            ),
        )
    )
    all_reqs_total = int(trace_summary.get("total_reqs", len(reqs_map)))
    all_reqs_passed = int(
        trace_summary.get(
            "all_reqs_passed",
            sum(1 for r in reqs_map.values() if r.get("status") == "passed"),
        )
    )

    state_metrics = state.get("metrics") or {}
    return {
        "total_cards": total_cards,
        "done_cards": done_cards,
        "total_subtasks": total_subtasks,
        "done_subtasks": done_subtasks,
        "must_reqs_total": must_reqs_total,
        "must_reqs_passed": must_reqs_passed,
        "all_reqs_total": all_reqs_total,
        "all_reqs_passed": all_reqs_passed,
        "review_rounds_total": review_rounds_total,
        "changes_requested_count": changes_requested_count,
        "bugs_found": bugs_found,
        "gaps_found": gaps_found,
        "vendor_activity": vendor_activity,
        "cross_reviews": cross_reviews,
        "estimated_cost_usd": float(state_metrics.get("estimated_cost_usd") or 0.0),
        "workers_started": int(state_metrics.get("workers_started") or 0),
        "total_duration_sec": total_duration_sec,
    }


def _reconcile_live_orca(
    state: dict[str, Any],
    orca_client: OrcaClientProtocol,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Overlay Orca data on this board's in-memory snapshot, never on disk state."""
    run_id = state.get("orca_run_id")
    sources = {"tasks": "ok", "workers": "ok"}

    try:
        orca_tasks = orca_client.task_list(run_id=run_id)
    except (OrcaError, OSError):
        orca_tasks = []
        sources["tasks"] = "unavailable"

    try:
        orca_workers = orca_client.worker_list(run_id=run_id)
    except (OrcaError, OSError):
        orca_workers = []
        sources["workers"] = "unavailable"

    statuses = {t["id"]: t["status"] for t in orca_tasks if t.get("id") and t.get("status")}
    active_workers = [
        w for w in orca_workers if str(w.get("terminalState")).lower() in {"active", "running"}
    ]
    by_task = {
        w.get("taskId") or w.get("task_id"): w
        for w in active_workers
        if w.get("taskId") or w.get("task_id")
    }
    subtask_status = {"completed": "done", "dispatched": "in_progress", "running": "in_progress"}
    for card in (state.get("cards") or {}).values():
        if not isinstance(card, dict):
            continue
        subtasks = card.get("subtasks") or {}
        for sub in subtasks.values() if isinstance(subtasks, dict) else subtasks:
            if not isinstance(sub, dict):
                continue
            status = statuses.get(sub.get("orca_task_id"))
            if status:
                sub["status"] = subtask_status.get(status, status)

        task_id = card.get("orca_task_id")
        new_status = statuses.get(task_id)
        if new_status:
            card["orca_status"] = new_status
            if new_status == "ready" and card.get("column") == "backlog":
                card["column"] = "ready"
            elif new_status == "blocked" and card.get("column") not in {"done", "blocked"}:
                card["column"] = "blocked"

        # A separate review task must not replace the implementation task's status.
        review_id = (card.get("review_dispatch") or {}).get("task_id")
        review_worker = by_task.get(review_id)
        worker = review_worker or by_task.get(task_id)
        if not worker:
            continue
        agent = card.get("agent") or {}
        role = agent.get("role") or "developer"
        vendor = agent.get("vendor")
        if review_worker:
            role = "reviewer"
            vendor = card.get("reviewer_vendor")
        elif review_id and role == "reviewer":
            # The implementation resumed after a prior review.
            role = "developer"
            vendor = card.get("author_vendor")
        card["agent"] = {
            "role": role,
            "vendor": worker.get("agent") or vendor,
            "dispatch": worker.get("dispatchId") or worker.get("id"),
        }
        if card.get("column") in {"backlog", "ready", "in_progress", "changes_requested"}:
            card["column"] = "review" if role == "reviewer" else "in_progress"

    return active_workers, sources


def _serialize_board_stages(state_stages: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert state.json stages dict into UI-ordered list of stage objects."""
    result: list[dict[str, Any]] = []
    for idx, sdef in enumerate(STAGES):
        rec = state_stages.get(sdef.id) or {}
        result.append(
            {
                "id": sdef.id,
                "index": idx,
                "number": sdef.number,
                "label": f"{sdef.number} {sdef.label}",
                "status": rec.get("status", "pending"),
                "started_at": rec.get("started_at"),
                "completed_at": rec.get("completed_at"),
                "duration_sec": rec.get("duration_sec") or 0,
                "artifact": rec.get("artifact"),
                "loops": int(rec.get("loops") or 0),
            }
        )
    return result


def _gate_from_ui_approval(ui_approval: dict[str, Any]) -> dict[str, Any]:
    """Synthesize a board G-UI entry from state.ui_approval bookkeeping."""
    status = str(ui_approval.get("status") or "pending").lower()
    note = ui_approval.get("reason") or ui_approval.get("note")
    decided = ui_approval.get("updated_at") if status in {
        "skipped",
        "approved",
        "rejected",
    } else None
    return {
        "stage": "ui_design",
        "status": status,
        "mode": "human",
        "task_id": None,
        "orca_gate_id": None,
        "resolved_at": decided,
        "note": note,
    }


def _serialize_board_gates(
    state_gates: dict[str, Any],
    ui_approval: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Convert state.json gates (+ optional ui_approval → G-UI) into UI gate list."""
    result: list[dict[str, Any]] = []
    for gid in ("G1", "G-UI", "G2", "G3"):
        g = state_gates.get(gid)
        if gid == "G-UI" and not isinstance(g, dict) and isinstance(ui_approval, dict):
            g = _gate_from_ui_approval(ui_approval)
        if not isinstance(g, dict):
            continue
        result.append(
            {
                "id": gid,
                "stage": g.get("stage"),
                "title": GATE_TITLES.get(gid, gid),
                "status": g.get("status", "pending"),
                "mode": g.get("mode", "human"),
                "task_id": g.get("task_id"),
                "orca_gate_id": g.get("orca_gate_id"),
                "decided_at": g.get("resolved_at"),
                "note": g.get("note"),
            }
        )
    return result


def _serialize_board_cards(state_cards: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert state.json cards dict into UI-compatible list with array subtasks."""
    result: list[dict[str, Any]] = []
    for cid, card in state_cards.items():
        if not isinstance(card, dict):
            continue
        col = card.get("column") or "backlog"
        if col not in KANBAN_COLUMN_SET:
            col = "backlog"
        raw_subtasks = card.get("subtasks") or {}
        if isinstance(raw_subtasks, dict):
            subtasks_list = list(raw_subtasks.values())
        elif isinstance(raw_subtasks, list):
            subtasks_list = list(raw_subtasks)
        else:
            subtasks_list = []

        serialized = dict(card)
        serialized["id"] = card.get("id") or cid
        serialized["column"] = col
        serialized["subtasks"] = subtasks_list
        result.append(serialized)
    return result


def sync_board(
    project_dir: Path,
    *,
    live_orca: bool = False,
    orca_client: OrcaClientProtocol | None = None,
) -> dict[str, Any]:
    """Build .sdd/board.json combining state.json, events.jsonl, traceability, and optional Orca state."""
    state = load_state(project_dir)
    cards: dict[str, dict[str, Any]] = state.get("cards") or {}

    workers: list[dict[str, Any]] = []
    sources = {"tasks": "offline", "workers": "offline"}
    if (live_orca or orca_client is not None) and check_local_run(project_dir):
        client = orca_client if orca_client is not None else OrcaClient(project_dir=project_dir)
        workers, sources = _reconcile_live_orca(state, client)
    else:
        for cid, card in cards.items():
            if not isinstance(card, dict):
                continue
            agent = card.get("agent")
            if isinstance(agent, dict) and card.get("column") in {
                "in_progress",
                "review",
                "testing",
                "sdd_check",
            }:
                workers.append(
                    {
                        "dispatchId": agent.get("dispatch"),
                        "taskId": cid,
                        "role": agent.get("role"),
                        "agent": agent.get("vendor"),
                        "terminalState": "unverified",
                        "worktree": card.get("worktree_path"),
                    }
                )

    events = read_events(project_dir)

    reqs_map: dict[str, dict[str, Any]] = {}
    trace_summary: dict[str, Any] = {}
    spec_path = project_dir / ".sdd" / "01-spec.md"
    if spec_path.is_file():
        trace = build_traceability(project_dir, strict=False, write_output=False)
        trace_summary = trace.get("summary") or {}
        for req in trace.get("requirements") or []:
            reqs_map[req["id"]] = {
                "id": req["id"],
                "title": req["title"],
                "priority": req["priority"],
                "description": req.get("description", ""),
                "acs": req.get("ac_details")
                or [{"id": ac_id, "text": ac_id} for ac_id in (req.get("acs") or [])],
                "ac_ids": list(req.get("acs") or []),
                "covered_by_tasks": list(req.get("tasks") or []),
                "covered_by_tests": [
                    tc.get("name") for tc in (req.get("test_cases") or []) if tc.get("name")
                ]
                or list(req.get("test_files") or []),
                "tasks": list(req.get("tasks") or []),
                "code_files": list(req.get("code_files") or []),
                "test_files": list(req.get("test_files") or []),
                "tests_passed": int(req.get("tests_passed") or 0),
                "tests_failed": int(req.get("tests_failed") or 0),
                "status": req.get("status", "missing"),
            }

    columns = [{"id": col, "label": COLUMN_LABELS[col]} for col in KANBAN_COLUMNS]
    metrics = _compute_metrics(state, cards, events, reqs_map, trace_summary)
    board: dict[str, Any] = {
        "project": state.get("project"),
        "title": state.get("title"),
        "updated_at": utc_now_iso(),
        "autonomy": state.get("autonomy", "gated"),
        "orca_run_id": state.get("orca_run_id"),
        "current_stage": state.get("current_stage"),
        "stages": _serialize_board_stages(state.get("stages") or {}),
        "gates": _serialize_board_gates(
            state.get("gates") or {},
            state.get("ui_approval") if isinstance(state.get("ui_approval"), dict) else None,
        ),
        "columns": columns,
        "cards": _serialize_board_cards(cards),
        "reqs": reqs_map,
        "workers": workers,
        "orca_sync": sources,
        "events": events,
        "metrics": metrics,
    }

    board_path = project_path(project_dir, ".sdd/board.json")
    atomic_write_json(board_path, board)
    return board


def watch_board(
    project_dir: Path,
    *,
    live_orca: bool = False,
    orca_client: OrcaClientProtocol | None = None,
    interval: float = 2.0,
    max_iterations: int | None = None,
    on_sync: Callable[[dict[str, Any], int], None] | None = None,
) -> dict[str, Any]:
    """Continuously sync board.json every `interval` seconds until max_iterations or KeyboardInterrupt."""
    if interval < 0:
        raise StateError("Watch interval must be >= 0.")
    if max_iterations is not None and max_iterations < 1:
        raise StateError("max_iterations must be >= 1.")

    iterations = 0
    last_board: dict[str, Any] = {}
    try:
        while True:
            last_board = sync_board(
                project_dir, live_orca=live_orca, orca_client=orca_client
            )
            iterations += 1
            if on_sync is not None:
                on_sync(last_board, iterations)
            if max_iterations is not None and iterations >= max_iterations:
                break
            if interval > 0:
                time.sleep(interval)
    except KeyboardInterrupt:
        pass
    return last_board


def _collect_sdd_artifacts(sdd_root: Path) -> dict[str, str]:
    """Collect .md and .yaml artifacts inside .sdd/ keyed by forward-slash relative path."""
    artifacts: dict[str, str] = {}
    if not sdd_root.is_dir():
        return artifacts

    for pattern in ("*.md", "*.yaml", "*.yml"):
        for path in sorted(sdd_root.glob(pattern)):
            if path.is_file():
                rel = path.relative_to(sdd_root).as_posix()
                artifacts[rel] = path.read_text(encoding="utf-8", errors="replace")

    for sub in ("reviews", "reports", "specs"):
        sub_dir = sdd_root / sub
        if not sub_dir.is_dir():
            continue
        for path in sorted(sub_dir.rglob("*.md")):
            if path.is_file():
                rel = path.relative_to(sdd_root).as_posix()
                artifacts[rel] = path.read_text(encoding="utf-8", errors="replace")

    return artifacts


def _fallback_snapshot_html(title: str, snapshot_script: str) -> str:
    """Render clean fallback standalone snapshot HTML when factory/board UI assets are absent."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Factory Board Snapshot — {title}</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; background: #0f172a; color: #e2e8f0; padding: 24px; }}
    h1 {{ margin-top: 0; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }}
    .col {{ background: #1e293b; border-radius: 8px; padding: 12px; border: 1px solid #334155; }}
    .card {{ background: #0f172a; border-radius: 6px; padding: 8px; margin-top: 8px; border: 1px solid #475569; }}
  </style>
  {snapshot_script}
</head>
<body>
  <h1 id="board-title">Factory Board Snapshot</h1>
  <div id="board-root" class="grid"></div>
  <script type="module">
    const snap = window.__FACTORY_SNAPSHOT__ || {{}};
    const board = snap.board || {{}};
    document.getElementById("board-title").textContent = `${{board.title || board.project || "Factory"}} — ${{board.current_stage || ""}}`;
    const root = document.getElementById("board-root");
    for (const col of (board.columns || [])) {{
      const colCards = (board.cards || []).filter(c => c.column === col.id);
      const colEl = document.createElement("div");
      colEl.className = "col";
      const h = document.createElement("h3");
      h.textContent = `${{col.label}} (${{colCards.length}})`;
      colEl.appendChild(h);
      for (const c of colCards) {{
        const cardEl = document.createElement("div");
        cardEl.className = "card";
        cardEl.textContent = `${{c.id}}: ${{c.title || ""}} [${{c.author_vendor || "-"}}]`;
        colEl.appendChild(cardEl);
      }}
      root.appendChild(colEl);
    }}
  </script>
</body>
</html>
"""


def export_board_snapshot(
    project_dir: Path,
    *,
    board_ui_dir: Path | None = None,
) -> Path:
    """Sync board.json and export self-contained .sdd/board-snapshot.html with embedded artifacts."""
    board = sync_board(project_dir)
    sdd_root = project_dir / ".sdd"
    artifacts = _collect_sdd_artifacts(sdd_root)

    snapshot_payload = {"board": board, "artifacts": artifacts}
    raw_json = json.dumps(snapshot_payload, ensure_ascii=False)
    safe_json = raw_json.replace("</", "<\\/")
    snapshot_script = f"<script>window.__FACTORY_SNAPSHOT__ = {safe_json};</script>"

    ui_dir = board_ui_dir if board_ui_dir is not None else (PACKAGE_ROOT / "board")
    index_path = ui_dir / "index.html"
    styles_path = ui_dir / "styles.css"
    app_js_path = ui_dir / "app.js"

    if index_path.is_file():
        html = index_path.read_text(encoding="utf-8")
        if styles_path.is_file():
            css = styles_path.read_text(encoding="utf-8").replace("</style>", "<\\/style>")
            style_tag = f"<style>\n{css}\n</style>"
            if re.search(r'<link[^>]+href=["\'][^"\']*styles\.css["\'][^>]*>', html, re.IGNORECASE):
                html = re.sub(
                    r'<link[^>]+href=["\'][^"\']*styles\.css["\'][^>]*>',
                    lambda _: style_tag,
                    html,
                    count=1,
                    flags=re.IGNORECASE,
                )
            elif "</head>" in html:
                html = html.replace("</head>", f"{style_tag}\n</head>", 1)

        if "</head>" in html:
            html = html.replace("</head>", f"{snapshot_script}\n</head>", 1)
        else:
            html = snapshot_script + "\n" + html

        if app_js_path.is_file():
            js = app_js_path.read_text(encoding="utf-8").replace("</script>", "<\\/script>")
            js_tag = f'<script type="module">\n{js}\n</script>'
            if re.search(
                r'<script[^>]+src=["\'][^"\']*app\.js["\'][^>]*>\s*</script>',
                html,
                re.IGNORECASE,
            ):
                html = re.sub(
                    r'<script[^>]+src=["\'][^"\']*app\.js["\'][^>]*>\s*</script>',
                    lambda _: js_tag,
                    html,
                    count=1,
                    flags=re.IGNORECASE,
                )
            elif "</body>" in html:
                html = html.replace("</body>", f"{js_tag}\n</body>", 1)
            else:
                html += "\n" + js_tag
    else:
        html = _fallback_snapshot_html(
            str(board.get("title") or board.get("project") or "Factory"),
            snapshot_script,
        )

    out_path = project_path(project_dir, ".sdd/board-snapshot.html")
    atomic_write_text(out_path, html)
    return out_path
