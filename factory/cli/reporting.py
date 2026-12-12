"""Deterministic metrics computation and final Markdown + HTML portfolio reports."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from factory.cli.board_sync import sync_board
from factory.cli.models import STAGES
from factory.cli.state import atomic_write_text, project_path


def compute_metrics(project_dir: Path) -> dict[str, Any]:
    """Compute structured operational, traceability, stage, and review metrics for a project."""
    board = sync_board(project_dir)
    return {
        "project": board.get("project"),
        "title": board.get("title"),
        "autonomy": board.get("autonomy"),
        "orca_run_id": board.get("orca_run_id"),
        "current_stage": board.get("current_stage"),
        "updated_at": board.get("updated_at"),
        "metrics": board.get("metrics") or {},
        "stages": board.get("stages") or {},
        "gates": board.get("gates") or {},
        "reqs": board.get("reqs") or {},
    }


def _status_badge_class(status: str) -> str:
    if status in {"passed", "done", "approved", "approve"}:
        return "badge-pass"
    if status in {"failed", "rejected", "changes_requested", "missing"}:
        return "badge-fail"
    if status in {"in_progress", "linked"}:
        return "badge-warn"
    return "badge-neutral"


def _stages_by_id(board: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = board.get("stages") or []
    if isinstance(raw, list):
        return {s["id"]: s for s in raw if isinstance(s, dict) and s.get("id")}
    if isinstance(raw, dict):
        return raw
    return {}


def _render_report_html(board: dict[str, Any]) -> str:
    """Render standalone HTML portfolio report from synced board data."""
    m = board.get("metrics") or {}
    stages = _stages_by_id(board)
    reqs_map = board.get("reqs") or {}
    cross_reviews = m.get("cross_reviews") or []
    vendor_activity = m.get("vendor_activity") or {}

    title = html.escape(str(board.get("title") or board.get("project") or "Factory Project"))
    project = html.escape(str(board.get("project") or ""))
    autonomy = html.escape(str(board.get("autonomy") or "gated"))
    current_stage = html.escape(str(board.get("current_stage") or ""))
    run_id = html.escape(str(board.get("orca_run_id") or "local-dry-run"))
    updated_at = html.escape(str(board.get("updated_at") or ""))

    kpi_cards = [
        ("Tasks Done", f"{m.get('done_cards', 0)} / {m.get('total_cards', 0)}"),
        ("Subtasks Done", f"{m.get('done_subtasks', 0)} / {m.get('total_subtasks', 0)}"),
        ("MUST REQs Passed", f"{m.get('must_reqs_passed', 0)} / {m.get('must_reqs_total', 0)}"),
        ("All REQs Passed", f"{m.get('all_reqs_passed', 0)} / {m.get('all_reqs_total', 0)}"),
        ("Review Rounds", str(m.get("review_rounds_total", 0))),
        ("Bugs / Gaps", f"{m.get('bugs_found', 0)} / {m.get('gaps_found', 0)}"),
        ("Total Duration", f"{m.get('total_duration_sec', 0.0)}s"),
        ("Estimated Cost", f"${m.get('estimated_cost_usd', 0.0):.2f}"),
    ]
    kpi_html = "\n".join(
        f'<div class="kpi"><div class="kpi-label">{html.escape(k)}</div>'
        f'<div class="kpi-val">{html.escape(v)}</div></div>'
        for k, v in kpi_cards
    )

    stage_rows = []
    for sdef in STAGES:
        srec = stages.get(sdef.id) or {}
        st_status = str(srec.get("status") or "pending")
        dur = srec.get("duration_sec")
        dur_str = f"{dur}s" if dur is not None else "—"
        art = html.escape(str(srec.get("artifact") or "—"))
        stage_rows.append(
            f"<tr>"
            f"<td>{html.escape(sdef.number)}</td>"
            f"<td>{html.escape(sdef.label)} (<code>{html.escape(sdef.id)}</code>)</td>"
            f'<td><span class="badge {_status_badge_class(st_status)}">{html.escape(st_status)}</span></td>'
            f"<td>{int(srec.get('loops') or 0)}</td>"
            f"<td>{html.escape(dur_str)}</td>"
            f"<td><code>{art}</code></td>"
            f"</tr>"
        )
    stage_rows_html = "\n".join(stage_rows)

    review_rows = []
    for cr in cross_reviews:
        verdict = str(cr.get("verdict") or "pending")
        review_rows.append(
            f"<tr>"
            f"<td><code>{html.escape(str(cr.get('task_id') or ''))}</code></td>"
            f"<td>{html.escape(str(cr.get('title') or ''))}</td>"
            f"<td>{html.escape(str(cr.get('author') or '—'))}</td>"
            f"<td>{html.escape(str(cr.get('reviewer') or '—'))}</td>"
            f"<td>{int(cr.get('rounds') or 0)}</td>"
            f'<td><span class="badge {_status_badge_class(verdict)}">{html.escape(verdict)}</span></td>'
            f"</tr>"
        )
    if not review_rows:
        review_rows.append('<tr><td colspan="6">No cross-vendor reviews recorded yet.</td></tr>')
    review_rows_html = "\n".join(review_rows)

    trace_rows = []
    for req_id, req in reqs_map.items():
        status = str(req.get("status") or "missing")
        raw_acs = req.get("ac_ids") or req.get("acs") or []
        ac_labels = [
            a.get("id", "") if isinstance(a, dict) else str(a) for a in raw_acs
        ]
        acs = ", ".join(ac_labels) or "—"
        tasks = ", ".join(req.get("tasks") or req.get("covered_by_tasks") or []) or "—"
        tfiles = ", ".join(req.get("test_files") or []) or "—"
        tests_summary = f"{req.get('tests_passed', 0)} passed / {req.get('tests_failed', 0)} failed"
        trace_rows.append(
            f"<tr>"
            f"<td><code>{html.escape(req_id)}</code></td>"
            f"<td>{html.escape(str(req.get('priority') or ''))}</td>"
            f"<td>{html.escape(str(req.get('title') or ''))}</td>"
            f"<td><code>{html.escape(acs)}</code></td>"
            f"<td><code>{html.escape(tasks)}</code></td>"
            f"<td><code>{html.escape(tfiles)}</code></td>"
            f"<td>{html.escape(tests_summary)}</td>"
            f'<td><span class="badge {_status_badge_class(status)}">{html.escape(status)}</span></td>'
            f"</tr>"
        )
    if not trace_rows:
        trace_rows.append('<tr><td colspan="8">No requirements parsed.</td></tr>')
    trace_rows_html = "\n".join(trace_rows)

    vendor_rows = []
    cards_list = board.get("cards") if isinstance(board.get("cards"), list) else []
    events_list = board.get("events") if isinstance(board.get("events"), list) else []
    for vendor, stats in vendor_activity.items():
        if isinstance(stats, dict):
            c_count = int(stats.get("cards", 0))
            e_count = int(stats.get("events", 0))
            total_count = c_count + e_count
        else:
            total_count = int(stats or 0)
            c_count = sum(
                1
                for c in cards_list
                if isinstance(c, dict)
                and (c.get("author_vendor") == vendor or c.get("reviewer_vendor") == vendor)
            )
            e_count = sum(
                1 for ev in events_list if isinstance(ev, dict) and ev.get("vendor") == vendor
            )
        vendor_rows.append(
            f"<tr><td><strong>{html.escape(vendor)}</strong></td>"
            f"<td>{c_count}</td>"
            f"<td>{e_count}</td>"
            f"<td>{total_count}</td></tr>"
        )
    vendor_rows_html = "\n".join(vendor_rows)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Final SDD Report — {title}</title>
  <style>
    :root {{ --bg: #0b1120; --card: #111827; --border: #1f2937; --text: #f3f4f6; --muted: #9ca3af; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--text); padding: 32px; line-height: 1.5; }}
    .container {{ max-width: 1180px; margin: 0 auto; }}
    header {{ border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 24px; }}
    h1 {{ margin: 0 0 8px 0; font-size: 28px; }}
    h2 {{ margin-top: 32px; font-size: 20px; border-left: 4px solid #38bdf8; padding-left: 10px; }}
    .meta {{ color: var(--muted); font-size: 14px; display: flex; gap: 16px; flex-wrap: wrap; }}
    .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }}
    .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
    .kpi-label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi-val {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
    table {{ width: 100%; border-collapse: collapse; background: var(--card); border: 1px solid var(--border); border-radius: 8px; overflow: hidden; margin-top: 10px; font-size: 14px; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
    th {{ background: #172033; color: #cbd5e1; font-weight: 600; }}
    code {{ background: #1e293b; padding: 2px 5px; border-radius: 4px; font-size: 12px; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
    .badge-pass {{ background: #064e3b; color: #6ee7b7; }}
    .badge-fail {{ background: #7f1d1d; color: #fca5a5; }}
    .badge-warn {{ background: #78350f; color: #fcd34d; }}
    .badge-neutral {{ background: #334155; color: #cbd5e1; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>SDD Factory Final Report: {title}</h1>
      <div class="meta">
        <span>Project: <code>{project}</code></span>
        <span>Stage: <code>{current_stage}</code></span>
        <span>Autonomy: <code>{autonomy}</code></span>
        <span>Orca Run: <code>{run_id}</code></span>
        <span>Generated: {updated_at}</span>
      </div>
    </header>

    <section class="kpis">
      {kpi_html}
    </section>

    <h2>Pipeline Timeline (Stages 0–9)</h2>
    <table>
      <thead><tr><th>#</th><th>Stage</th><th>Status</th><th>Loops</th><th>Duration</th><th>Artifact</th></tr></thead>
      <tbody>{stage_rows_html}</tbody>
    </table>

    <h2>Cross-Vendor Review Matrix</h2>
    <table>
      <thead><tr><th>Task</th><th>Title</th><th>Author</th><th>Reviewer</th><th>Rounds</th><th>Verdict</th></tr></thead>
      <tbody>{review_rows_html}</tbody>
    </table>

    <h2>Requirements Traceability Matrix</h2>
    <table>
      <thead><tr><th>REQ</th><th>Priority</th><th>Title</th><th>ACs</th><th>Tasks</th><th>Test Files</th><th>Tests</th><th>Status</th></tr></thead>
      <tbody>{trace_rows_html}</tbody>
    </table>

    <h2>Vendor Activity</h2>
    <table>
      <thead><tr><th>Vendor</th><th>Cards</th><th>Events</th><th>Total</th></tr></thead>
      <tbody>{vendor_rows_html}</tbody>
    </table>
  </div>
</body>
</html>
"""


