"""Tests for Orca client, DryRunOrcaClient, topological plan export, worker specs, and cross-vendor review selection."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import Mock, call

import pytest
from typer.testing import CliRunner

from factory.cli.main import app
from factory.cli.models import CIRCULAR_REVIEW_MAP, OrcaError, StateError, ValidationError
from factory.cli.orca_client import (
    DryRunOrcaClient,
    OrcaClient,
    dispatch_task,
    plan_to_orca,
    resolve_orca_binary,
)
from factory.cli.specs_and_reviews import (
    HUB_COMMUNICATION_RULE,
    assert_vendor_available,
    get_available_vendors,
    get_cross_review_map,
    get_developer_rotation,
    pick_reviewer,
    probe_orca_vendors,
    render_worker_spec,
    resolve_role_agent,
    summarize_vendor_pool,
)
from factory.cli.state import init_project, load_state, read_events, save_state, upsert_card


runner = CliRunner()


def test_pick_reviewer_circular_and_validation(tmp_path: Path) -> None:
    assert CIRCULAR_REVIEW_MAP == {
        "cursor": "antigravity",
        "antigravity": "claude",
        "claude": "codex",
        "codex": "cursor",
    }
    assert get_available_vendors() == ("cursor", "antigravity", "claude", "codex")
    assert get_cross_review_map() == CIRCULAR_REVIEW_MAP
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
    assert res_task.stdout.strip() == "cursor"
    assert load_state(proj_dir)["cards"]["T-001"]["reviewer_vendor"] == "cursor"

    res_bad = runner.invoke(app, ["pick-reviewer", "--author", "bad-vendor"])
    assert res_bad.exit_code != 0


def test_pick_reviewer_follows_pipeline_yaml_map(monkeypatch: pytest.MonkeyPatch) -> None:
    custom_map = {
        "claude": "antigravity",
        "codex": "claude",
        "antigravity": "codex",
    }

    def fake_load_pipeline_config(pipeline_path=None):  # type: ignore[no-untyped-def]
        return {
            "available_vendors": ["claude", "codex", "antigravity"],
            "cross_review_map": custom_map,
        }

    monkeypatch.setattr(
        "factory.cli.specs_and_reviews.load_pipeline_config",
        fake_load_pipeline_config,
    )
    assert get_cross_review_map() == custom_map
    assert pick_reviewer("claude") == "antigravity"
    assert pick_reviewer("codex") == "claude"
    assert pick_reviewer("antigravity") == "codex"


def test_available_vendors_filters_pool_and_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_load_pipeline_config(pipeline_path=None):  # type: ignore[no-untyped-def]
        return {
            "available_vendors": ["cursor", "antigravity"],
            "developer_rotation": ["cursor", "antigravity", "claude", "codex"],
            "agents": {
                "analyst": {"agent": "claude"},
                "developer": {"rotation": ["cursor", "antigravity", "claude"]},
                "qa": {"agent": "antigravity"},
            },
            "cross_review_map": {
                "cursor": "claude",
                "claude": "codex",
                "antigravity": "cursor",
            },
        }

    monkeypatch.setattr(
        "factory.cli.specs_and_reviews.load_pipeline_config",
        fake_load_pipeline_config,
    )
    assert get_available_vendors() == ("cursor", "antigravity")
    assert get_developer_rotation() == ("cursor", "antigravity")
    assert resolve_role_agent("analyst") == "cursor"  # preferred claude unavailable
    assert resolve_role_agent("qa") == "antigravity"
    assert get_cross_review_map() == {"cursor": "antigravity", "antigravity": "cursor"}
    assert pick_reviewer("cursor") == "antigravity"
    with pytest.raises(ValidationError):
        assert_vendor_available("claude")


def test_factory_vendors_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Static deterministic YAML mode (--no-probe --json)
    res_static = runner.invoke(app, ["vendors", "--no-probe", "--json"])
    assert res_static.exit_code == 0, res_static.stderr
    static_payload = json.loads(res_static.stdout)
    assert static_payload["probed"] is False
    assert static_payload["available_vendors"] == ["cursor", "antigravity", "claude", "codex"]
    assert "roles" in static_payload
    assert summarize_vendor_pool(probe=False)["developer_rotation"] == static_payload["developer_rotation"]

    # 2. Live probe mode (--probe --json) with claude unavailable and codex quota exhausted
    mock_probe = Mock(
        return_value={
            "probe_ok": True,
            "error": None,
            "vendors": {
                "cursor": {"available": True, "status": "ok", "reason": None, "used_percent": 8.1},
                "antigravity": {"available": True, "status": "ok", "reason": None, "used_percent": 75.0},
                "claude": {
                    "available": False,
                    "status": "unavailable",
                    "reason": "No subscription plan — API key billing",
                    "used_percent": None,
                },
                "codex": {
                    "available": False,
                    "status": "quota_exhausted",
                    "reason": "quota exhausted (100%)",
                    "used_percent": 100.0,
                },
            },
        }
    )
    monkeypatch.setattr("factory.cli.specs_and_reviews.probe_orca_vendors", mock_probe)

    res_probed = runner.invoke(app, ["vendors", "--probe", "--json"])
    assert res_probed.exit_code == 0, res_probed.stderr
    probed_payload = json.loads(res_probed.stdout)
    assert mock_probe.call_count == 1
    assert probed_payload["probed"] is True
    assert probed_payload["available_vendors"] == ["cursor", "antigravity"]
    assert probed_payload["developer_rotation"] == ["cursor", "antigravity"]
    assert probed_payload["cross_review_map"] == {"cursor": "antigravity", "antigravity": "cursor"}
    assert probed_payload["roles"]["design_reviewer"] == "antigravity"
    assert probed_payload["roles"]["auditor"] == "antigravity"
    assert probed_payload["probe_vendors"]["claude"]["status"] == "unavailable"
    assert probed_payload["probe_vendors"]["codex"]["status"] == "quota_exhausted"

    # 3. Human-readable output + --project degraded_vendors reflection
    proj_dir = init_project("vend-proj", projects_dir=tmp_path)
    st = load_state(proj_dir)
    st["degraded_vendors"] = ["antigravity"]
    save_state(proj_dir, st)

    res_text = runner.invoke(
        app,
        ["vendors", "--probe", "--project", "vend-proj", "--projects-dir", str(tmp_path)],
    )
    assert res_text.exit_code == 0, res_text.stderr
    assert "probe: live (orca account list)" in res_text.stdout
    assert "claude: unavailable (No subscription plan — API key billing)" in res_text.stdout
    assert "codex: quota_exhausted (quota exhausted (100%))" in res_text.stdout
    assert "excluded_vendors (degraded): antigravity" in res_text.stdout


def test_probe_orca_vendors_parsing_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Realistic orca account list --json payload (ok, unavailable, quota>=100%, signed-out flags)
    realistic_payload = {
        "ok": True,
        "result": {
            "antigravity": {"chatAgySignedOut": False},
            "rateLimits": {
                "cursor": {
                    "status": "ok",
                    "monthly": {"usedPercent": 8.12},
                    "session": None,
                    "weekly": None,
                    "error": None,
                },
                "antigravity": {
                    "status": "ok",
                    "session": {"usedPercent": 18},
                    "weekly": {"usedPercent": 75},
                    "error": None,
                },
                "claude": {
                    "status": "unavailable",
                    "session": None,
                    "weekly": None,
                    "error": "No subscription plan — API key billing",
                    "usageMetadata": {"failureKind": "missing-credentials"},
                },
                "codex": {
                    "status": "ok",
                    "session": {"usedPercent": 100},
                    "weekly": {"usedPercent": 45},
                    "error": None,
                },
                "cursorAuthConfigured": True,
            },
        },
    }

    def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        assert cmd == ["/mock/orca", "account", "list", "--json"]
        assert kwargs.get("encoding") == "utf-8"
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(realistic_payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = probe_orca_vendors(orca_bin="/mock/orca")
    assert res["probe_ok"] is True
    assert res["error"] is None
    assert res["vendors"]["cursor"] == {
        "available": True,
        "status": "ok",
        "reason": None,
        "used_percent": 8.12,
    }
    assert res["vendors"]["antigravity"] == {
        "available": True,
        "status": "ok",
        "reason": None,
        "used_percent": 75.0,
    }
    assert res["vendors"]["claude"]["available"] is False
    assert res["vendors"]["claude"]["status"] == "unavailable"
    assert "No subscription plan" in (res["vendors"]["claude"]["reason"] or "")
    assert res["vendors"]["codex"] == {
        "available": False,
        "status": "quota_exhausted",
        "reason": "quota exhausted (100%)",
        "used_percent": 100.0,
    }

    # 2. Signed-out flags override ok entries: chatAgySignedOut=True, cursorAuthConfigured=False
    signed_out_payload = {
        "ok": True,
        "result": {
            "antigravity": {"chatAgySignedOut": True},
            "rateLimits": {
                "cursor": {"status": "ok", "monthly": {"usedPercent": 1}},
                "antigravity": {"status": "ok", "session": {"usedPercent": 5}},
                "claude": {
                    "status": "unavailable",
                    "error": None,
                    "usageMetadata": {"failureKind": "missing-credentials"},
                },
                "cursorAuthConfigured": False,
            },
        },
    }
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            cmd, 0, stdout=json.dumps(signed_out_payload), stderr=""
        ),
    )
    res_so = probe_orca_vendors(orca_bin="/mock/orca")
    assert res_so["probe_ok"] is True
    assert res_so["vendors"]["antigravity"]["available"] is False
    assert res_so["vendors"]["antigravity"]["status"] == "signed_out"
    assert res_so["vendors"]["cursor"]["available"] is False
    assert res_so["vendors"]["cursor"]["status"] == "signed_out"
    assert res_so["vendors"]["claude"]["reason"] == "missing-credentials"
    # Missing provider entry (codex omitted from rateLimits) -> unknown & kept available
    assert res_so["vendors"]["codex"] == {
        "available": True,
        "status": "unknown",
        "reason": None,
        "used_percent": None,
    }

    # 3. Missing binary graceful fallback (never raises)
    monkeypatch.delenv("ORCA_CLI_COMMAND", raising=False)
    monkeypatch.setattr("factory.cli.specs_and_reviews.shutil.which", lambda _name: None)
    monkeypatch.setattr(
        "factory.cli.specs_and_reviews.DEFAULT_ORCA_WINDOWS_PATH",
        Path("/definitely/nonexistent/orca.exe"),
    )
    res_missing = probe_orca_vendors()
    assert res_missing["probe_ok"] is False
    assert res_missing["vendors"] == {}
    assert res_missing["error"]
    # get_available_vendors gracefully falls back to YAML when probe fails
    assert get_available_vendors(probe=True) == ("cursor", "antigravity", "claude", "codex")


def test_resolve_role_agent_enforces_independence() -> None:
    # When claude is excluded/unavailable, design_reviewer and auditor must NOT collapse onto cursor
    excluded = ("claude",)
    analyst = resolve_role_agent("analyst", excluded=excluded)
    architect = resolve_role_agent("architect", excluded=excluded)
    reporter = resolve_role_agent("reporter", excluded=excluded)
    interrogator = resolve_role_agent("interrogator", excluded=excluded)
    design_reviewer = resolve_role_agent("design_reviewer", excluded=excluded)
    auditor = resolve_role_agent("auditor", excluded=excluded)

    assert analyst == "cursor"
    assert architect == "cursor"
    assert reporter == "cursor"
    assert interrogator != analyst
    assert design_reviewer not in {architect, analyst}
    assert auditor not in {analyst, architect, reporter}

    # Even when cursor and claude are both unavailable (pool = antigravity, codex),
    # interrogator/design_reviewer/auditor still differ from their dependent roles.
    excluded_two = ("cursor", "claude")
    assert resolve_role_agent("analyst", excluded=excluded_two) == "antigravity"
    assert resolve_role_agent("interrogator", excluded=excluded_two) == "codex"
    assert resolve_role_agent("architect", excluded=excluded_two) == "antigravity"
    assert resolve_role_agent("design_reviewer", excluded=excluded_two) == "codex"
    assert resolve_role_agent("auditor", excluded=excluded_two) == "codex"

    # When only 1 vendor remains, independent roles must raise ValidationError rather than self-review
    with pytest.raises(ValidationError, match="Independent role 'design_reviewer'"):
        resolve_role_agent("design_reviewer", excluded=("antigravity", "claude", "codex"))


def test_render_worker_spec_reviewer_distinct_and_hub_rule(
    orca_review_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_to_orca(orca_review_project)
    st = load_state(orca_review_project)
    # T-001 authored by cursor; preferred reviewer claude is unavailable
    st["cards"]["T-001"]["author_vendor"] = "cursor"
    st["cards"]["T-001"]["reviewer_vendor"] = "claude"
    save_state(orca_review_project, st)

    # Simulate claude unavailable in pool (cursor, antigravity, codex remain)
    spec_path = render_worker_spec(
        orca_review_project,
        role="reviewer",
        task_id="T-001",
        excluded=("claude",),
    )
    text = spec_path.read_text(encoding="utf-8")
    assert "- **VENDOR:** antigravity" in text
    assert "- **VENDOR:** cursor" not in text
    assert "## Execution Rules" in text
    assert HUB_COMMUNICATION_RULE in text

    # Passing vendor == author_vendor must also be overridden to a distinct available vendor
    same_vendor_spec = render_worker_spec(
        orca_review_project,
        role="reviewer",
        task_id="T-001",
        vendor="cursor",
        excluded=("claude",),
    )
    same_text = same_vendor_spec.read_text(encoding="utf-8")
    assert "- **VENDOR:** antigravity" in same_text
    assert "- **VENDOR:** cursor" not in same_text

    # Even if author_vendor itself is unavailable, reviewer still gets a valid distinct vendor
    st2 = load_state(orca_review_project)
    st2["cards"]["T-001"]["author_vendor"] = "claude"
    st2["cards"]["T-001"]["reviewer_vendor"] = "claude"
    save_state(orca_review_project, st2)
    spec_author_down = render_worker_spec(
        orca_review_project,
        role="reviewer",
        task_id="T-001",
        excluded=("claude",),
    )
    text_author_down = spec_author_down.read_text(encoding="utf-8")
    assert "- **VENDOR:** cursor" in text_author_down
    assert HUB_COMMUNICATION_RULE in text_author_down


def test_dispatch_task_runtime_fallback_developer_and_reviewer(
    orca_review_project: Path,
) -> None:
    plan_to_orca(orca_review_project)

    # 1. Developer fallback: first candidate (cursor) fails with OrcaError -> falls back to antigravity
    dev_client = Mock()
    dev_client.worker_list.return_value = []
    attempted_dev_agents: list[str] = []

    def dev_worker_start(**kwargs):  # type: ignore[no-untyped-def]
        attempted_dev_agents.append(kwargs["agent"])
        if kwargs["agent"] == "cursor":
            raise OrcaError("cursor rate limit reached")
        return {"dispatchId": f"disp_dev_{kwargs['agent']}"}

    dev_client.worker_start.side_effect = dev_worker_start

    dev_res = dispatch_task(orca_review_project, "T-001", role="developer", client=dev_client)
    assert attempted_dev_agents == ["cursor", "antigravity"]
    assert dev_res["vendor"] == "antigravity"
    assert dev_res["dispatch_id"] == "disp_dev_antigravity"

    state_after_dev = load_state(orca_review_project)
    assert "cursor" in state_after_dev.get("degraded_vendors", [])
    assert state_after_dev["cards"]["T-001"]["author_vendor"] == "antigravity"
    assert state_after_dev["cards"]["T-001"]["agent"]["vendor"] == "antigravity"
    dev_spec_text = Path(dev_res["spec_file"]).read_text(encoding="utf-8")
    assert "- **VENDOR:** antigravity" in dev_spec_text
    dev_events = read_events(orca_review_project)
    assert any(
        e["action"] == "vendor_fallback"
        and "cursor" in e["message"]
        and "rate limit" in e["message"]
        and "antigravity" in e["message"]
        for e in dev_events
    )

    # 2. Reviewer fallback: prepare completed commit by antigravity; cursor is already degraded.
    # Initial reviewer should be claude; simulate claude failing -> falls back to codex (never antigravity!).
    state_after_dev["cards"]["T-001"].update(
        commit_sha="c" * 40,
        orca_status="completed",
        branch=None,
    )
    save_state(orca_review_project, state_after_dev)

    rev_client = Mock()
    rev_client.worker_list.return_value = []
    rev_client.task_create.return_value = {"id": "orca_rev_task_1"}
    attempted_rev_agents: list[str] = []

    def rev_worker_start(**kwargs):  # type: ignore[no-untyped-def]
        attempted_rev_agents.append(kwargs["agent"])
        if kwargs["agent"] == "claude":
            raise OrcaError("claude auth missing")
        return {"dispatchId": f"disp_rev_{kwargs['agent']}"}

    rev_client.worker_start.side_effect = rev_worker_start

    rev_res = dispatch_task(orca_review_project, "T-001", role="reviewer", client=rev_client)
    assert attempted_rev_agents == ["claude", "codex"]
    assert rev_res["vendor"] == "codex"
    assert rev_res["vendor"] != "antigravity"  # reviewer != author preserved

    state_after_rev = load_state(orca_review_project)
    assert set(state_after_rev["degraded_vendors"]) == {"cursor", "claude"}
    assert state_after_rev["cards"]["T-001"]["reviewer_vendor"] == "codex"
    assert state_after_rev["cards"]["T-001"]["review_dispatch"]["reviewer_vendor"] == "codex"
    rev_spec_text = Path(rev_res["spec_file"]).read_text(encoding="utf-8")
    assert "- **VENDOR:** codex" in rev_spec_text
    assert "- **Reviewer vendor:** codex" in rev_spec_text
    rev_events = read_events(orca_review_project)
    assert any(
        e["action"] == "vendor_fallback"
        and "claude" in e["message"]
        and "claude auth missing" in e["message"]
        and "codex" in e["message"]
        for e in rev_events
    )

    # 3. Exhausting all distinct reviewer candidates raises OrcaError summarizing attempts (never falls back to author)
    state_after_rev["cards"]["T-001"].update(verdict="changes_requested", orca_status="completed")
    save_state(orca_review_project, state_after_rev)

    all_fail_client = Mock()
    all_fail_client.worker_list.return_value = []
    all_fail_client.task_create.return_value = {"id": "orca_rev_task_2"}
    all_fail_client.worker_start.side_effect = OrcaError("codex overloaded")

    with pytest.raises(OrcaError, match="codex: codex overloaded"):
        dispatch_task(orca_review_project, "T-001", role="reviewer", client=all_fail_client)
    assert all_fail_client.worker_start.call_count == 1  # did NOT attempt antigravity (author)!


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
    assert cards["T-002"]["author_vendor"] == "cursor"
    assert cards["T-001"]["author_vendor"] == "antigravity"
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
    assert state["cards"]["T-001"]["author_vendor"] == "codex"
    # Orca must receive the same existing worktree as the task spec.
    assert state["cards"]["T-001"]["branch"] == "task/disp-proj-T-001"
    assert state["metrics"]["workers_started"] == 1
    mock = json.loads((proj_dir / ".sdd" / "orca-mock.json").read_text(encoding="utf-8"))
    worker = mock["workers"][state["cards"]["T-001"]["agent"]["dispatch"]]
    wt = proj_dir.resolve() / ".factory" / "worktrees" / "disp-proj-T-001"
    assert wt.as_posix() in spec_text
    assert worker["worktree"] == f"path:{wt.as_posix()}"
    assert worker["name"] is None


@pytest.fixture
def orca_review_project(tmp_path: Path) -> Path:
    project_dir = init_project("orca-review", projects_dir=tmp_path)
    (project_dir / ".sdd" / "04-tasks.yaml").write_text(
        """epics:
  - id: E-01
    title: API
    tasks:
      - id: T-001
        title: Storage
        reqs: [REQ-001]
        acs: [AC-001.1]
        owns: ["src/**"]
        deps: []
        subtasks:
          - id: T-001.1
            title: Tables
