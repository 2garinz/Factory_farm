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

from factory.cli.models import FactoryError, StateError, utc_now_iso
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


def _ctx_projects_dir(ctx: typer.Context, cmd_projects_dir: Optional[Path]) -> Optional[Path]:
    """Honor command flag, then walk parent Typer contexts for global --projects-dir."""
    if cmd_projects_dir is not None:
        return cmd_projects_dir
    current: typer.Context | None = ctx
    while current is not None:
        if isinstance(current.obj, dict):
            value = current.obj.get("projects_dir")
            if value is not None:
                return value
        current = current.parent
    return None


def _resolve_proj(
    ctx: typer.Context, project: str, cmd_projects_dir: Optional[Path]
) -> Path:
    return resolve_project_dir(project, _ctx_projects_dir(ctx, cmd_projects_dir))


def _set_ui_approval(
    project_dir: Path,
    *,
    status: str,
    reason: str | None = None,
    decisions: list[dict[str, Any]] | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    if status == "skipped" and not (reason and reason.strip()):
        raise StateError("--reason is required when skipping G-UI.")
    if status == "approved" and not decisions:
        raise StateError(
            "Cannot set ui_approval to 'approved' with an empty decisions list. "
            "Pass at least one {group, decision} entry."
        )
    state = load_state(project_dir)
    payload: dict[str, Any] = {
        "status": status,
        "updated_at": utc_now_iso(),
    }
    if reason and reason.strip():
        payload["reason"] = reason.strip()
    if decisions is not None:
        payload["decisions"] = decisions
    if note:
        payload["note"] = note
    prev = state.get("ui_approval")
    if isinstance(prev, dict) and prev.get("revision"):
        payload["revision"] = prev["revision"]
    state["ui_approval"] = payload
    save_state(project_dir, state)
    detail = status if not payload.get("reason") else f"{status}: {payload['reason']}"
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
    ctx: typer.Context,
    project: str,
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Show current ui_approval record from state.json."""
    try:
        project_dir = _resolve_proj(ctx, project, projects_dir)
        state = load_state(project_dir)
        typer.echo(json.dumps(state.get("ui_approval"), ensure_ascii=False, indent=2))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@ui_app.command("skip")
def ui_skip(
    ctx: typer.Context,
    project: str,
    reason: Annotated[
        str,
        typer.Option(
            "--reason",
            help="Why UI approval is not required (required, non-empty).",
        ),
    ],
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Mark UI approval as skipped (API-only / no visible UI change).

    ``--reason`` is required by the CLI and must be non-empty after strip;
    empty/whitespace-only values are rejected.
    """
    try:
        project_dir = _resolve_proj(ctx, project, projects_dir)
        payload = _set_ui_approval(project_dir, status="skipped", reason=reason)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@ui_app.command("require")
def ui_require(
    ctx: typer.Context,
    project: str,
    note: Annotated[
        Optional[str],
        typer.Option("--note", help="Which screens / REQ groups need variants."),
    ] = None,
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Mark that UI Designer + G-UI are required before design."""
    try:
        project_dir = _resolve_proj(ctx, project, projects_dir)
        payload = _set_ui_approval(project_dir, status="pending", note=note)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@ui_app.command("approve")
def ui_approve(
    ctx: typer.Context,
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
    try:
        if not group.strip() or not decision.strip():
            raise StateError("--group and --decision are required.")
        project_dir = _resolve_proj(ctx, project, projects_dir)
        state = load_state(project_dir)
        existing = state.get("ui_approval") if isinstance(state.get("ui_approval"), dict) else {}
        decisions = list(existing.get("decisions") or []) if isinstance(existing, dict) else []
        decisions = [d for d in decisions if isinstance(d, dict) and d.get("group") != group.strip()]
        decisions.append({"group": group.strip(), "decision": decision.strip()})
        payload = _set_ui_approval(project_dir, status="approved", decisions=decisions)
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
