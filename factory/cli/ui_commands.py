"""CLI commands for UI approval bookkeeping (M11 / G-UI).

Full gallery + Orca gate flow is specified in ``docs/plan/11-ui-approval.md``.
These commands let the Coordinator record skip / pending / approved status in
``state.json`` so stage transitions can enforce the gate.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Optional

import typer

from factory.cli.models import StateError, utc_now_iso
from factory.cli.state import append_event, load_state, resolve_project_dir, save_state

ui_app = typer.Typer(help="UI Designer / G-UI approval bookkeeping", no_args_is_help=True)

ProjectsDirOpt = Annotated[
    Optional[Path],
    typer.Option(
        "--projects-dir",
        envvar="FACTORY_PROJECTS_DIR",
        help="Base directory containing SDD projects (default: ./projects).",
    ),
]


def _set_ui_approval(
    project_dir: Path,
    *,
    status: str,
    reason: str | None = None,
    decisions: list[dict[str, Any]] | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    state = load_state(project_dir)
    payload: dict[str, Any] = {
        "status": status,
        "updated_at": utc_now_iso(),
    }
    if reason:
        payload["reason"] = reason
    if decisions is not None:
        payload["decisions"] = decisions
    if note:
        payload["note"] = note
    prev = state.get("ui_approval")
    if isinstance(prev, dict) and prev.get("revision"):
        payload["revision"] = prev["revision"]
    state["ui_approval"] = payload
    save_state(project_dir, state)
    detail = status if not reason else f"{status}: {reason}"
    append_event(
        project_dir,
        "ui_approval",
        detail,
        role="coordinator",
        artifact=note,
    )
    return payload


@ui_app.command("status")
def ui_status(
    project: str,
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Show current ui_approval record from state.json."""
    project_dir = resolve_project_dir(project, projects_dir=projects_dir)
    state = load_state(project_dir)
    typer.echo(json.dumps(state.get("ui_approval"), ensure_ascii=False, indent=2))


@ui_app.command("skip")
def ui_skip(
    project: str,
    reason: Annotated[str, typer.Option("--reason", help="Why UI approval is not required.")],
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Mark UI approval as skipped (API-only / no visible UI change)."""
    if not reason.strip():
        raise StateError("--reason is required when skipping G-UI.")
    project_dir = resolve_project_dir(project, projects_dir=projects_dir)
    payload = _set_ui_approval(project_dir, status="skipped", reason=reason.strip())
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@ui_app.command("require")
def ui_require(
    project: str,
    note: Annotated[
        Optional[str],
        typer.Option("--note", help="Which screens / REQ groups need variants."),
    ] = None,
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Mark that UI Designer + G-UI are required before design."""
    project_dir = resolve_project_dir(project, projects_dir=projects_dir)
    payload = _set_ui_approval(project_dir, status="pending", note=note)
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@ui_app.command("approve")
def ui_approve(
    project: str,
    group: Annotated[str, typer.Option("--group", help="Screen group id, e.g. recipe-form.")],
    decision: Annotated[
        str,
        typer.Option(
            "--decision",
            help="Path fragment to cite in design, e.g. ui/decisions/gate_abc.json",
        ),
    ],
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Record a human-approved UI variant (after G-UI resolve)."""
    if not group.strip() or not decision.strip():
        raise StateError("--group and --decision are required.")
    project_dir = resolve_project_dir(project, projects_dir=projects_dir)
    state = load_state(project_dir)
    existing = state.get("ui_approval") if isinstance(state.get("ui_approval"), dict) else {}
    decisions = list(existing.get("decisions") or []) if isinstance(existing, dict) else []
    decisions = [d for d in decisions if isinstance(d, dict) and d.get("group") != group.strip()]
    decisions.append({"group": group.strip(), "decision": decision.strip()})
    payload = _set_ui_approval(project_dir, status="approved", decisions=decisions)
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
