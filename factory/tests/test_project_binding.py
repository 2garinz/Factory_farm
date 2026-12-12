import json
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from factory.cli.board_sync import sync_board
from factory.cli.main import app
from factory.cli.models import StateError
from factory.cli.orca_client import (
    OrcaClient,
    check_local_run,
    dispatch_task,
    ensure_orca_run,
    orca_send,
)
from factory.cli.state import init_project, load_state, save_state


def test_resume_requires_selection_and_preserves_state(tmp_path, monkeypatch):
    project = init_project("selected", projects_dir=tmp_path)
    monkeypatch.setenv("FACTORY_PROJECTS_DIR", str(tmp_path))
    monkeypatch.setenv("CURSOR_AGENT", "1")
    runner = CliRunner()
    before = (project / ".sdd/state.json").read_bytes()
    for args in (["resume"], ["resume", "<slug>"], ["run", "<project>"], ["resume", "other"]):
        result = runner.invoke(app, args)
        assert result.exit_code == 1
        assert "select" in result.stderr.lower()
    assert list(tmp_path.iterdir()) == [project]
    result = runner.invoke(app, ["resume", "selected"])
    assert result.exit_code == 0
    assert json.loads(result.stdout) == {
        "project": "selected", "project_dir": project.as_posix(),
        "current_stage": "intake", "orca_run_id": None,
    }
    assert (project / ".sdd/state.json").read_bytes() == before


def test_live_run_identity_survives_simulation_and_rejects_mismatch(tmp_path, monkeypatch):
    project = init_project("demo", projects_dir=tmp_path)
    client = OrcaClient()
    create = Mock(return_value={"id": "run_real"})
    monkeypatch.setattr(client, "run_create", create)
    assert ensure_orca_run(project, live=True, client=client) == "run_real"
    record = {"id": "run_real", "objective": create.call_args.kwargs["objective"]}
    monkeypatch.setattr(client, "run_show", lambda run_id: record)
    assert ensure_orca_run(project).startswith("run_dry_")
    assert ensure_orca_run(project, live=True, client=client) == "run_real"
    create.assert_called_once()
    with pytest.raises(StateError, match="requested"):
        ensure_orca_run(project, live=True, client=client, run_id="run_other")
    monkeypatch.setenv("ORCA_TERMINAL_HANDLE", "terminal")
    monkeypatch.setattr(client, "run_current", lambda: {"id": "run_other"})
    send = Mock()
    monkeypatch.setattr(client, "send_message", send)
    with pytest.raises(StateError, match="Active Orca run"):
        orca_send(project, to="coordinator", body="test", live=True, client=client)
    send.assert_not_called()
    monkeypatch.setattr(client, "run_current", lambda: record)
    record["objective"] = "[Factory Farm project=demo] key=0000 copied"
    with pytest.raises(StateError, match="binding key"):
        ensure_orca_run(project, live=True, client=client)


def test_foreign_run_cannot_be_adopted_or_leak_into_board(tmp_path):
    project = init_project("demo", projects_dir=tmp_path)
    client = Mock()
    with pytest.raises(StateError, match="saved project run"):
        ensure_orca_run(project, live=True, client=client, run_id="run_foreign")
    assert sync_board(project, live_orca=True, orca_client=client)["orca_sync"]["workers"] == "offline"
    assert not client.mock_calls
    other = init_project("other", projects_dir=tmp_path)
    for folder in (project, other):
        state = load_state(folder)
        state["orca_run_id"] = "run_legacy"
        save_state(folder, state)
    with pytest.raises(StateError, match="already bound"):
        check_local_run(project)


def test_shadow_dispatch_leaves_live_worktree_and_cards_alone(tmp_path):
    project = init_project("demo", projects_dir=tmp_path)
    state = load_state(project)
    state["orca_run_id"] = "run_real"
    save_state(project, state)
    ensure_orca_run(project)
    state = load_state(project)
    state["orca_dry_run"]["cards"] = {"T-001": {"title": "Simulated task", "column": "ready"}}
    save_state(project, state)
    with pytest.raises(StateError, match="existing workspace"):
        dispatch_task(project, "T-001", role="qa", worktree="new-child")
    dispatch_task(project, "T-001", agent="codex")
    after = load_state(project)
    assert after["cards"] == state["cards"]
    assert not (project / ".factory/worktrees").exists()
