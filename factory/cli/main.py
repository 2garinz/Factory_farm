"""Typer CLI entrypoint for Factory Farm SDD multi-agent factory."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Optional

import typer

from factory import __version__
from factory.cli.board_server import serve_board
from factory.cli.board_sync import export_board_snapshot, sync_board
from factory.cli.linters import lint_spec, lint_tasks
from factory.cli.models import FactoryError
from factory.cli.orca_client import dispatch_task, plan_to_orca
from factory.cli.reporting import compute_metrics, generate_report
from factory.cli.specs_and_reviews import (
    pick_reviewer,
    pick_reviewer_for_task,
    render_worker_spec,
)
from factory.cli.state import (
    append_event,
    init_project,
    resolve_project_dir,
    resolve_projects_dir,
    transition_stage,
    update_gate,
    upsert_card,
)
from factory.cli.traceability import build_traceability, strict_trace_failures


app = typer.Typer(help="Factory Farm SDD CLI", no_args_is_help=True)
card_app = typer.Typer(help="Manage Kanban cards in state.json", no_args_is_help=True)
lint_app = typer.Typer(help="Lint SDD specifications and task plans", no_args_is_help=True)
board_app = typer.Typer(help="Sync, export, and serve the Kanban board", no_args_is_help=True)

app.add_typer(card_app, name="card")
app.add_typer(lint_app, name="lint")
app.add_typer(board_app, name="board")

ProjectsDirOpt = Annotated[
    Optional[Path],
    typer.Option(
        "--projects-dir",
        envvar="FACTORY_PROJECTS_DIR",
        help="Base directory containing SDD projects (default: ./projects).",
    ),
]


def _ctx_projects_dir(ctx: typer.Context, cmd_projects_dir: Optional[Path]) -> Optional[Path]:
    if cmd_projects_dir is not None:
        return cmd_projects_dir
    if isinstance(ctx.obj, dict):
        return ctx.obj.get("projects_dir")
    return None


def _resolve_proj(
    ctx: typer.Context, project: str, cmd_projects_dir: Optional[Path]
) -> Path:
    return resolve_project_dir(project, _ctx_projects_dir(ctx, cmd_projects_dir))


def _split_csv_flags(values: Optional[list[str]]) -> Optional[list[str]]:
    if values is None:
        return None
    items: list[str] = []
    for raw in values:
        for part in raw.split(","):
            cleaned = part.strip()
            if cleaned:
                items.append(cleaned)
    return items


@app.callback()
def main_callback(
    ctx: typer.Context,
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Global options for Factory Farm CLI."""
    ctx.ensure_object(dict)
    ctx.obj["projects_dir"] = projects_dir


@app.command()
def version() -> None:
    """Print factory CLI version."""
    typer.echo(__version__)


