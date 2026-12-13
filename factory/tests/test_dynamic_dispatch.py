from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from factory.cli import orca_client, specs_and_reviews
from factory.cli.main import app
from factory.cli.models import OrcaError, StateError
from factory.cli.specs_and_reviews import pick_reviewer
from factory.cli.state import _initial_state, load_state, save_state


@pytest.fixture
def product(tmp_path, monkeypatch):
    # These scenarios simulate account changes independently of the operator's allowlist.
    config = orca_client.load_pipeline_config()
    config["available_vendors"] = ["cursor", "antigravity", "claude", "codex"]
    monkeypatch.setattr(orca_client, "load_pipeline_config", lambda: config)
    monkeypatch.setattr(specs_and_reviews, "load_pipeline_config", lambda: config)
    root = tmp_path / "demo"
    state = _initial_state("demo", "Demo", "gated")
    state["orca_run_id"] = "run_live"
    state["cards"] = {"T-001": {"title": "Feature", "author_vendor": "cursor"}}
    save_state(root, state)
    monkeypatch.setenv("FACTORY_PROJECTS_DIR", str(tmp_path))
    monkeypatch.delenv("ORCA_RUN_ID", raising=False)
    return root


def accounts(*vendors):
    return {"probe_ok": True, "vendors": {v: {"available": True, "status": "ok"} for v in vendors}}


def launch(product, monkeypatch, snapshot, client, **kwargs):
    monkeypatch.setattr(orca_client, "probe_orca_vendors", lambda: snapshot)
    client.worker_list.return_value = []
    return orca_client.dispatch_task(product, live=True, probe=True, client=client, **kwargs)


@pytest.mark.parametrize("snapshot", [
    {"probe_ok": False, "error": "access denied"}, accounts(),
    {"probe_ok": True, "vendors": {"claude": {"available": True, "status": "unknown"}}},
])
def test_unverified_accounts_never_start(product, monkeypatch, snapshot):
    client = Mock()
    with pytest.raises(StateError, match="Orca"):
        launch(product, monkeypatch, snapshot, client, role="qa")
    client.worker_start.assert_not_called()


def test_unavailable_preference_and_planned_author_are_skipped(product, monkeypatch):
    client = Mock()
    client.worker_start.return_value = {"id": "d1"}
    monkeypatch.setattr(orca_client, "ensure_task_worktree",
                        lambda *a, **kw: {"branch": "feature", "worktree_path": str(product / "tree")})
    result = launch(product, monkeypatch, accounts("codex"), client, task_id="T-001", agent="claude")
    assert result["vendor"] == "codex"
    client.worker_start.assert_called_once()
    assert client.worker_start.call_args.kwargs["agent"] == "codex"
    assert load_state(product)["cards"]["T-001"]["author_vendor"] == "codex"


def test_stage_fallback_remembers_actual_author(product, monkeypatch):
    client = Mock()
    client.worker_start.side_effect = [OrcaError("quota"), {"id": "d2"}, {"id": "d3"}]
    snapshot = accounts("cursor", "claude", "codex")
    result = launch(product, monkeypatch, snapshot, client, role="analyst", agent="claude")
    assert result["vendor"] == "cursor"
    assert "**VENDOR:** cursor" in Path(result["spec_file"]).read_text(encoding="utf-8")
    launch(product, monkeypatch, snapshot, client, role="interrogator")
    assert [call.kwargs["agent"] for call in client.worker_start.call_args_list] == ["claude", "cursor", "codex"]
    state = load_state(product)
    assert list(state["cards"]) == ["T-001"]
    assert state["stage_vendors"] == {"analyst": "cursor", "interrogator": "codex"}
    assert state["degraded_vendors"] == ["claude"]


def test_only_remaining_provider_can_review_other_providers_work(product, monkeypatch):
    client = Mock()
    client.worker_start.return_value = {"id": "d1"}
    launch(product, monkeypatch, accounts("claude"), client, role="analyst")
    # Single-vendor pool: independence is waived (allow_same_vendor_when_pool_lt).
    same = launch(product, monkeypatch, accounts("claude"), client, role="interrogator")
    assert same["vendor"] == "claude"
    launch(product, monkeypatch, accounts("codex"), client, role="interrogator")
    assert pick_reviewer("claude", probe_result=accounts("codex")) == "codex"
    assert pick_reviewer("claude", probe_result=accounts("claude")) == "claude"
    assert client.worker_start.call_count == 3


def test_cli_dispatch_stage_without_card(product):
    runner = CliRunner()
    result = runner.invoke(app, ["dispatch", "demo", "--role", "qa", "--dry-run"])
    assert result.exit_code == 0, result.stderr
    assert "Dispatched qa" in result.stdout
    assert "stage_vendors" not in load_state(product)
    assert runner.invoke(app, ["dispatch", "demo", "--role", "developer"]).exit_code == 1


def test_retry_when_original_reviewer_is_offline(product, monkeypatch):
    state = load_state(product)
    state["cards"]["T-001"]["commit_sha"] = "a" * 40
    save_state(product, state)
    client = Mock()
    client.task_create.side_effect = [{"id": "review1"}, {"id": "review2"}]
    client.worker_start.side_effect = [{"id": "d1"}, {"id": "d2"}]
    launch(product, monkeypatch, accounts("claude"), client, task_id="T-001", role="reviewer")
    result = launch(product, monkeypatch, accounts("codex"), client, task_id="T-001",
                    role="reviewer", retry_of="d1")
    assert result["vendor"] == "codex"
    assert result["orca_task_id"] == "review2"
    assert load_state(product)["cards"]["T-001"]["review_round"] == 2


def test_ui_review_uses_actual_designer_after_account_change(product, monkeypatch):
    client = Mock()
    client.worker_start.side_effect = [{"id": "designer"}, {"id": "reviewer"}]
    launch(product, monkeypatch, accounts("codex"), client, role="ui_designer")
    result = launch(product, monkeypatch, accounts("cursor", "codex"), client, role="ui_reviewer")
    assert result["vendor"] == "cursor"
