"""Tests for Orca client, DryRunOrcaClient, topological plan export, worker specs, and cross-vendor review selection."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from factory.cli.main import app
from factory.cli.models import CIRCULAR_REVIEW_MAP, OrcaError, ValidationError
from factory.cli.orca_client import (
    DryRunOrcaClient,
    OrcaClient,
    plan_to_orca,
    resolve_orca_binary,
)
from factory.cli.specs_and_reviews import pick_reviewer, render_worker_spec
from factory.cli.state import init_project, load_state


runner = CliRunner()


def test_pick_reviewer_circular_and_validation(tmp_path: Path) -> None:
    assert CIRCULAR_REVIEW_MAP == {
        "claude": "codex",
        "codex": "antigravity",
        "antigravity": "claude",
    }
    for author, expected_rev in CIRCULAR_REVIEW_MAP.items():
        rev = pick_reviewer(author)
        assert rev == expected_rev
        assert rev != author

    with pytest.raises(ValidationError):
        pick_reviewer("unknown-llm")

    # CLI direct --author mode
    res_cli = runner.invoke(app, ["pick-reviewer", "--author", "claude"])
    assert res_cli.exit_code == 0
    assert res_cli.stdout.strip() == "codex"

    # CLI project + --task mode persists reviewer_vendor
    proj_dir = init_project("rev-proj", projects_dir=tmp_path)
    runner.invoke(
        app,
        [
            "card",
            "add",
            "rev-proj",
            "T-001",
            "--author-vendor",
            "codex",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    res_task = runner.invoke(
        app,
        ["pick-reviewer", "rev-proj", "--task", "T-001", "--projects-dir", str(tmp_path)],
    )
    assert res_task.exit_code == 0
    assert res_task.stdout.strip() == "antigravity"
    assert load_state(proj_dir)["cards"]["T-001"]["reviewer_vendor"] == "antigravity"

    res_bad = runner.invoke(app, ["pick-reviewer", "--author", "bad-vendor"])
    assert res_bad.exit_code != 0


def test_dry_run_orca_client_lifecycle(tmp_path: Path) -> None:
    proj_dir = init_project("dry-orca", projects_dir=tmp_path)
    client = DryRunOrcaClient(proj_dir)

    run = client.run_create("Test SDD Run")
    assert run["id"] == "run_dry_001"

    spec_file = proj_dir / ".sdd" / "specs" / "sample.md"
    spec_file.write_text("# Sample spec\n", encoding="utf-8")

    t1 = client.task_create("T-1", spec_file, run_id=run["id"])
    t2 = client.task_create("T-2", spec_file, deps=[t1["id"]], run_id=run["id"])
    assert t1["status"] == "ready"
    assert t2["status"] == "pending"

    ready_list = client.task_list(run_id=run["id"], ready=True)
    assert [t["id"] for t in ready_list] == [t1["id"]]

    worker = client.worker_start(task_id=t1["id"], agent="claude", worktree="new-child", run_id=run["id"])
    assert worker["taskId"] == t1["id"]
    assert len(client.worker_list(run_id=run["id"])) == 1

    # Completing t1 unlocks dependent t2 to ready
    client.task_update(t1["id"], status="completed")
    ready_after = client.task_list(run_id=run["id"], ready=True)
    assert [t["id"] for t in ready_after] == [t2["id"]]

    # Gate blocks and unblocks task
    gate = client.gate_create(t2["id"], "Approve?")
    assert gate["status"] == "pending"
    assert client.task_list(status="blocked")[0]["id"] == t2["id"]
    resolved = client.gate_resolve(gate["id"], "approve")
    assert resolved["status"] == "resolved"
    assert [t["id"] for t in client.task_list(ready=True)] == [t2["id"]]
    assert (proj_dir / ".sdd" / "orca-mock.json").is_file()


def test_plan_to_orca_topological_order_and_idempotency(tmp_path: Path) -> None:
    proj_dir = init_project("dag-proj", projects_dir=tmp_path)
    # List T-002 BEFORE T-001 in YAML to verify topological creation order
    (proj_dir / ".sdd" / "04-tasks.yaml").write_text(
        """epics:
  - id: E-01
    title: Core Epic
    reqs: [REQ-001, REQ-002]
    tasks:
      - id: T-002
        title: UI built after API
        reqs: [REQ-002]
        acs: [AC-002.1]
        size: M
        deps: [T-001]
        owns: ["src/ui/**"]
        dod: ["ui tests green"]
        subtasks: []
      - id: T-001
        title: Backend API
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: L
        deps: []
        owns: ["src/api/**"]
        dod: ["api tests green"]
        subtasks:
          - { id: T-001.1, title: "Models" }
          - { id: T-001.2, title: "Routes" }
      - id: T-003
        title: Independent CLI helper
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: S
        deps: []
        author_vendor: antigravity
        owns: ["src/cli/**"]
        dod: ["cli ok"]
        subtasks: []