def _render_report_md(board: dict[str, Any]) -> str:
    """Render deterministic final-report.md following 06-artifacts-and-templates.md."""
    m = board.get("metrics") or {}
    stages = _stages_by_id(board)
    reqs_map = board.get("reqs") or {}
    cross_reviews = m.get("cross_reviews") or []

    title = board.get("title") or board.get("project") or "Factory Project"
    lines: list[str] = [
        f"# Final report: {title}",
        "",
        "## Итог",
        (
            f"Проект `{board.get('project')}` прошёл SDD-пайплайн до стадии "
            f"`{board.get('current_stage')}` (autonomy: `{board.get('autonomy')}`). "
            f"Закрыто карточек: {m.get('done_cards', 0)}/{m.get('total_cards', 0)}, "
            f"MUST-требований пройдено: {m.get('must_reqs_passed', 0)}/{m.get('must_reqs_total', 0)}."
        ),
        "",
        "## Как запустить",
        "См. конфигурацию и исходники в каталоге проекта (`src/`, `tests/`).",
        "",
        "## Матрица трассируемости",
        "| REQ | Приоритет | AC | Задачи | Тесты | Статус |",
        "|---|---|---|---|---|---|",
    ]

    if reqs_map:
        for req_id, req in reqs_map.items():
            raw_acs = req.get("ac_ids") or req.get("acs") or []
            ac_labels = [
                a.get("id", "") if isinstance(a, dict) else str(a) for a in raw_acs
            ]
            acs = ", ".join(ac_labels) or "—"
            tasks = ", ".join(req.get("tasks") or req.get("covered_by_tasks") or []) or "—"
            tests_info = f"{req.get('tests_passed', 0)} passed / {req.get('tests_failed', 0)} failed"
            lines.append(
                f"| {req_id} | {req.get('priority', '')} | {acs} | {tasks} | {tests_info} | {req.get('status', 'missing')} |"
            )
    else:
        lines.append("| — | — | — | — | — | — |")

    lines.extend(
        [
            "",
            "## Метрики прогона",
            "| Стадия | Статус | Длительность (с) | Циклы | Артефакт |",
            "|---|---|---|---|---|",
        ]
    )
    for sdef in STAGES:
        srec = stages.get(sdef.id) or {}
        dur = srec.get("duration_sec")
        dur_str = str(dur) if dur is not None else "—"
        lines.append(
            f"| {sdef.number}. {sdef.label} | {srec.get('status', 'pending')} | "
            f"{dur_str} | {srec.get('loops', 0)} | {srec.get('artifact') or '—'} |"
        )

    lines.extend(
        [
            "",
            "## Качество и кросс-ревью",
            f"- Кругов ревью всего: {m.get('review_rounds_total', 0)}",
            f"- Возвратов (changes_requested): {m.get('changes_requested_count', 0)}",
            f"- Багов найдено: {m.get('bugs_found', 0)}",
            f"- Пробелов (gaps): {m.get('gaps_found', 0)}",
            f"- Стоимость прогона (USD): ${m.get('estimated_cost_usd', 0.0):.2f}",
            "",
        ]
    )

    if cross_reviews:
        lines.extend(
            [
                "| Задача | Автор | Ревьюер | Раунды | Вердикт |",
                "|---|---|---|---|---|",
            ]
        )
        for cr in cross_reviews:
            lines.append(
                f"| {cr.get('task_id')} | {cr.get('author') or '—'} | "
                f"{cr.get('reviewer') or '—'} | {cr.get('rounds', 0)} | {cr.get('verdict') or 'pending'} |"
            )
        lines.append("")

    lines.extend(
        [
            "## Отклонения от спеки и принятые допущения",
            "См. `.sdd/01-spec.md` и `.sdd/reports/sdd-audit.md`.",
            "",
            "## Известные ограничения / следующий шаг",
            "Приёмка на гейте G3 перед релизом.",
            "",
        ]
    )
    return "\n".join(lines)


def generate_report(
    project_dir: Path,
    *,
    write_md: bool = True,
    overwrite_md: bool = False,
) -> tuple[Path, Path]:
    """Generate deterministic .sdd/reports/final-report.html and optionally final-report.md."""
    board = sync_board(project_dir)
    reports_dir = project_path(project_dir, ".sdd/reports")
    reports_dir.mkdir(parents=True, exist_ok=True)

    html_path = reports_dir / "final-report.html"
    md_path = reports_dir / "final-report.md"

    atomic_write_text(html_path, _render_report_html(board))
    if write_md and (not md_path.is_file() or overwrite_md):
        atomic_write_text(md_path, _render_report_md(board))

    return html_path, md_path
