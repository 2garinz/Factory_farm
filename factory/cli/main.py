"""Typer CLI entrypoint for Factory Farm SDD multi-agent factory."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Annotated, Optional

import typer

from factory import __version__
from factory.cli.board_server import serve_board
from factory.cli.board_sync import export_board_snapshot, sync_board, watch_board
from factory.cli.launcher import list_projects, serve_factory
from factory.cli.git_ops import (
    commit_task_worktree,
    create_task_worktree,
    ensure_project_git_repo,
    list_worktrees,
    merge_task,
    publish_project_github,
)
from factory.cli.linters import lint_spec, lint_tasks
from factory.cli.models import FactoryError, StateError
from factory.cli.repo_config import require_human_repo_action
from factory.cli.orca_client import (
    dispatch_task,
    orca_ask,
    orca_reply,
    orca_send,
    orca_worker_read,
    plan_to_orca,
)
from factory.cli.reporting import compute_metrics, generate_report
from factory.cli.specs_and_reviews import (
    pick_reviewer,
    pick_reviewer_for_task,
    render_worker_spec,
    summarize_vendor_pool,
)
from factory.cli.state import (
    append_event,
    init_project,
    load_state,
    project_tmp,
    resolve_project_dir,
    resolve_projects_dir,
    transition_stage,
    update_gate,
    upsert_card,
    validate_project_slug,
)
from factory.cli.traceability import build_traceability, strict_trace_failures
from factory.cli.ui_commands import ui_app


app = typer.Typer(
    help="Factory Farm SDD CLI. Run `factory start` for the project hub UI.",
    no_args_is_help=True,
)
card_app = typer.Typer(help="Manage Kanban cards in state.json", no_args_is_help=True)
lint_app = typer.Typer(help="Lint SDD specifications and task plans", no_args_is_help=True)
board_app = typer.Typer(help="Sync, export, and serve the Kanban board", no_args_is_help=True)
orca_app = typer.Typer(help="Orca messaging and worker transcript wrappers", no_args_is_help=True)
worktree_app = typer.Typer(help="Manage isolated git worktrees for tasks", no_args_is_help=True)

app.add_typer(card_app, name="card")
app.add_typer(lint_app, name="lint")
app.add_typer(board_app, name="board")
app.add_typer(orca_app, name="orca")
app.add_typer(worktree_app, name="worktree")
app.add_typer(ui_app, name="ui")

ProjectsDirOpt = Annotated[
    Optional[Path],
    typer.Option(
        "--projects-dir",
        help="Override the configured product repository directory.",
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


@app.command("start")
def start_cmd(
    ctx: typer.Context,
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address."),
    port: int = typer.Option(8765, "--port", help="TCP port."),
    live: bool = typer.Option(
        False,
        "--live",
        help="Pull Orca task/worker updates while serving boards.",
    ),
    no_browser: bool = typer.Option(False, "--no-browser", help="Do not open the browser."),
    no_remote: bool = typer.Option(
        False,
        "--no-remote",
        help="Default new projects to local git only (skip GitHub).",
    ),
    board_ui_dir: Optional[Path] = typer.Option(
        None, "--board-ui-dir", help="Custom factory/board UI assets directory."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Launch Factory Farm hub: pick or create a project, then open its Kanban board."""
    try:
        if no_remote:
            require_human_repo_action()
        serve_factory(
            projects_dir=_ctx_projects_dir(ctx, projects_dir),
            host=host,
            port=port,
            live_orca=live,
            open_browser=not no_browser,
            no_remote=no_remote,
            board_ui_dir=board_ui_dir,
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def version() -> None:
    """Print factory CLI version."""
    typer.echo(__version__)


@app.command()
def init(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="New project slug chosen by the operator."),
    title: Optional[str] = typer.Option(None, "--title", help="Human-readable project title."),
    autonomy: Optional[str] = typer.Option(
        None, "--autonomy", help="Autonomy mode: gated or autonomous."
    ),
    force: bool = typer.Option(False, "--force", help="Reinitialize an existing project."),
    no_remote: bool = typer.Option(
        False,
        "--no-remote",
        help="Skip GitHub repo create/push (local git only). Also honored via FACTORY_SKIP_GITHUB=1.",
    ),
    private: Optional[bool] = typer.Option(
        None, "--private/--public", help="Override the configured GitHub visibility."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Create a new product repository. Use resume to open an existing project."""
    try:
        base_dir = resolve_projects_dir(_ctx_projects_dir(ctx, projects_dir))
        proj_path = init_project(
            project,
            projects_dir=base_dir,
            title=title,
            autonomy=autonomy,
            force=force,
            create_remote=not no_remote,
            private=private,
        )
        typer.echo(f"Initialized project '{project}' at {proj_path}")
        git_dir = proj_path / ".git"
        if git_dir.exists():
            typer.echo(f"Product git repository: {proj_path}")
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


def _existing_project(
    ctx: typer.Context, project: str | None, projects_dir: Path | None
) -> Path:
    if not project or project.strip().lower() in {"<slug>", "<project>", "slug"}:
        root = resolve_projects_dir(_ctx_projects_dir(ctx, projects_dir))
        choices = [p["slug"] for p in list_projects(root) if p["has_sdd"]]
        raise StateError(
            "Ask the operator to select a project in Factory Hub. "
            f"Available projects: {', '.join(choices) or 'none'}."
        )
    slug = validate_project_slug(project)
    directory = _resolve_proj(ctx, slug, projects_dir).resolve()
    state = load_state(directory)
    if directory.name != slug or state.get("project") != slug:
        raise StateError(f"Project identity mismatch for '{slug}' at {directory}.")
    return directory


@app.command()
def resume(
    ctx: typer.Context,
    project: Optional[str] = typer.Argument(None, help="Existing project slug."),
    live: bool = typer.Option(False, "--live", help="Also verify the active Orca session."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Inspect an existing project and its live run without starting or changing it."""
    from factory.cli.orca_client import check_local_run, check_orca_run

    try:
        directory = _existing_project(ctx, project, projects_dir)
        run_id = check_orca_run(directory) if live else check_local_run(directory, live=True)
        state = load_state(directory)
        typer.echo(json.dumps({
            "project": state["project"],
            "project_dir": directory.as_posix(),
            "current_stage": state.get("current_stage"),
            "orca_run_id": run_id,
        }, ensure_ascii=False, indent=2))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command("run")
def run_project(
    ctx: typer.Context,
    project: Optional[str] = typer.Argument(None, help="Existing project slug."),
    live: bool = typer.Option(False, "--live/--dry-run", help="Use live Orca or local simulation."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Create or reuse a project-bound Orca run before Intake."""
    from factory.cli.orca_client import ensure_orca_run

    try:
        directory = _existing_project(ctx, project, projects_dir)
        run_id = ensure_orca_run(directory, live=live)
        typer.echo(json.dumps({"project": directory.name, "orca_run_id": run_id, "live": live}))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


repo_app = typer.Typer(help="Product git repository helpers", no_args_is_help=True)
app.add_typer(repo_app, name="repo")


@repo_app.command("ensure")
def repo_ensure(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    no_remote: bool = typer.Option(False, "--no-remote", help="Local git only; skip GitHub."),
    private: Optional[bool] = typer.Option(
        None, "--private/--public", help="Override the configured GitHub visibility."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Ensure projects/<slug> is its own git repo (migrate legacy nested folders)."""
    try:
        require_human_repo_action()
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        info = ensure_project_git_repo(
            proj_dir,
            create_remote=not no_remote,
            private=private,
        )
        typer.echo(json.dumps(info, ensure_ascii=False, indent=2))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@repo_app.command("publish")
def repo_publish(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    private: Optional[bool] = typer.Option(
        None, "--private/--public", help="Override the configured GitHub visibility."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Create/push the GitHub remote for an existing product repository."""
    try:
        require_human_repo_action()
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        info = publish_project_github(proj_dir, private=private)
        typer.echo(json.dumps(info, ensure_ascii=False, indent=2))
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
    tag: Optional[str] = typer.Option(
        None, "--tag", help="Release git tag to create upon G3 approval (e.g. v0.1.0)."
    ),
    force_tag: bool = typer.Option(
        False, "--force-tag", help="Force-update an existing git release tag on G3 approval."
    ),
    live: bool = typer.Option(False, "--live", help="Sync gate with live Orca CLI."),
    local: bool = typer.Option(
        False,
        "--local",
        help="Force local gate resolution even when orca_run_id is set (escape hatch).",
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Create, approve, or reject a human decision gate (G1, G2, G3)."""
    try:
        if live and local:
            typer.echo("Error: Specify at most one of --live or --local.", err=True)
            raise typer.Exit(code=1)
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        state = update_gate(
            proj_dir,
            gate_id,
            approve=approve,
            reject=reject,
            create=create,
            task_id=task_id,
            note=note,
            tag=tag,
            force_tag=force_tag,
            live=live,
            local=local,
        )
        g = state["gates"][gate_id.strip().upper()]
        extra = f", release_tag={g['release_tag']}" if g.get("release_tag") else ""
        typer.echo(f"Gate {g['id']}: status={g['status']}{extra}")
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
        load_state(proj_dir)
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
    run_id: Optional[str] = typer.Option(None, "--run", help="Expected project run ID."),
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
        summary = plan_to_orca(proj_dir, live=live, run_id=run_id)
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
    out: Optional[Path] = typer.Option(None, "--out", help="Output path within the product repository."),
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


@app.command("vendors")
def vendors_cmd(
    ctx: typer.Context,
    probe: bool = typer.Option(
        True,
        "--probe/--no-probe",
        help="Show confirmed Orca accounts. Use --no-probe for offline configuration only.",
    ),
    project: Optional[str] = typer.Option(
        None,
        "--project",
        help="Optional project slug or path to include runtime degraded_vendors from state.json.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print machine-readable JSON."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Show available_vendors pool, developer rotation, and resolved role agents."""
    try:
        excluded: list[str] = []
        if project is not None:
            proj_dir = _resolve_proj(ctx, project, projects_dir)
            state = load_state(proj_dir)
            excluded = [
                v.strip().lower()
                for v in (state.get("degraded_vendors") or [])
                if isinstance(v, str) and v.strip()
            ]
        summary = summarize_vendor_pool(
            probe=probe, excluded=excluded, stage_vendors=state.get("stage_vendors") if project else None
        )
        if as_json:
            typer.echo(json.dumps(summary, indent=2, ensure_ascii=False))
            return

        if summary.get("probed"):
            typer.echo("probe: live (orca account list)")
        elif probe and summary.get("probe_error"):
            typer.echo(f"probe: failed ({summary['probe_error']}). No verified accounts.")
        else:
            typer.echo("probe: static (YAML)")

        typer.echo(
            "available_vendors (priority): "
            + (", ".join(summary["available_vendors"]) or "(none)")
        )
        typer.echo(
            "developer_rotation: "
            + (", ".join(summary["developer_rotation"]) or "(none)")
        )

        probe_vendors = summary.get("probe_vendors") or {}
        unavailable_lines: list[str] = []
        for vendor_name, info in probe_vendors.items():
            if isinstance(info, dict) and not info.get("available", True):
                status = info.get("status") or "unavailable"
                reason = info.get("reason")
                detail = f"{status} ({reason})" if reason else status
                unavailable_lines.append(f"  {vendor_name}: {detail}")
        if unavailable_lines:
            typer.echo("unavailable_vendors (from probe):")
            for line in unavailable_lines:
                typer.echo(line)

        if summary.get("excluded_vendors"):
            typer.echo(
                "excluded_vendors (degraded): " + ", ".join(summary["excluded_vendors"])
            )

        typer.echo("cross_review_map:")
        if summary["cross_review_map"]:
            for author, reviewer in summary["cross_review_map"].items():
                typer.echo(f"  {author} -> {reviewer}")
        else:
            typer.echo("  (unavailable: requires at least 2 working vendors)")

        typer.echo("roles:")
        for role, agent in summary["roles"].items():
            typer.echo(f"  {role}: {agent}")

        for warn in summary.get("warnings") or []:
            typer.echo(f"WARNING: {warn}", err=True)
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command("pick-reviewer")
def pick_reviewer_cmd(
    ctx: typer.Context,
    project: Optional[str] = typer.Argument(None, help="Optional project slug or path."),
    author: Optional[str] = typer.Option(None, "--author", help="Author vendor."),
    live: bool = typer.Option(False, "--live", help="Only consider verified Orca accounts."),
    task: Optional[str] = typer.Option(None, "--task", help="Task ID."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Select a cross-vendor reviewer guaranteed to differ from the author vendor."""
    try:
        if task is not None:
            if not project:
                raise FactoryError("Project argument is required when --task is specified.")
            proj_dir = _resolve_proj(ctx, project, projects_dir)
            reviewer = pick_reviewer_for_task(proj_dir, task_id=task, author_vendor=author, probe=live)
        elif author is not None:
            reviewer = pick_reviewer(author, probe=live)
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
    run_id: Optional[str] = typer.Option(None, "--run", help="Expected project run ID."),
    task: Optional[str] = typer.Option(None, "--task", help="Required for developers and code reviewers. Omit for stage workers."),
    agent: Optional[str] = typer.Option(None, "--agent", help="Preferred provider, with automatic fallback."),
    role: str = typer.Option("developer", "--role", help="Worker role."),
    worktree: Optional[str] = typer.Option(
        None,
        "--worktree",
        help="Developers use the product task worktree. Reviewers use the product root.",
    ),
    max_parallel: Optional[int] = typer.Option(
        None, "--max-parallel", help="Override max_parallel_workers concurrency limit."
    ),
    retry_of: Optional[str] = typer.Option(
        None, "--retry-of", help="Failed dispatch ID to retry."
    ),
    live: bool = typer.Option(False, "--live", help="Dispatch via live Orca CLI."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Use deterministic DryRunOrcaClient."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Render a spec and start an Orca worker for a task or stage."""
    if live and dry_run:
        typer.echo("Error: Specify at most one of --live or --dry-run.", err=True)
        raise typer.Exit(code=1)
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        res = dispatch_task(
            proj_dir,
            run_id=run_id,
            task_id=task,
            agent=agent,
            role=role,
            worktree=worktree,
            live=live,
            max_parallel=max_parallel,
            retry_of=retry_of,
        )
        typer.echo(
            f"Dispatched {res['task_id'] or role} -> vendor={res['vendor']}, dispatch={res['dispatch_id']}"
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
        load_state(proj_dir)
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
    watch: bool = typer.Option(False, "--watch", help="Continuously sync board.json."),
    interval: float = typer.Option(2.0, "--interval", help="Polling interval in seconds for --watch."),
    max_iterations: Optional[int] = typer.Option(
        None, "--max-iterations", help="Maximum sync iterations when --watch is enabled."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Synchronize state.json, events.jsonl, and traceability into .sdd/board.json."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        if watch:
            def _on_sync(board: dict, iteration: int) -> None:
                m = board["metrics"]
                typer.echo(
                    f"[{iteration}] Synced board.json for '{board['project']}': "
                    f"stage={board['current_stage']}, cards={m['total_cards']}, done={m['done_cards']}"
                )

            watch_board(
                proj_dir,
                live_orca=live,
                interval=interval,
                max_iterations=max_iterations,
                on_sync=_on_sync,
            )
            return

        board = sync_board(proj_dir, live_orca=live)
        m = board["metrics"]
        typer.echo(
            f"Synced board.json for '{board['project']}': "
            f"stage={board['current_stage']}, cards={m['total_cards']}, done={m['done_cards']}"
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


def _write_cli_temp_body(project_dir: Path, body: str) -> Path:
    """Write CLI --body text to a temporary UTF-8 file so Orca always receives --body-file."""
    load_state(project_dir)
    fd, tmp_name = tempfile.mkstemp(dir=project_tmp(project_dir), prefix="orca-body-", suffix=".md")
    tmp_path = Path(tmp_name)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(body)
    return tmp_path


@orca_app.command("send")
def orca_send_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    to: str = typer.Option(..., "--to", help="Target recipient (dispatch:<id>, run:<id>, @group, ...)."),
    body: Optional[str] = typer.Option(None, "--body", help="Message body text."),
    body_file: Optional[Path] = typer.Option(None, "--body-file", help="Path to UTF-8 message body file."),
    subject: Optional[str] = typer.Option(None, "--subject", help="Message subject."),
    msg_type: str = typer.Option("status", "--type", help="Orca message type."),
    task_id: Optional[str] = typer.Option(None, "--task-id", help="Orca/task ID metadata."),
    dispatch_id: Optional[str] = typer.Option(None, "--dispatch-id", help="Dispatch ID metadata."),
    card_id: Optional[str] = typer.Option(None, "--card-id", help="Card ID for event log."),
    live: bool = typer.Option(False, "--live", help="Send via live Orca CLI."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Record in .sdd/orca-mock.json."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Send an Orca message via --body-file and record event."""
    if live and dry_run:
        typer.echo("Error: Specify at most one of --live or --dry-run.", err=True)
        raise typer.Exit(code=1)
    if (body is None and body_file is None) or (body is not None and body_file is not None):
        typer.echo("Error: Specify exactly one of --body or --body-file.", err=True)
        raise typer.Exit(code=1)
    temp_file: Optional[Path] = None
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        resolved_file = body_file
        if body is not None:
            temp_file = _write_cli_temp_body(proj_dir, body)
            resolved_file = temp_file
        res = orca_send(
            proj_dir,
            to=to,
            body_file=resolved_file,
            subject=subject,
            msg_type=msg_type,
            task_id=task_id,
            dispatch_id=dispatch_id,
            card_id=card_id,
            live=live,
        )
        typer.echo(json.dumps(res, indent=2, ensure_ascii=False))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        if temp_file is not None and temp_file.exists():
            temp_file.unlink(missing_ok=True)


@orca_app.command("ask")
def orca_ask_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    question: str = typer.Option(..., "--question", help="Question to send."),
    to: Optional[str] = typer.Option(None, "--to", help="Optional target recipient."),
    options: Optional[list[str]] = typer.Option(None, "--options", help="Optional answer options."),
    card_id: Optional[str] = typer.Option(None, "--card-id", help="Card ID for event log."),
    live: bool = typer.Option(False, "--live", help="Ask via live Orca CLI."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Record in .sdd/orca-mock.json."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Ask a question via Orca and record event."""
    if live and dry_run:
        typer.echo("Error: Specify at most one of --live or --dry-run.", err=True)
        raise typer.Exit(code=1)
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        res = orca_ask(
            proj_dir,
            question=question,
            to=to,
            options=_split_csv_flags(options),
            card_id=card_id,
            live=live,
        )
        typer.echo(json.dumps(res, indent=2, ensure_ascii=False))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@orca_app.command("reply")
def orca_reply_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    message_id: str = typer.Option(..., "--id", help="Message ID to reply to."),
    body: Optional[str] = typer.Option(None, "--body", help="Reply body text."),
    body_file: Optional[Path] = typer.Option(None, "--body-file", help="Path to UTF-8 reply body file."),
    card_id: Optional[str] = typer.Option(None, "--card-id", help="Card ID for event log."),
    live: bool = typer.Option(False, "--live", help="Reply via live Orca CLI."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Record in .sdd/orca-mock.json."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Reply to an Orca message via --body-file and record event."""
    if live and dry_run:
        typer.echo("Error: Specify at most one of --live or --dry-run.", err=True)
        raise typer.Exit(code=1)
    if (body is None and body_file is None) or (body is not None and body_file is not None):
        typer.echo("Error: Specify exactly one of --body or --body-file.", err=True)
        raise typer.Exit(code=1)
    temp_file: Optional[Path] = None
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        resolved_file = body_file
        if body is not None:
            temp_file = _write_cli_temp_body(proj_dir, body)
            resolved_file = temp_file
        res = orca_reply(
            proj_dir,
            message_id=message_id,
            body_file=resolved_file,
            card_id=card_id,
            live=live,
        )
        typer.echo(json.dumps(res, indent=2, ensure_ascii=False))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        if temp_file is not None and temp_file.exists():
            temp_file.unlink(missing_ok=True)


@orca_app.command("worker-read")
def orca_worker_read_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    dispatch_id: str = typer.Option(..., "--dispatch", help="Worker dispatch ID."),
    source: str = typer.Option("auto", "--source", help="Output source: auto, transcript, or terminal."),
    cursor: Optional[str] = typer.Option(None, "--cursor", help="Pagination cursor."),
    limit: Optional[int] = typer.Option(None, "--limit", help="Maximum rows."),
    card_id: Optional[str] = typer.Option(None, "--card-id", help="Card ID for event log."),
    live: bool = typer.Option(False, "--live", help="Read via live Orca CLI."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Read from .sdd/orca-mock.json."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Read bounded transcript/output from an Orca worker and record event."""
    if live and dry_run:
        typer.echo("Error: Specify at most one of --live or --dry-run.", err=True)
        raise typer.Exit(code=1)
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        res = orca_worker_read(
            proj_dir,
            dispatch_id=dispatch_id,
            source=source,
            cursor=cursor,
            limit=limit,
            card_id=card_id,
            live=live,
        )
        typer.echo(json.dumps(res, indent=2, ensure_ascii=False))
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@worktree_app.command("create")
def worktree_create_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    task_id: str = typer.Argument(..., help="Task ID."),
    base: str = typer.Option("main", "--base", help="Base git ref/branch."),
    branch: Optional[str] = typer.Option(None, "--branch", help="Custom branch name."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Create an isolated git worktree for a task."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        res = create_task_worktree(proj_dir, task_id, base=base, branch=branch)
        typer.echo(
            f"Created worktree for {res['task_id']}: branch={res['branch']}, path={res['worktree_path']}"
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@worktree_app.command("commit")
def worktree_commit_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    task_id: str = typer.Argument(..., help="Task ID."),
    summary: str = typer.Option(..., "--summary", help="Commit summary."),
    commit_type: str = typer.Option("feat", "--type", help="Commit type: feat or fix."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Validate changed files against task owns globs and commit in the task worktree."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        res = commit_task_worktree(
            proj_dir, task_id, summary=summary, commit_type=commit_type
        )
        typer.echo(
            f"Committed {res['task_id']} ({res['commit_sha'][:7]}) by {res['author_vendor']}"
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@worktree_app.command("list")
def worktree_list_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """List git worktrees for the project's repository."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        items = list_worktrees(proj_dir)
        if as_json:
            typer.echo(json.dumps(items, indent=2, ensure_ascii=False))
        else:
            for item in items:
                card_tag = f" card={item['card_id']}" if item.get("card_id") else ""
                branch_tag = item.get("branch") or ("detached" if item.get("detached") else "-")
                typer.echo(f"{item['path']} [{branch_tag}]{card_tag}")
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command("merge")
def merge_cmd(
    ctx: typer.Context,
    project: str = typer.Argument(..., help="Project slug or path."),
    task_id: str = typer.Argument(..., help="Task ID to merge."),
    target: str = typer.Option("main", "--target", help="Target branch to merge into."),
    cleanup: bool = typer.Option(
        True, "--cleanup/--no-cleanup", help="Remove worktree and branch after merge."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Verify cross-vendor approval and merge a task branch with --no-ff."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        res = merge_task(proj_dir, task_id, target=target, cleanup=cleanup)
        typer.echo(
            f"Merged {res['task_id']} ({res['branch']} -> {res['target']}, {res['merged_commit'][:7]})"
        )
        if res.get("cleanup_note"):
            typer.echo(f"Worktree retained: {res['cleanup_note']}", err=True)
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
    live: bool = typer.Option(
        False,
        "--live",
        help="Pull task/worker updates from live Orca inside serve (no separate sync --watch).",
    ),
    board_ui_dir: Optional[Path] = typer.Option(
        None, "--board-ui-dir", help="Custom factory/board UI assets directory."
    ),
    projects_dir: ProjectsDirOpt = None,
) -> None:
    """Serve Kanban UI, /api/board, /api/artifact, and /api/stream SSE locally."""
    try:
        proj_dir = _resolve_proj(ctx, project, projects_dir)
        live_note = " (live Orca)" if live else ""
        typer.echo(
            f"Serving Factory Board for '{proj_dir.name}' at http://{host}:{port}/{live_note}"
        )
        serve_board(
            proj_dir,
            host=host,
            port=port,
            board_ui_dir=board_ui_dir,
            live_orca=live,
        )
    except FactoryError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


if __name__ == "__main__":
    app()