""",
        encoding="utf-8",
    )

    res1 = runner.invoke(
        app, ["plan-to-orca", "dag-proj", "--dry-run", "--projects-dir", str(tmp_path)]
    )
    assert res1.exit_code == 0, res1.stderr

    state = load_state(proj_dir)
    assert state["orca_run_id"] == "run_dry_001"
    tmap = state["orca_task_map"]
    # Topological creation order: E-01 -> T-001 -> T-003 -> T-002 -> subtasks
    assert int(tmap["E-01"].split("_")[-1]) < int(tmap["T-001"].split("_")[-1])
    assert int(tmap["T-001"].split("_")[-1]) < int(tmap["T-002"].split("_")[-1])
    assert int(tmap["T-002"].split("_")[-1]) < int(tmap["T-001.1"].split("_")[-1])

    cards = state["cards"]
    assert cards["E-01"]["type"] == "epic"
    assert cards["T-001"]["column"] == "ready"
    assert cards["T-003"]["column"] == "ready"
    assert cards["T-002"]["column"] == "backlog"
    assert cards["T-002"]["author_vendor"] == "claude"
    assert cards["T-001"]["author_vendor"] == "codex"
    assert cards["T-003"]["author_vendor"] == "antigravity"
    assert set(cards["T-001"]["subtasks"].keys()) == {"T-001.1", "T-001.2"}

    # Re-running is idempotent
    summary2 = plan_to_orca(proj_dir, live=False)
    assert summary2["created_count"] == 0


def test_dispatch_cli_dry_run_and_spec_file(tmp_path: Path) -> None:
    proj_dir = init_project("disp-proj", projects_dir=tmp_path)
    (proj_dir / ".sdd" / "04-tasks.yaml").write_text(
        """epics:
  - id: E-01
    title: Main
    reqs: [REQ-001]
    tasks:
      - id: T-001
        title: Implement storage
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: M
        deps: []
        owns: ["src/storage/**"]
        dod: ["tests pass"]
        subtasks: []
