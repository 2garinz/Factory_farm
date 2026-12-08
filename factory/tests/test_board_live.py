"""Live Kanban contracts from docs/plan/05-kanban-board.md."""

import json
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

from factory.cli.board_server import create_board_server
from factory.cli.board_sync import sync_board
from factory.cli.models import OrcaError
from factory.cli.orca_client import OrcaClientProtocol
from factory.cli.state import init_project, load_state, save_state


@pytest.fixture
def project(tmp_path: Path) -> Path:
    project = init_project("live-board", projects_dir=tmp_path)
    state = load_state(project)
    state["orca_run_id"] = "run_1"
    state["cards"] = {
        "T-001": {
            "column": "in_progress",
            "orca_task_id": "implementation",
            "agent": {"role": "developer", "vendor": "claude"},
            "review_dispatch": {"task_id": "review"},
            "subtasks": {
                "T-001.1": {"id": "T-001.1", "orca_task_id": "first", "status": "pending"},
                "T-001.2": {"id": "T-001.2", "orca_task_id": "second", "status": "pending"},
            },
        }
    }
    save_state(project, state)
    return project


def test_sync_preserves_concurrent_gate_and_projects_subtasks_and_reviewer(project: Path) -> None:
    client = Mock(spec=OrcaClientProtocol)
    client.task_list.return_value = [
        {"id": "implementation", "status": "completed"},
        {"id": "first", "status": "completed"},
        {"id": "second", "status": "dispatched"},
        {"id": "review", "status": "dispatched"},
    ]
    concurrent = load_state(project)
    concurrent["gates"]["G2"]["status"] = "approved"

    def worker_list(run_id):
        assert run_id == "run_1"
        save_state(project, concurrent)
        return [
            {"taskId": "implementation", "terminalState": "completed"},
            {"taskId": "review", "terminalState": "active", "dispatchId": "d", "agent": "codex"},
        ]

    client.worker_list.side_effect = worker_list
    board = sync_board(project, orca_client=client)
    client.task_list.assert_called_once_with(run_id="run_1")
    assert load_state(project) == concurrent
    assert json.loads((project / ".sdd" / "board.json").read_text(encoding="utf-8")) == board
    card = board["cards"][0]
    assert card["column"] == "review"
    assert card["orca_status"] == "completed"
    assert card["agent"] == {"role": "reviewer", "vendor": "codex", "dispatch": "d"}
    assert [sub["status"] for sub in card["subtasks"]] == ["done", "in_progress"]
    assert board["metrics"]["done_subtasks"] == 1
    assert len(board["workers"]) == 1


@pytest.mark.parametrize("workers_available", [True, False])
def test_worker_list_empty_vs_unavailable(project: Path, workers_available: bool) -> None:
    client = Mock(spec=OrcaClientProtocol)
    client.task_list.return_value = [{"id": "second", "status": "failed"}]
    if workers_available:
        client.worker_list.return_value = []
    else:
        client.worker_list.side_effect = OrcaError("offline")
    before = (project / ".sdd" / "state.json").read_bytes()
    board = sync_board(project, orca_client=client)
    assert board["workers"] == []
    assert board["orca_sync"] == {"tasks": "ok", "workers": "ok" if workers_available else "unavailable"}
    assert board["cards"][0]["subtasks"][1]["status"] == "failed"
    assert (project / ".sdd" / "state.json").read_bytes() == before


def test_task_transport_failure_does_not_hide_workers_or_reopen_review(project: Path) -> None:
    state = load_state(project)
    state["cards"]["T-001"]["agent"] = {"role": "reviewer", "vendor": "codex"}
    state["cards"]["T-001"]["author_vendor"] = "claude"
    save_state(project, state)
    client = Mock(spec=OrcaClientProtocol)
    client.task_list.side_effect = OSError("offline")
    client.worker_list.return_value = [
        {"taskId": "review", "terminalState": "completed"},
        {"taskId": "implementation", "terminalState": "running", "dispatchId": "d2"},
    ]
    board = sync_board(project, orca_client=client)
    assert board["orca_sync"] == {"tasks": "unavailable", "workers": "ok"}
    assert board["cards"][0]["column"] == "in_progress"
    assert board["cards"][0]["agent"] == {"role": "developer", "vendor": "claude", "dispatch": "d2"}
    assert board["cards"][0]["subtasks"][0]["status"] == "pending"


