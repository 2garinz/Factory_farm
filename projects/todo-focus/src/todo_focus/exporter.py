"""Escaped Markdown report generator for completed Todo Focus tasks.

Covers:
- REQ-004 (AC-004.1, AC-004.2, AC-004.3): Markdown bullet-list export of done tasks
  ordered by ``completed_at DESC, id DESC``, filter summary, HTTP 200 empty state.
- REQ-005 (AC-005.2): Neutralizes HTML/Markdown injection payloads in titles and tags.
- NFR-002: Zero third-party runtime dependencies (Python 3.11+ stdlib only) and
  100% newline-to-space normalization + single-pass backslash escaping.
"""

from __future__ import annotations

import re
from typing import Any

# Single-pass regex escaping all Markdown/HTML metacharacters: \ ` * _ [ ] < > # |
_MD_ESCAPE_RE = re.compile(r"([\\`*_[\]<>#|])")
_NEWLINE_RE = re.compile(r"\r\n|\r|\n")


def escape_markdown(text: str) -> str:
    """Normalize line breaks to spaces and backslash-escape Markdown/HTML metacharacters.

    Covers REQ-004 (AC-004.3), REQ-005 (AC-005.2), and NFR-002.
    """
    single_line = _NEWLINE_RE.sub(" ", text)
    return _MD_ESCAPE_RE.sub(r"\\\1", single_line)


def _completed_sort_key(task: dict[str, Any]) -> tuple[Any, ...]:
    """Sort completed tasks deterministically by completed_at DESC, id DESC."""
    completed_at = task.get("completed_at")
    completed_str = str(completed_at or "")
    completed_desc_key = tuple(-ord(ch) for ch in completed_str) + (1,)
    return (
        completed_at is None,
        completed_desc_key,
        -int(task.get("id", 0)),
    )


def render_markdown_report(
    tasks: list[dict[str, Any]],
    *,
    tag: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> str:
    """Render completed tasks into a safe, deterministic Markdown summary report.

    Covers REQ-004 (AC-004.1, AC-004.2, AC-004.3), AC-005.2, and NFR-002.
    """
    blocks: list[str] = ["# Отчёт по выполненным задачам"]

    filter_parts: list[str] = []
    if tag is not None and tag.strip():
        filter_parts.append(f"tag={escape_markdown(tag.strip())}")
    if date_from is not None and date_from.strip():
        filter_parts.append(f"с={escape_markdown(date_from.strip())}")
    if date_to is not None and date_to.strip():
        filter_parts.append(f"по={escape_markdown(date_to.strip())}")

    if filter_parts:
        blocks.append("Фильтры: " + ", ".join(filter_parts))

    sorted_tasks = sorted(tasks, key=_completed_sort_key)

    if sorted_tasks:
        bullet_lines: list[str] = []
        for task in sorted_tasks:
            raw_tags = task.get("tags") or []
            tags_text = (
                ", ".join(escape_markdown(str(t)) for t in raw_tags)
                if raw_tags
                else "-"
            )
            completed_date = str(task.get("completed_at") or "")[:10] or "-"
            title_text = escape_markdown(str(task.get("title", "")))
            priority_text = escape_markdown(str(task.get("priority", "")))
            sessions_count = int(task.get("focus_sessions", 0))
            bullet_lines.append(
                f"- {title_text} | приоритет: {priority_text} | теги: {tags_text} "
                f"| фокус-сессии: {sessions_count} | завершено: {completed_date}"
            )
        blocks.append("\n".join(bullet_lines))
    else:
        blocks.append("Выполненные задачи не найдены.")

    total_sessions = sum(int(t.get("focus_sessions", 0)) for t in sorted_tasks)
    blocks.append(f"Итого: {len(sorted_tasks)} задач, {total_sessions} фокус-сессий")

    return "\n\n".join(blocks) + "\n"