""",
        encoding="utf-8",
    )
    plan_to_orca(proj_dir, live=False)

    r_spec = runner.invoke(
        app,
        [
            "spec-file",
            "disp-proj",
            "--role",
            "developer",
            "--task",
            "T-001",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_spec.exit_code == 0, r_spec.stderr
    spec_path = Path(r_spec.stdout.strip())
    assert spec_path.is_file()
    spec_text = spec_path.read_text(encoding="utf-8")
    assert "ROLE:** developer" in spec_text
    assert "T-001" in spec_text
    assert "REQ-001" in spec_text
    assert "src/storage/**" in spec_text
    assert "Role Instructions" in spec_text

    r_disp = runner.invoke(
        app,
        [
            "dispatch",
            "disp-proj",
            "--task",
            "T-001",
            "--agent",
            "codex",
            "--dry-run",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_disp.exit_code == 0, r_disp.stderr
    state = load_state(proj_dir)
    assert state["cards"]["T-001"]["column"] == "in_progress"
    assert state["cards"]["T-001"]["agent"]["vendor"] == "codex"
    assert state["metrics"]["workers_started"] == 1


def test_render_worker_spec_custom_out(tmp_path: Path) -> None:
    proj_dir = init_project("spec-out", projects_dir=tmp_path)
    custom_out = tmp_path / "custom-analyst.md"
    out = render_worker_spec(proj_dir, role="analyst", output_path=custom_out)
    assert out == custom_out
    assert custom_out.is_file()
    assert "analyst" in custom_out.read_text(encoding="utf-8").lower()


def test_live_orca_client_subprocess_wrapper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ORCA_CLI_COMMAND", "/mock/bin/orca")
    assert resolve_orca_binary() == "/mock/bin/orca"

    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        assert kwargs.get("encoding") == "utf-8"
        assert "--environment" in cmd and "local" in cmd
        assert "--json" in cmd
        calls.append(list(cmd))
        sub = cmd[2]
        if sub == "run-create":
            out = json.dumps({"id": "run_live_1"})
        elif sub == "task-create":
            out = json.dumps({"task": {"id": "task_live_1"}})
        elif sub == "task-list":
            out = json.dumps({"tasks": [{"id": "task_live_1", "status": "ready"}]})
        elif sub == "worker-list":
            out = json.dumps({"workers": []})
        elif sub == "gate-create":
            out = json.dumps({"id": "gate_live_1"})
        else:
            out = json.dumps({"ok": True})
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    client = OrcaClient()
    assert client.run_create("Goal")["id"] == "run_live_1"
    spec_f = tmp_path / "s.md"
    spec_f.write_text("hi", encoding="utf-8")
    assert client.task_create("Title", spec_f, run_id="run_live_1")["id"] == "task_live_1"
    assert client.task_list(run_id="run_live_1")[0]["status"] == "ready"
    assert client.worker_list(run_id="run_live_1") == []
    assert client.gate_create("task_live_1", "Ok?")["id"] == "gate_live_1"
    assert len(calls) == 5

    # Error exit raises OrcaError
    def fail_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

    monkeypatch.setattr(subprocess, "run", fail_run)
    with pytest.raises(OrcaError, match="boom"):
        client.run_create("Fail")


def test_live_orca_client_result_envelope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ORCA_CLI_COMMAND", "/mock/bin/orca")

    def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        sub = cmd[2]
        if sub == "run-create":
            out = json.dumps({"ok": True, "result": {"runId": "run_env_1", "objective": "Obj"}})
        elif sub == "task-create":
            out = json.dumps({"ok": True, "result": {"taskId": "task_env_1", "status": "ready"}})
        elif sub == "task-list":
            out = json.dumps(
                {
                    "ok": True,
                    "result": {
                        "tasks": [{"id": "task_env_1", "status": "ready", "title": "E-01"}],
                        "runId": "run_env_1",
                    },
                }
            )
        elif sub == "worker-list":
            out = json.dumps(
                {
                    "ok": True,
                    "result": {
                        "workers": [],
                        "scope": {"run": "run_env_1", "source": "flag"},
                    },
                }
            )
        else:
            out = json.dumps({"ok": False, "error": "unexpected"})
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    client = OrcaClient()
    assert client.run_create("Obj")["runId"] == "run_env_1"
    spec_f = tmp_path / "s.md"
    spec_f.write_text("hi", encoding="utf-8")
    assert client.task_create("E-01", spec_f, run_id="run_env_1")["taskId"] == "task_env_1"
    tasks = client.task_list(run_id="run_env_1")
    assert len(tasks) == 1 and tasks[0]["id"] == "task_env_1"
    assert client.worker_list(run_id="run_env_1") == []

    with pytest.raises(OrcaError, match="error payload"):
        client.gate_create("task_env_1", "Fail?")
