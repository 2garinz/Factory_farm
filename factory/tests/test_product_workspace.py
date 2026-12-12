import json
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from factory.cli.git_ops import _write_temp_message_file
from factory.cli.main import app
from factory.cli.models import StateError
from factory.cli.board_sync import export_board_snapshot
from factory.cli.orca_client import OrcaClient, dispatch_task, ensure_orca_run, orca_send, plan_to_orca
from factory.cli.reporting import generate_report
from factory.cli.specs_and_reviews import render_worker_spec
from factory.cli.state import _initial_state, load_state, read_events, resolve_project_dir, save_state


@pytest.fixture
def product(tmp_path, monkeypatch):
    root = tmp_path / "custom products" / "demo"
    state = _initial_state("demo", "Demo", "gated")
    state["cards"] = {"T-001": {"title": "Check workspace", "column": "ready"}}
    save_state(root, state)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FACTORY_PROJECTS_DIR", raising=False)
    return root


@pytest.mark.parametrize("old_binding", [False, True])
def test_legacy_run_migrates_verified_key_once(product, monkeypatch, old_binding):
    from factory.cli.orca_client import check_orca_run

    state = load_state(product)
    state["orca_run_id"] = "run_old"
    if old_binding:
        state["orca_run_binding"] = {"project": "demo", "run_id": "run_old", "key": None}
    save_state(product, state)
    client = OrcaClient()
    record = {"id": "run_old", "objective": "[Factory Farm project=demo] key=abcd Legacy"}
    show = Mock(return_value=record)
    monkeypatch.setattr(client, "run_show", show)
    assert check_orca_run(product, client=client) == "run_old"
    assert load_state(product) == state
    show.reset_mock()
    assert ensure_orca_run(product, live=True, client=client) == "run_old"
    show.assert_called_once_with("run_old")
    assert load_state(product)["orca_run_binding"]["key"] == "abcd"
    events = read_events(product)
    record["objective"] = "Updated title\n[Factory Farm project=demo] key=abcd"
    assert ensure_orca_run(product, live=True, client=client) == "run_old"
    assert read_events(product) == events
    for objective in ("edited", "[Factory Farm project=demo] key=ffff"):
        record["objective"] = objective
        with pytest.raises(StateError, match="binding key"):
            ensure_orca_run(product, live=True, client=client)


def test_legacy_run_checks_marker_before_binding(product, monkeypatch):
    state = load_state(product)
    state["orca_run_id"] = "run_old"
    save_state(product, state)
    client = OrcaClient()
    record = {"id": "run_old"}
    monkeypatch.setattr(client, "run_show", lambda _: record)
    for objective in ("[Factory Farm project=other] key=abc", "[Factory Farm project=demo] key=abc!",
                      "[Factory Farm project=demo", "[Factory Farm project=demo] [Factory Farm project=other]"):
        record["objective"] = objective
        with pytest.raises(StateError):
            ensure_orca_run(product, live=True, client=client)
        assert load_state(product) == state
    record["objective"] = "Original unmarked run"
    ensure_orca_run(product, live=True, client=client)
    assert load_state(product)["orca_run_binding"] == {"project": "demo", "run_id": "run_old"}


@pytest.mark.parametrize("variable", ["FACTORY_PROJECTS_DIR", "FACTORY_RUN_ROOTS"])
def test_run_collision_in_other_root(product, monkeypatch, variable):
    from factory.cli.orca_client import check_local_run

    root = product.parent.parent / "other products"
    for folder in (product, root / "second"):
        state = _initial_state(folder.name, "Example", "gated")
        state["orca_run_id"] = "run_dup"
        save_state(folder, state)
    monkeypatch.setenv(variable, str(root))
    with pytest.raises(StateError, match="already bound"):
        check_local_run(product)


def test_worktree_alias_requires_matching_branch(product, monkeypatch):
    from factory.cli import git_ops

    worktree = product / ".factory/worktrees/task"
    worktree.mkdir(parents=True)
    alias = Path("\\\\?\\" + str(worktree).upper()) if os.name == "nt" else worktree
    state = load_state(product)
    state["cards"]["T-001"].update(worktree_path=str(alias), branch="task")
    save_state(product, state)
    monkeypatch.setattr(git_ops, "resolve_repo_root", lambda directory: directory)
    entry = {"path": worktree.as_posix(), "branch": "wrong"}
    monkeypatch.setattr(git_ops, "list_worktrees", lambda _: [entry])
    with pytest.raises(StateError, match="Expected product worktree"):
        git_ops.ensure_task_worktree(product, "T-001")
    entry["branch"] = "task"
    assert git_ops.ensure_task_worktree(product, "T-001")["reused"]
    entry["path"] = str(alias)
    assert git_ops.ensure_task_worktree(product, "T-001")["reused"]


def test_hub_opens_legacy_cli_name(product):
    from factory.cli.launcher import LauncherRequestHandler

    handler = Mock()
    handler.server.project_dir.return_value = product
    handler.server.board_ui_dir = product
    LauncherRequestHandler._handle_project_get(handler, "/p/Coffee_App.v2/", "")
    handler.server.project_dir.assert_called_once_with("Coffee_App.v2")
    handler._serve_file.assert_called_once()
    LauncherRequestHandler._handle_project_get(handler, "/p/../", "")
    handler._send_json.assert_called_once()