def test_offline_worker_has_no_fabricated_dispatch_or_worktree(project: Path) -> None:
    board = sync_board(project)
    worker = board["workers"][0]
    assert board["orca_sync"]["workers"] == "offline"
    assert worker["terminalState"] == "unverified"
    assert worker["dispatchId"] is None
    assert worker["worktree"] is None


def test_board_server_live_flag_defaults_false(project: Path) -> None:
    server, _stop = create_board_server(project, host="127.0.0.1", port=0)
    try:
        assert server.live_orca is False
    finally:
        server.server_close()


def test_board_server_live_sync_passes_live_orca(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bool] = []

    def fake_sync(project_dir: Path, *, live_orca: bool = False, orca_client=None):
        calls.append(live_orca)
        payload = {
            "project": project_dir.name,
            "updated_at": f"call-{len(calls)}",
            "cards": [],
            "orca_sync": {"tasks": "ok", "workers": "ok"},
        }
        board_path = project_dir / ".sdd" / "board.json"
        board_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload

    monkeypatch.setattr("factory.cli.board_server.sync_board", fake_sync)
    server, _stop = create_board_server(project, host="127.0.0.1", port=0, live_orca=True)
    try:
        assert server.live_orca is True
        board = server.sync_board_safe()
        assert calls == [True]
        assert board["updated_at"] == "call-1"
    finally:
        server.server_close()


def test_board_server_serializes_and_debounces_concurrent_live_sync(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    call_count = 0
    in_flight = 0
    max_in_flight = 0
    lock = threading.Lock()

    def fake_sync(project_dir: Path, *, live_orca: bool = False, orca_client=None):
        nonlocal call_count, in_flight, max_in_flight
        with lock:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            call_count += 1
            n = call_count
        try:
            time.sleep(0.05)
            payload = {
                "project": project_dir.name,
                "updated_at": f"call-{n}",
                "cards": [],
                "orca_sync": {"tasks": "ok", "workers": "ok"},
            }
            board_path = project_dir / ".sdd" / "board.json"
            board_path.write_text(json.dumps(payload), encoding="utf-8")
            return payload
        finally:
            with lock:
                in_flight -= 1

    monkeypatch.setattr("factory.cli.board_server.sync_board", fake_sync)
    server, _stop = create_board_server(
        project,
        host="127.0.0.1",
        port=0,
        live_orca=True,
        live_sync_min_interval=1.0,
    )
    try:
        results: list[dict] = []
        errors: list[BaseException] = []

        def worker() -> None:
            try:
                results.append(server.sync_board_safe())
            except BaseException as exc:  # pragma: no cover - surface in assert
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)
            assert not t.is_alive()

        assert errors == []
        assert max_in_flight == 1
        assert call_count == 1
        assert len(results) == 5
        assert {r["updated_at"] for r in results} == {"call-1"}
    finally:
        server.server_close()


def test_board_server_non_live_sync_not_debounced(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    call_count = 0

    def fake_sync(project_dir: Path, *, live_orca: bool = False, orca_client=None):
        nonlocal call_count
        call_count += 1
        payload = {
            "project": project_dir.name,
            "updated_at": f"call-{call_count}",
            "cards": [],
            "orca_sync": {"tasks": "offline", "workers": "offline"},
        }
        board_path = project_dir / ".sdd" / "board.json"
        board_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload

    monkeypatch.setattr("factory.cli.board_server.sync_board", fake_sync)
    server, _stop = create_board_server(project, host="127.0.0.1", port=0, live_orca=False)
    try:
        assert server.live_orca is False
        assert server.sync_board_safe()["updated_at"] == "call-1"
        assert server.sync_board_safe()["updated_at"] == "call-2"
        assert call_count == 2
    finally:
        server.server_close()
