"""UI approval gate helpers (M11 / G-UI).

Coordinator must record an explicit disposition after G1 via
``factory ui skip <project>`` or ``factory ui require <project>``. When
``state["ui_approval"]`` is unset (``None``), or records a pending /
rejected / needs_revision decision, design and later stages stay blocked.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from factory.cli.models import StateError


def _ui_state(state: dict[str, Any]) -> dict[str, Any] | None:
    raw = state.get("ui_approval")
    return raw if isinstance(raw, dict) else None


def require_ui_approval(project_dir: Path, state: dict[str, Any]) -> None:
    """Enforce explicit G-UI disposition before design.

    ``project_dir`` is reserved for future manifest/hash checks against
    ``.sdd/ui/`` artifacts described in ``docs/plan/11-ui-approval.md``.
    """
    _ = project_dir
    info = _ui_state(state)
    if info is None:
        raise StateError(
            "UI approval was never assessed (ui_approval is null). "
            "After G1 run `uv run factory ui skip <project> --reason ...` or "
            "`uv run factory ui require <project> ...` before design."
        )
    status = str(info.get("status") or "").lower()
    if status == "skipped":
        return
    if status == "approved":
        if not approved_ui_refs(project_dir, state):
            raise StateError(
                "ui_approval status is 'approved' but the decisions list is empty. "
                "Record at least one decision via `uv run factory ui approve "
                "<project> --group ... --decision ui/decisions/<gate-id>.json`."
            )
        return
    if status == "pending":
        raise StateError(
            "Gate G-UI is pending: human must approve a UI variant before design."
        )
    if status in {"rejected", "needs_revision"}:
        raise StateError(
            f"Gate G-UI status is '{status}'. Resolve UI approval before design."
        )
    raise StateError(
        f"Unknown ui_approval.status '{status}'. "
        "Expected skipped | pending | approved | rejected | needs_revision."
    )


def approved_ui_refs(project_dir: Path, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return approved UI decision refs that Design must cite.

    Each item: ``{"group": str, "decision": str}`` where ``decision`` is a
    path fragment (for example ``ui/decisions/<gate-id>.json``) expected in
    ``03-design.md``. Empty when UI was skipped or not approved.
    """
    _ = project_dir
    info = _ui_state(state)
    if not info or str(info.get("status") or "").lower() != "approved":
        return []
    refs = info.get("decisions")
    if not isinstance(refs, list):
        return []
    out: list[dict[str, Any]] = []
    for item in refs:
        if not isinstance(item, dict):
            continue
        group = item.get("group")
        decision = item.get("decision")
        if isinstance(group, str) and isinstance(decision, str) and group and decision:
            out.append({"group": group, "decision": decision})
    return out