def test_worker_spec_quotes_tooling_and_preserves_absolute_paths(product, monkeypatch):
    from factory.cli import specs_and_reviews

    tooling = product.parent / "Team's tools"
    roles = tooling / "factory/roles"
    roles.mkdir(parents=True)
    monkeypatch.setattr(specs_and_reviews, "PACKAGE_ROOT", roles.parent)
    template = f"{tooling.as_posix()}/factory/templates/example.md"
    (roles / "analyst.md").write_text(
        f"Run `uv run factory vendors` with `factory/templates/example.md` and `{template}`.",
        encoding="utf-8",
    )
    spec = render_worker_spec(product, "analyst").read_text(encoding="utf-8")
    assert "Team''s tools' factory vendors" in spec
    assert spec.count(f"`{template}`") == 2


def test_product_local_specs_and_dispatch(product, monkeypatch):
    monkeypatch.chdir(product / ".sdd")
    assert resolve_project_dir("demo") == product
    result = CliRunner().invoke(app, ["spec-file", "demo", "--role", "analyst", "--out", "docs/task.md"])
    assert result.exit_code == 0, result.stderr
    spec = (product / "docs/task.md").read_text(encoding="utf-8")
    assert "projects/<project>" not in spec
    assert product.as_posix() in spec
    assert not Path("docs/task.md").exists()
    with pytest.raises(StateError, match="Project state not found"):
        render_worker_spec(product.parent / "missing", "analyst")
    assert not (product.parent / "missing").exists()
    for path in (Path("../outside.md"), product.parent / "outside.md"):
        with pytest.raises(StateError, match="inside the product"):
            render_worker_spec(product, "analyst", output_path=path)
    ensure_orca_run(product)
    assert (product / ".factory/tmp/run-binding.sqlite").exists()
    assert not (product.parent / ".factory").exists()
    result = dispatch_task(product, "T-001", role="qa", agent="codex", worktree="current")
    mock = json.loads((product / ".sdd/orca-mock.json").read_text(encoding="utf-8"))
    assert mock["workers"][result["dispatch_id"]]["worktree"] == f"path:{product.as_posix()}"
    assert Path(result["spec_file"]).is_relative_to(product)


def test_temp_files_and_message_history_stay_in_product(product, monkeypatch):
    temp = _write_temp_message_file(product, "commit message")
    assert temp.parent == product / ".factory/tmp"
    temp.unlink()
    orca_send(product, to="coordinator", body="Handoff")
    event = read_events(product)[-1]
    assert event["artifact"].startswith("messages/")
    assert (product / ".sdd" / event["artifact"]).read_text(encoding="utf-8") == "Handoff"

    def check_transport(args, **kwargs):
        assert kwargs["cwd"] == product
        path = Path(args[args.index("--body-file") + 1])
        assert path.parent == product / ".factory/tmp"
        assert path.read_text(encoding="utf-8") == "Message"
        return subprocess.CompletedProcess(args, 0, '{"id":"msg"}', "")

    monkeypatch.setattr(subprocess, "run", check_transport)
    OrcaClient(binary="mock", project_dir=product).send_message(to="coordinator", body="Message")
    assert not list((product / ".factory/tmp").iterdir())


def test_plan_board_and_reports_from_unrelated_directory(product):
    sdd = product / ".sdd"
    (sdd / "04-tasks.yaml").write_text(
        "epics:\n  - id: E-001\n    tasks:\n      - id: T-002\n        title: Demo\n",
        encoding="utf-8",
    )
    relative = product.relative_to(Path.cwd())
    plan_to_orca(relative, probe=False)
    assert (sdd / "specs/E-001-planner.md").is_file()
    assert (sdd / "specs/T-002-developer.md").is_file()
    assert export_board_snapshot(relative) == sdd / "board-snapshot.html"
    assert (sdd / "board.json").is_file()
    for report in generate_report(relative):
        assert report.parent == sdd / "reports" and report.is_file()
    assert list(Path.cwd().iterdir()) == [product.parent]
    assert list(product.parent.iterdir()) == [product]


def test_messages_and_cli_output_from_pinned_workspace(product, monkeypatch):
    monkeypatch.setenv("FACTORY_PROJECT_DIR", str(product))
    runner = CliRunner()
    result = runner.invoke(app, ["orca", "send", "demo", "--to", "coordinator", "--body", "Ready"])
    assert result.exit_code == 0, result.stderr
    result = runner.invoke(app, ["orca", "ask", "demo", "--question", "Approve?"])
    assert result.exit_code == 0, result.stderr
    result = runner.invoke(app, [
        "orca", "reply", "demo", "--id", json.loads(result.stdout)["id"], "--body", "Yes",
    ])
    assert result.exit_code == 0, result.stderr
    artifacts = [product / ".sdd" / e["artifact"] for e in read_events(product)]
    assert [p.read_text(encoding="utf-8") for p in artifacts] == ["Ready", "Approve?", "Yes"]
    assert all(p.parent == product / ".sdd/messages" for p in artifacts)
    assert not list((product / ".factory/tmp").iterdir())