""",
        encoding="utf-8",
    )
    return project_dir


@pytest.mark.parametrize("remote_create_succeeded", [True, False])
def test_REQ_001_AC_001_1_live_export_recovers_partial_failure_after_dry_run(
    orca_review_project: Path, remote_create_succeeded: bool,
) -> None:
    dry = plan_to_orca(orca_review_project)
    dispatch_task(orca_review_project, "T-001", agent="codex")
    client = Mock()
    client.run_create.return_value = {"id": "run_real"}
    client.task_create.side_effect = [
        {"id": "task_epic"},
        {"id": "task_storage"},
        OrcaError("temporary error creating subtask"),
        {"id": "task_tables"},
    ]
    client.task_list.return_value = (
        [{"id": "task_tables", "title": "T-001.1: Tables"}] if remote_create_succeeded else []
    )

    with pytest.raises(OrcaError, match="temporary error"):
        plan_to_orca(orca_review_project, live=True, client=client)
    live = plan_to_orca(orca_review_project, live=True, client=client)

    client.run_create.assert_called_once()
    assert live["run_id"] == "run_real"
    expected_creates = ["E-01", "T-001", "T-001.1"]
    if not remote_create_succeeded:
        expected_creates.append("T-001.1")
    assert live["created_ids"] == ([] if remote_create_succeeded else ["T-001.1"])
    assert [c.kwargs["run_id"] for c in client.task_create.call_args_list] == (
        ["run_real"] * len(expected_creates)
    )
    assert [c.kwargs["display_name"] for c in client.task_create.call_args_list] == [
        *expected_creates,
    ]
    assert client.task_create.call_args.kwargs["parent"] == "task_storage"
    state = load_state(orca_review_project)
    assert state["cards"]["T-001"]["orca_task_id"] == "task_storage"
    assert state["cards"]["T-001"]["agent"] is None
    assert state["cards"]["T-001"]["author_vendor"] == "cursor"
    assert state["cards"]["T-001"]["subtasks"]["T-001.1"]["orca_task_id"] == "task_tables"
    assert state["metrics"]["workers_started"] == 0
    assert plan_to_orca(orca_review_project)["orca_task_map"] == dry["orca_task_map"]
    assert load_state(orca_review_project)["orca_task_map"] == live["orca_task_map"]


def test_REQ_001_AC_001_1_review_uses_separate_pinned_task_and_actual_author(
    orca_review_project: Path,
) -> None:
    dry = plan_to_orca(orca_review_project)
    dispatch_task(orca_review_project, "T-001", agent="codex")
    state = load_state(orca_review_project)
    card = state["cards"]["T-001"]
    sha = "a" * 64
    # Dry-run sandboxes may record a canonical branch without creating it; pin SHA only.
    card.update(commit_sha=sha, orca_status="completed", branch=None)
    save_state(orca_review_project, state)

    with pytest.raises(StateError, match="different from codex"):
        dispatch_task(orca_review_project, "T-001", role="reviewer", agent="codex")

    dispatched = dispatch_task(orca_review_project, "T-001", role="reviewer")
    mock = json.loads((orca_review_project / ".sdd" / "orca-mock.json").read_text(encoding="utf-8"))
    assert dispatched["vendor"] == "cursor"
    review_id = dispatched["orca_task_id"]
    assert review_id != dry["orca_task_map"]["T-001"]
    assert mock["tasks"][review_id]["parent"] == dry["orca_task_map"]["E-01"]
    assert mock["workers"][dispatched["dispatch_id"]]["taskId"] == review_id
    assert mock["workers"][dispatched["dispatch_id"]]["worktree"] == f"path:{orca_review_project.resolve().as_posix()}"
    assert mock["workers"][dispatched["dispatch_id"]]["name"] is None
    spec_text = Path(dispatched["spec_file"]).read_text(encoding="utf-8")
    assert "**ROLE:** reviewer" in spec_text
    assert f"**Commit:** {sha}" in spec_text
    assert "**Round:** 1" in spec_text
    assert "**OWN FILES:** .sdd/reviews/T-001-r1.md" in spec_text
    card = load_state(orca_review_project)["cards"]["T-001"]
    assert card["orca_task_id"] == dry["orca_task_map"]["T-001"]
    assert card["review_dispatch"] == {
        "sha": sha, "round": 1, "task_id": review_id, "dispatch_id": dispatched["dispatch_id"],
        "author_vendor": "codex", "reviewer_vendor": "cursor",
    }

    retry = dispatch_task(
        orca_review_project, "T-001", role="reviewer", retry_of=dispatched["dispatch_id"],
    )
    assert retry["orca_task_id"] == review_id
    assert load_state(orca_review_project)["cards"]["T-001"]["review_round"] == 1
    retry_mock = json.loads(
        (orca_review_project / ".sdd" / "orca-mock.json").read_text(encoding="utf-8")
    )
    assert retry_mock["workers"][retry["dispatch_id"]]["worktree"] == f"path:{orca_review_project.resolve().as_posix()}"


def test_REQ_001_AC_001_1_live_review_uses_branch_tip_after_rebase(
    orca_review_project: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = Mock()
    client.run_create.return_value = {"id": "run_real"}
    client.task_create.side_effect = [
        {"id": "task_epic"}, {"id": "task_dev"}, {"id": "task_sub"}, {"id": "task_review"},
    ]
    client.worker_list.return_value = []
    client.worker_start.return_value = {"id": "dispatch_review"}
    plan_to_orca(orca_review_project, live=True, client=client)
    state = load_state(orca_review_project)
    state["cards"]["T-001"].update(
        branch="task/rebased", commit_sha="a" * 40, review_round=1, verdict="changes_requested",
    )
    save_state(orca_review_project, state)
    actual_sha = "b" * 40

    def fake_git(command, **kwargs):  # type: ignore[no-untyped-def]
        assert command == ["git", "rev-parse", "--verify", "refs/heads/task/rebased^{commit}"]
        assert kwargs["encoding"] == "utf-8"
        return subprocess.CompletedProcess(command, 0, stdout=actual_sha + "\n")

    monkeypatch.setattr(subprocess, "run", fake_git)
    result = dispatch_task(orca_review_project, "T-001", role="reviewer", live=True, client=client)
    assert result["orca_task_id"] == "task_review"
    assert client.worker_start.call_args.kwargs["worktree"] == f"path:{orca_review_project.resolve().as_posix()}"
    assert client.worker_start.call_args.kwargs["name"] is None
    card = load_state(orca_review_project)["cards"]["T-001"]
    assert card["commit_sha"] == actual_sha
    assert card["review_dispatch"]["sha"] == actual_sha
    assert card["review_dispatch"]["round"] == 2
    assert card["verdict"] is None


def test_REQ_001_AC_001_1_gate_list_filters_dry_run_and_passes_live_flags(
    orca_review_project: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    dry = DryRunOrcaClient(orca_review_project)
    run = dry.run_create("One run")["id"]
    spec_file = orca_review_project / ".sdd" / "00-brief.md"
    task = dry.task_create("UI", spec_file, run_id=run)["id"]
    gate = dry.gate_create(task, "Pick an option", ["A", "B"])
    assert dry.gate_list(task_id=task, run_id=run) == [gate]
    assert dry.gate_list(task_id=task, run_id="different") == []

    monkeypatch.setenv("ORCA_CLI_COMMAND", "/mock/bin/orca")
    live = OrcaClient()
    invoke = Mock(return_value={"gates": [gate]})
    monkeypatch.setattr(live, "_run", invoke)
    assert live.gate_list(task_id="task_ui", run_id="run_live") == [gate]
    assert invoke.call_args == call("gate-list", ["--full", "--task", "task_ui", "--run", "run_live"])


def test_render_worker_spec_custom_out(tmp_path: Path) -> None:
    proj_dir = init_project("spec-out", projects_dir=tmp_path)
    custom_out = proj_dir / "custom-analyst.md"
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


def test_dispatch_max_parallel_workers_and_retry_of(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj_dir = init_project("parallel-proj", projects_dir=tmp_path)
    tasks_yaml = ["epics:", "  - id: E-01", "    title: Core", "    reqs: [REQ-001]", "    tasks:"]
    for i in range(1, 6):
        tasks_yaml.extend(
            [
                f"      - id: T-00{i}",
                f"        title: Task {i}",
                "        reqs: [REQ-001]",
                "        acs: [AC-001.1]",
                "        size: S",
                "        deps: []",
                f"        owns: [\"src/t{i}/**\"]",
                "        dod: [\"tests green\"]",
                "        subtasks: []",
            ]
        )
    (proj_dir / ".sdd" / "04-tasks.yaml").write_text("\n".join(tasks_yaml), encoding="utf-8")
    plan_to_orca(proj_dir, live=False)

    # Dispatch 4 tasks (default max_parallel_workers=4 from pipeline.yaml)
    first_disp_id = None
    for i in range(1, 5):
        r = runner.invoke(
            app,
            [
                "dispatch",
                "parallel-proj",
                "--task",
                f"T-00{i}",
                "--dry-run",
                "--projects-dir",
                str(tmp_path),
            ],
        )
        assert r.exit_code == 0, r.stderr
        if i == 1:
            first_disp_id = load_state(proj_dir)["cards"]["T-001"]["agent"]["dispatch"]

    # 5th active dispatch exceeds limit 4
    r_5 = runner.invoke(
        app,
        [
            "dispatch",
            "parallel-proj",
            "--task",
            "T-005",
            "--dry-run",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_5.exit_code != 0
    assert "max_parallel_workers limit (4) reached (4 active)" in r_5.stderr

    # Explicit --max-parallel 2 override rejects when 4 active
    with pytest.raises(StateError, match=r"max_parallel_workers limit \(2\) reached"):
        dispatch_task(proj_dir, "T-005", max_parallel=2)

    # Retry T-001 with --retry-of excludes T-001 itself from active count even when 4 are active
    assert first_disp_id is not None
    r_retry = runner.invoke(
        app,
        [
            "dispatch",
            "parallel-proj",
            "--task",
            "T-001",
            "--retry-of",
            first_disp_id,
            "--dry-run",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_retry.exit_code == 0, r_retry.stderr
    st = load_state(proj_dir)
    assert st["cards"]["T-001"]["retry_count"] == 1

    mock_data = json.loads((proj_dir / ".sdd" / "orca-mock.json").read_text(encoding="utf-8"))
    new_disp_id = st["cards"]["T-001"]["agent"]["dispatch"]
    assert mock_data["workers"][new_disp_id]["retryOf"] == first_disp_id

    events = read_events(proj_dir)
    assert any(
        e["action"] == "worker_retried" and e["card_id"] == "T-001" for e in events
    )

    # Verify live OrcaClient passes --retry-of flag
    monkeypatch.setenv("ORCA_CLI_COMMAND", "/mock/bin/orca")
    captured_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(
            cmd, 0, stdout=json.dumps({"dispatchId": "disp_live_retry"}), stderr=""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    live_client = OrcaClient()
    live_client.worker_start(
        task_id="orca_t_001", agent="claude", retry_of="disp_live_prev"
    )
    assert "--retry-of" in captured_cmds[0]
    assert "disp_live_prev" in captured_cmds[0]


def test_dispatch_refuses_when_budget_limit_reached(orca_review_project: Path) -> None:
    plan_to_orca(orca_review_project)
    state = load_state(orca_review_project)
    # Known cost already at pipeline budget_limit_usd (30.0) must block new dispatch.
    state["metrics"]["estimated_cost_usd"] = 30.0
    state["metrics"]["cost_unknown"] = False
    save_state(orca_review_project, state)

    with pytest.raises(StateError, match=r"budget_limit_usd \(\$30\.00\) reached"):
        dispatch_task(orca_review_project, "T-001", agent="codex")

    st = load_state(orca_review_project)
    assert st["metrics"]["workers_started"] == 0
    assert st["cards"]["T-001"].get("orca_status") != "dispatched"


def test_dispatch_tracks_cost_and_warns_at_budget_warn(
    orca_review_project: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory.cli import orca_client as orca_mod

    plan_to_orca(orca_review_project)
    monkeypatch.setattr(orca_mod, "_resolve_budget_thresholds", lambda: (1.0, 30.0))
    monkeypatch.setattr(orca_mod, "_resolve_default_worker_cost_usd", lambda: 1.25)

    result = dispatch_task(orca_review_project, "T-001", agent="codex")
    assert result["dispatch_cost_usd"] == 1.25
    assert result["estimated_cost_usd"] == 1.25
    assert "budget_warning" in result
    assert "budget_warn_usd ($1.00)" in result["budget_warning"]

    state = load_state(orca_review_project)
    assert state["metrics"]["workers_started"] == 1
    assert state["metrics"]["estimated_cost_usd"] == 1.25
    assert state["metrics"]["cost_unknown"] is True
    events = read_events(orca_review_project)
    assert any(
        e["action"] == "worker_dispatched" and "WARNING: budget_warn_usd" in e["message"]
        for e in events
    )


def test_dispatch_uses_orca_receipt_cost_when_present(
    orca_review_project: Path,
) -> None:
    plan_to_orca(orca_review_project)
    client = Mock()
    client.worker_list.return_value = []
    client.worker_start.return_value = {
        "dispatchId": "disp_costed",
        "costUsd": 2.5,
    }
    # Live path needs a non-dry run id; reuse dry-run dispatch path with injected client.
    result = dispatch_task(
        orca_review_project, "T-001", agent="claude", client=client,
    )
    assert result["dispatch_id"] == "disp_costed"
    assert result["dispatch_cost_usd"] == 2.5
    assert result["estimated_cost_usd"] == 2.5
    state = load_state(orca_review_project)
    assert state["metrics"]["estimated_cost_usd"] == 2.5
    assert state["metrics"]["cost_unknown"] is False


def test_orca_messaging_and_transcript_cli_dry_run_and_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj_dir = init_project("msg-proj", projects_dir=tmp_path)
    upsert_card(proj_dir, "T-001", card_type="task", column="in_progress", title="Auth API")
    DryRunOrcaClient(proj_dir).worker_start(task_id="orca_t_001", agent="codex")

    # 1. Dry-run CLI: send (--body), send (--body-file), ask, reply, worker-read
    r_send = runner.invoke(
        app,
        [
            "orca",
            "send",
            "msg-proj",
            "--to",
            "dispatch:disp_dry_001",
            "--subject",
            "Review notes",
            "--body",
            "Line 1\nLine 2",
            "--type",
            "status",
            "--task-id",
            "T-001",
            "--dispatch-id",
            "disp_dry_001",
            "--card-id",
            "T-001",
            "--dry-run",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_send.exit_code == 0, r_send.stderr
    sent_payload = json.loads(r_send.stdout)
    assert sent_payload["body"] == "Line 1\nLine 2"

    body_path = tmp_path / "msg.md"
    body_path.write_text("Broadcast message\nfrom file", encoding="utf-8")
    r_send_file = runner.invoke(
        app,
        [
            "orca",
            "send",
            "msg-proj",
            "--to",
            "@all",
            "--body-file",
            str(body_path),
            "--dry-run",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_send_file.exit_code == 0, r_send_file.stderr

    r_ask = runner.invoke(
        app,
        [
            "orca",
            "ask",
            "msg-proj",
            "--question",
            "Should PIN expire after 12h?",
            "--card-id",
            "T-001",
            "--dry-run",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_ask.exit_code == 0, r_ask.stderr
    ask_payload = json.loads(r_ask.stdout)
    ask_id = ask_payload["id"]

    r_reply = runner.invoke(
        app,
        [
            "orca",
            "reply",
            "msg-proj",
            "--id",
            ask_id,
            "--body",
            "Yes, <= 12h per NFR-003.",
            "--card-id",
            "T-001",
            "--dry-run",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_reply.exit_code == 0, r_reply.stderr
    reply_payload = json.loads(r_reply.stdout)
    assert reply_payload["replyTo"] == ask_id

    r_read = runner.invoke(
        app,
        [
            "orca",
            "worker-read",
            "msg-proj",
            "--dispatch",
            "disp_dry_001",
            "--source",
            "transcript",
            "--card-id",
            "T-001",
            "--dry-run",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_read.exit_code == 0, r_read.stderr
    read_payload = json.loads(r_read.stdout)
    assert read_payload["dispatchId"] == "disp_dry_001"
    assert read_payload["source"] == "transcript"
    assert len(read_payload["messages"]) >= 1

    mock_data = json.loads((proj_dir / ".sdd" / "orca-mock.json").read_text(encoding="utf-8"))
    assert len(mock_data["messages"]) == 4
    ask_rec = next(m for m in mock_data["messages"] if m["id"] == ask_id)
    assert ask_rec["status"] == "answered"

    events = read_events(proj_dir)
    actions = {e["action"] for e in events}
    assert {"orca_sent", "orca_asked", "orca_replied", "orca_worker_read"}.issubset(actions)

    # 2. Live OrcaClient wrappers: verify --body-file (never --body), --environment local --json, and cleanup
    state = load_state(proj_dir)
    state["orca_run_id"] = "run_messaging"
    save_state(proj_dir, state)
    monkeypatch.setenv("ORCA_CLI_COMMAND", "/mock/bin/orca")
    live_calls: list[dict[str, object]] = []

    def fake_live_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        if cmd[2] == "run-show":
            assert cmd[cmd.index("--id") + 1] == "run_messaging"
            return subprocess.CompletedProcess(cmd, 0, stdout='{"id":"run_messaging"}', stderr="")
        assert kwargs.get("encoding") == "utf-8"
        assert "--environment" in cmd and "local" in cmd
        assert "--json" in cmd
        assert "--body" not in cmd
        body_file_contents = None
        if "--body-file" in cmd:
            bf_idx = cmd.index("--body-file") + 1
            body_file_contents = Path(cmd[bf_idx]).read_text(encoding="utf-8")
        live_calls.append({"cmd": list(cmd), "body_file_contents": body_file_contents})
        sub = cmd[2]
        if sub == "send":
            out = json.dumps({"ok": True, "result": {"id": "msg_live_1"}})
        elif sub == "ask":
            out = json.dumps({"ok": True, "result": {"id": "ask_live_1"}})
        elif sub == "reply":
            out = json.dumps({"ok": True, "result": {"id": "rep_live_1"}})
        elif sub == "worker-read":
            out = json.dumps({"ok": True, "result": {"dispatchId": "disp_live_1", "output": "ok"}})
        else:
            out = json.dumps({"ok": True})
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_live_run)
    r_live_send = runner.invoke(
        app,
        [
            "orca",
            "send",
            "msg-proj",
            "--to",
            "dispatch:disp_live_1",
            "--body",
            "Multiline\nlive body",
            "--live",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_live_send.exit_code == 0, r_live_send.stderr
    assert live_calls[0]["body_file_contents"] == "Multiline\nlive body"
    # Temp body file was cleaned up after command completed
    bf_idx = live_calls[0]["cmd"].index("--body-file") + 1  # type: ignore[union-attr]
    assert not Path(live_calls[0]["cmd"][bf_idx]).exists()  # type: ignore[index]

    live_client = OrcaClient()
    assert live_client.ask_question("Question?")["id"] == "ask_live_1"
    assert live_client.reply_message("ask_live_1", body="Multiline\nreply")["id"] == "rep_live_1"
    assert live_client.worker_read("disp_live_1", source="auto")["output"] == "ok"