@app.command()
def init(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug (e.g. coffee-memory)."),
    title: Optional[str] = typer.Option(None, "--title", help="Human-readable project title."),
    autonomy: Optional[str] = typer.Option(
        None, "--autonomy", help="Autonomy mode: gated or autonomous."
    ),
    force: bool = typer.Option(False, "--force", help="Reinitialize an existing project."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Initialize a new SDD project directory under --projects-dir."""
    try:
        base_dir = resolve_projects_dir(_ctx_projects_dir(ctx, projects_dir))
        proj_path = init_project(
            project,
            projects_dir=base_dir,
            title=title,
            autonomy=autonomy,
            force=force,
        )
        typer.echo(f"Initialized project '{project}' at {proj_path}")
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def stage(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    stage_id: str = typer.Argument(..., help="Stage ID (intake..report)."),
    start: bool = typer.Option(False, "--start", help="Start the specified stage."),
    done: bool = typer.Option(False, "--done", help="Mark the specified stage as done."),
    loop_to: Optional[str] = typer.Option(
        None, "--loop-to", help="Loop back to an allowed earlier stage."
    ),
    artifact: Optional[str] = typer.Option(
        None, "--artifact", help="Primary artifact path relative to .sdd/."
    ),
    note: Optional[str] = typer.Option(None, "--note", help="Event note for transition."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Transition the SDD stage state machine."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        state = transition_stage(
            proj_dir,
            stage_id,
            start=start,
            done=done,
            loop_to=loop_to,
            artifact=artifact,
            note=note,
        )
        typer.echo(
            f"Stage state: current_stage={state['current_stage']}, "
            f"{stage_id}={state['stages'][stage_id]['status']}"
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def gate(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    gate_id: str = typer.Argument(..., help="Gate ID: G1, G2, or G3."),
    approve: bool = typer.Option(False, "--approve", help="Approve the gate."),
    reject: bool = typer.Option(False, "--reject", help="Reject the gate."),
    create: bool = typer.Option(False, "--create", help="Create/open the gate."),
    task_id: Optional[str] = typer.Option(None, "--task-id", help="Associated task ID."),
    note: Optional[str] = typer.Option(None, "--note", help="Gate question or resolution note."),
    live: bool = typer.Option(False, "--live", help="Sync gate with live Orca CLI."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Create, approve, or reject a human decision gate (G1, G2, G3)."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        state = update_gate(
            proj_dir,
            gate_id,
            approve=approve,
            reject=reject,
            create=create,
            task_id=task_id,
            note=note,
            live=live,
        )
        g = state["gates"][gate_id.strip().upper()]
        typer.echo(f"Gate {g['id']}: status={g['status']}")
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def event(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    action: str = typer.Option(..., "--action", help="Event action name."),
    message: str = typer.Option(..., "--message", help="Human-readable event message."),
    stage_id: Optional[str] = typer.Option(None, "--stage", help="Stage ID override."),
    card_id: Optional[str] = typer.Option(None, "--card-id", help="Related card ID."),
    role: Optional[str] = typer.Option(None, "--role", help="Agent role."),
    vendor: Optional[str] = typer.Option(None, "--vendor", help="Agent vendor."),
    artifact: Optional[str] = typer.Option(None, "--artifact", help="Related artifact path."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Append an event entry to .sdd/events.jsonl."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        ev = append_event(
            proj_dir,
            action=action,
            message=message,
            stage=stage_id,
            card_id=card_id,
            role=role,
            vendor=vendor,
            artifact=artifact,
        )
        typer.echo(f"Logged event [{ev['action']}]: {ev['message']}")
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


def _card_cmd(
    ctx: typer.Context,
    project: str,
    card_id: str,
    *,
    create_only: bool,
    update_only: bool,
    column: Optional[str],
    card_type: Optional[str],
    title: Optional[str],
    parent: Optional[str],
    author_vendor: Optional[str],
    reviewer_vendor: Optional[str],
    review_round: Optional[int],
    verdict: Optional[str],
    subtask: Optional[list[str]],
    artifact: Optional[list[str]],
    agent_role: Optional[str],
    agent_vendor: Optional[str],
    reqs: Optional[list[str]],
    acs: Optional[list[str]],
    projects_dir: Optional[Path],
) -> None:
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        card = upsert_card(
            proj_dir,
            card_id,
            create_only=create_only,
            update_only=update_only,
            column=column,
            card_type=card_type,
            title=title,
            parent=parent,
            author_vendor=author_vendor,
            reviewer_vendor=reviewer_vendor,
            review_round=review_round,
            verdict=verdict,
            subtasks=subtask,
            artifacts=artifact,
            agent_role=agent_role,
            agent_vendor=agent_vendor,
            reqs=_split_csv_flags(reqs),
            acs=_split_csv_flags(acs),
        )
        typer.echo(f"Card {card['id']}: column={card['column']}, type={card['type']}")
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@card_app.command("add")
def card_add(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    card_id: str = typer.Argument(..., help="Card ID (e.g. BUG-001, T-001)."),
    column: Optional[str] = typer.Option(None, "--column", help="Kanban column."),
    card_type: Optional[str] = typer.Option("task", "--type", help="Card type."),
    title: Optional[str] = typer.Option(None, "--title", help="Card title."),
    parent: Optional[str] = typer.Option(None, "--parent", help="Parent epic/card ID."),
    author_vendor: Optional[str] = typer.Option(None, "--author-vendor", help="Author vendor."),
    reviewer_vendor: Optional[str] = typer.Option(None, "--reviewer-vendor", help="Reviewer vendor."),
    review_round: Optional[int] = typer.Option(None, "--review-round", help="Review round number."),
    verdict: Optional[str] = typer.Option(None, "--verdict", help="Review verdict."),
    subtask: Optional[list[str]] = typer.Option(None, "--subtask", help="Subtask status (<id>=<status>)."),
    artifact: Optional[list[str]] = typer.Option(None, "--artifact", help="Artifact path relative to .sdd/."),
    agent_role: Optional[str] = typer.Option(None, "--agent-role", help="Active agent role."),
    agent_vendor: Optional[str] = typer.Option(None, "--agent-vendor", help="Active agent vendor."),
    reqs: Optional[list[str]] = typer.Option(None, "--reqs", help="Linked REQ IDs."),
    acs: Optional[list[str]] = typer.Option(None, "--acs", help="Linked AC IDs."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Create a new card in state.json."""
    _card_cmd(
        ctx,
        project,
        card_id,
        create_only=True,
        update_only=False,
        column=column,
        card_type=card_type,
        title=title,
        parent=parent,
        author_vendor=author_vendor,
        reviewer_vendor=reviewer_vendor,
        review_round=review_round,
        verdict=verdict,
        subtask=subtask,
        artifact=artifact,
        agent_role=agent_role,
        agent_vendor=agent_vendor,
        reqs=reqs,
        acs=acs,
        projects_dir=projects_dir,
    )


@card_app.command("update")
def card_update(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    card_id: str = typer.Argument(..., help="Existing card ID."),
    column: Optional[str] = typer.Option(None, "--column", help="Kanban column."),
    card_type: Optional[str] = typer.Option(None, "--type", help="Card type."),
    title: Optional[str] = typer.Option(None, "--title", help="Card title."),
    parent: Optional[str] = typer.Option(None, "--parent", help="Parent epic/card ID."),
    author_vendor: Optional[str] = typer.Option(None, "--author-vendor", help="Author vendor."),
    reviewer_vendor: Optional[str] = typer.Option(None, "--reviewer-vendor", help="Reviewer vendor."),
    review_round: Optional[int] = typer.Option(None, "--review-round", help="Review round number."),
    verdict: Optional[str] = typer.Option(None, "--verdict", help="Review verdict."),
    subtask: Optional[list[str]] = typer.Option(None, "--subtask", help="Subtask status (<id>=<status>)."),
    artifact: Optional[list[str]] = typer.Option(None, "--artifact", help="Artifact path relative to .sdd/."),
    agent_role: Optional[str] = typer.Option(None, "--agent-role", help="Active agent role."),
    agent_vendor: Optional[str] = typer.Option(None, "--agent-vendor", help="Active agent vendor."),
    reqs: Optional[list[str]] = typer.Option(None, "--reqs", help="Linked REQ IDs."),
    acs: Optional[list[str]] = typer.Option(None, "--acs", help="Linked AC IDs."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Update an existing card in state.json."""
    _card_cmd(
        ctx,
        project,
        card_id,
        create_only=False,
        update_only=True,
        column=column,
        card_type=card_type,
        title=title,
        parent=parent,
        author_vendor=author_vendor,
        reviewer_vendor=reviewer_vendor,
        review_round=review_round,
        verdict=verdict,
        subtask=subtask,
        artifact=artifact,
        agent_role=agent_role,
        agent_vendor=agent_vendor,
        reqs=reqs,
        acs=acs,
        projects_dir=projects_dir,
    )


def _print_lint_result(label: str, result_dict: dict, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(result_dict, indent=2, ensure_ascii=False))
        return
    status_str = "OK" if result_dict["ok"] else "FAILED"
    typer.echo(f"{label}: {status_str} (stats={json.dumps(result_dict['stats'], ensure_ascii=False)})")
    for err in result_dict["errors"]:
        typer.echo(f"  [ERROR] {err}", err=True)
    for warn in result_dict["warnings"]:
        typer.echo(f"  [WARN]  {warn}")


@lint_app.command("spec")
def lint_spec_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Validate .sdd/01-spec.md."""
    proj_dir = _resolve_proj(ctx, project, projects_dir)
    result = lint_spec(proj_dir)
    _print_lint_result("Spec lint", result.to_dict(), as_json)
    if not result.ok:
        raise typer.Exit(code=1)


@lint_app.command("tasks")
def lint_tasks_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Validate .sdd/04-tasks.yaml."""
    proj_dir = _resolve_proj(ctx, project, projects_dir)
    result = lint_tasks(proj_dir)
    _print_lint_result("Tasks lint", result.to_dict(), as_json)
    if not result.ok:
        raise typer.Exit(code=1)


@app.command("plan-to-orca")
def plan_to_orca_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    live: bool = typer.Option(False, "--live", help="Create Run and Tasks in live Orca."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Use deterministic .sdd/orca-mock.json."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Convert .sdd/04-tasks.yaml into an Orca Run and topological Task DAG."""
    if live and dry_run:
        typer.echo("Error: Specify at most one of --live or --dry-run.", err=True)
        raise typer.Exit(code=1)
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        summary = plan_to_orca(proj_dir, live=live)
        typer.echo(
            f"Synced plan to Orca (run={summary['run_id']}, created={summary['created_count']})"
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command("spec-file")
def spec_file_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    role: str = typer.Option(..., "--role", help="Worker role name."),
    task: Optional[str] = typer.Option(None, "--task", help="Task or Epic ID."),
    vendor: Optional[str] = typer.Option(None, "--vendor", help="Vendor override."),
    out: Optional[Path] = typer.Option(None, "--out", help="Output markdown path."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Render a self-contained worker spec file under .sdd/specs/."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        out_path = render_worker_spec(
            proj_dir, role=role, task_id=task, vendor=vendor, output_path=out
        )
        typer.echo(str(out_path))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command("pick-reviewer")
def pick_reviewer_cmd(
    ctx: typer.Context,
    project: Optional[str] = typer.Argument(None, help="Optional project slug or path."),
    author: Optional[str] = typer.Option(None, "--author", help="Author vendor."),
    task: Optional[str] = typer.Option(None, "--task", help="Task ID."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Select a cross-vendor reviewer guaranteed to differ from the author vendor."""
    try:
        if task is not None:
            if not project:
                raise FactoryError("Project argument is required when --task is specified.")
            proj_dir = _resolve_proj(ctx, project, projects_dir)
            reviewer = pick_reviewer_for_task(proj_dir, task_id=task, author_vendor=author)
        elif author is not None:
            reviewer = pick_reviewer(author)
        else:
            raise FactoryError("Provide either --author <vendor> or <project> --task <task_id>.")
        typer.echo(reviewer)
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def dispatch(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    task: str = typer.Option(..., "--task", help="Task ID to dispatch."),
    agent: Optional[str] = typer.Option(None, "--agent", help="Agent vendor override."),
    role: str = typer.Option("developer", "--role", help="Worker role."),
    worktree: Optional[str] = typer.Option("new-child", "--worktree", help="Orca worktree mode."),
    live: bool = typer.Option(False, "--live", help="Dispatch via live Orca CLI."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Use deterministic DryRunOrcaClient."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Render worker spec and start an Orca worker for a task."""
    if live and dry_run:
        typer.echo("Error: Specify at most one of --live or --dry-run.", err=True)
        raise typer.Exit(code=1)
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        res = dispatch_task(
            proj_dir,
            task_id=task,
            agent=agent,
            role=role,
            worktree=worktree,
            live=live,
        )
        typer.echo(
            f"Dispatched {res['task_id']} -> vendor={res['vendor']}, dispatch={res['dispatch_id']}"
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def trace(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    strict: bool = typer.Option(
        False, "--strict", help="Exit non-zero if any [MUST] REQ is not passed."
    ),
    as_json: bool = typer.Option(False, "--json", help="Emit full traceability JSON."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Build REQ -> AC -> Tasks -> Code -> Tests traceability matrix."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        matrix = build_traceability(proj_dir, strict=strict, write_output=True)
        if as_json:
            typer.echo(json.dumps(matrix, indent=2, ensure_ascii=False))
        else:
            s = matrix["summary"]
            typer.echo(
                f"Traceability: total={s['total_reqs']}, "
                f"must_passed={s['must_reqs_passed']}/{s['must_reqs_total']}, "
                f"passed={s['passed']}, failed={s['failed']}, "
                f"linked={s['linked']}, missing={s['missing']}"
            )
        if strict:
            failures = strict_trace_failures(matrix)
            if failures:
                for msg in failures:
                    typer.echo(f"  [STRICT FAIL] {msg}", err=True)
                raise typer.Exit(code=1)
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def metrics(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    as_json: bool = typer.Option(False, "--json", help="Emit metrics as JSON."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Compute and print project metrics."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        data = compute_metrics(proj_dir)
        if as_json:
            typer.echo(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            m = data["metrics"]
            typer.echo(
                f"Metrics for {data['project']}: stage={data['current_stage']}, "
                f"cards={m['done_cards']}/{m['total_cards']}, "
                f"must_reqs={m['must_reqs_passed']}/{m['must_reqs_total']}, "
                f"review_rounds={m['review_rounds_total']}, "
                f"bugs={m['bugs_found']}, gaps={m['gaps_found']}"
            )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def report(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    overwrite_md: bool = typer.Option(
        False, "--overwrite-md", help="Overwrite existing .sdd/reports/final-report.md."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Generate deterministic .sdd/reports/final-report.html and final-report.md."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        html_path, md_path = generate_report(
            proj_dir, write_md=True, overwrite_md=overwrite_md
        )
        typer.echo(f"Generated reports: html={html_path}, md={md_path}")
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@board_app.command("sync")
def board_sync_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    live: bool = typer.Option(False, "--live", help="Pull task/worker updates from live Orca."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Synchronize state.json, events.jsonl, and traceability into .sdd/board.json."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        board = sync_board(proj_dir, live_orca=live)
        m = board["metrics"]
        typer.echo(
            f"Synced board.json for '{board['project']}': "
            f"stage={board['current_stage']}, cards={m['total_cards']}, done={m['done_cards']}"
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@board_app.command("export")
def board_export_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    board_ui_dir: Optional[Path] = typer.Option(
        None, "--board-ui-dir", help="Custom factory/board UI assets directory."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Export standalone .sdd/board-snapshot.html with embedded board and artifacts."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        out_path = export_board_snapshot(proj_dir, board_ui_dir=board_ui_dir)
        typer.echo(f"Exported board snapshot: {out_path}")
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@board_app.command("serve")
def board_serve_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address."),
    port: int = typer.Option(8765, "--port", help="TCP port."),
    board_ui_dir: Optional[Path] = typer.Option(
        None, "--board-ui-dir", help="Custom factory/board UI assets directory."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Serve Kanban UI, /api/board, /api/artifact, and /api/stream SSE locally."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        typer.echo(f"Serving Factory Board for '{proj_dir.name}' at http://{host}:{port}/")
        serve_board(proj_dir, host=host, port=port, board_ui_dir=board_ui_dir)
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


if __name__ == "__main__":
    app()
