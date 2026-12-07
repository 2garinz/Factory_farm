"""Unit and CLI tests for SDD stage state machine, gates, cards, and events."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from factory.cli.main import app
from factory.cli.models import KANBAN_COLUMNS, STAGE_IDS, StateError
from factory.cli.state import (
    init_project,
    load_state,
    read_events,
    transition_stage,
)


runner = CliRunner()


def test_version_command() -> None:
    res = runner.invoke(app, ["version"])
    assert res.exit_code == 0
    assert "0.1.0" in res.stdout


def test_init_creates_structure_and_initial_state(tmp_path: Path) -> None:
    res = runner.invoke(
        app,
        [
            "init",
            "demo-app",
            "--title",
            "Demo App",
            "--autonomy",
            "gated",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert res.exit_code == 0, res.stderr

    proj_dir = tmp_path / "demo-app"
    assert (proj_dir / ".sdd" / "00-brief.md").is_file()
    assert (proj_dir / ".sdd" / "state.json").is_file()
    assert (proj_dir / ".sdd" / "events.jsonl").is_file()
    for sub in ("reviews", "reports", "specs"):
        assert (proj_dir / ".sdd" / sub).is_dir()
    assert (proj_dir / "src").is_dir()
    assert (proj_dir / "tests").is_dir()

    state = load_state(proj_dir)
    assert state["project"] == "demo-app"
    assert state["title"] == "Demo App"
    assert state["autonomy"] == "gated"
    assert state["current_stage"] == "intake"
    assert list(state["stages"].keys()) == list(STAGE_IDS)
    assert all(s["status"] == "pending" for s in state["stages"].values())
    assert state["gates"]["G1"]["mode"] == "human"
    assert state["gates"]["G2"]["mode"] == "human"
    assert state["gates"]["G3"]["mode"] == "human"

    events = read_events(proj_dir)
    assert len(events) == 1
    assert events[0]["action"] == "project_initialized"


def test_init_reads_pipeline_yaml_default_and_autonomous_modes(tmp_path: Path) -> None:
    # Default autonomy comes from factory/pipeline.yaml (which has nested autonomy.default: gated)
    proj_default = init_project("auto-default", projects_dir=tmp_path)
    assert load_state(proj_default)["autonomy"] == "gated"

    proj_auto = init_project("auto-mode", projects_dir=tmp_path, autonomy="autonomous")
    st_auto = load_state(proj_auto)
    assert st_auto["autonomy"] == "autonomous"
    assert st_auto["gates"]["G1"]["mode"] == "auto"
    assert st_auto["gates"]["G2"]["mode"] == "auto"
    assert st_auto["gates"]["G3"]["mode"] == "human"


def test_init_rejects_duplicate_unless_force(tmp_path: Path) -> None:
    res1 = runner.invoke(app, ["init", "dup-proj", "--projects-dir", str(tmp_path)])
    assert res1.exit_code == 0

    res2 = runner.invoke(app, ["init", "dup-proj", "--projects-dir", str(tmp_path)])
    assert res2.exit_code != 0

    res3 = runner.invoke(
        app, ["init", "dup-proj", "--force", "--projects-dir", str(tmp_path)]
    )
    assert res3.exit_code == 0


def test_full_linear_stage_progression(tmp_path: Path) -> None:
    proj_dir = init_project("linear-proj", projects_dir=tmp_path)

    for sid in STAGE_IDS:
        r_start = runner.invoke(
            app,
            [
                "stage",
                "linear-proj",
                sid,
                "--start",
                "--projects-dir",
                str(tmp_path),
            ],
        )
        assert r_start.exit_code == 0, f"start {sid} failed: {r_start.stderr}"

        r_done = runner.invoke(
            app,
            [
                "stage",
                "linear-proj",
                sid,
                "--done",
                "--artifact",
                f"{sid}.md",
                "--projects-dir",
                str(tmp_path),
            ],
        )
        assert r_done.exit_code == 0, f"done {sid} failed: {r_done.stderr}"

    state = load_state(proj_dir)
    assert state["current_stage"] == "report"
    for sid in STAGE_IDS:
        rec = state["stages"][sid]
        assert rec["status"] == "done"
        assert rec["started_at"] is not None
        assert rec["completed_at"] is not None
        assert rec["duration_sec"] is not None
        assert rec["duration_sec"] >= 0.0
        assert rec["artifact"] == f"{sid}.md"


def test_illegal_stage_transitions_rejected(tmp_path: Path) -> None:
    proj_dir = init_project("bad-trans", projects_dir=tmp_path)

    # Cannot start spec before intake is done
    res = runner.invoke(
        app, ["stage", "bad-trans", "spec", "--start", "--projects-dir", str(tmp_path)]
    )
    assert res.exit_code != 0

    # Cannot complete intake before starting it
    res_done = runner.invoke(
        app, ["stage", "bad-trans", "intake", "--done", "--projects-dir", str(tmp_path)]
    )
    assert res_done.exit_code != 0

    # Advance through design
    for sid in ("intake", "spec", "grill_me", "design"):
        transition_stage(proj_dir, sid, start=True)
        transition_stage(proj_dir, sid, done=True)

    # Cannot skip design_review directly to decompose
    with pytest.raises(StateError):
        transition_stage(proj_dir, "decompose", start=True)

    # Unknown stage fails cleanly
    res_unk = runner.invoke(
        app, ["stage", "bad-trans", "nonexistent", "--start", "--projects-dir", str(tmp_path)]
    )
    assert res_unk.exit_code != 0


@pytest.mark.parametrize(
    ("from_stage", "to_stage", "max_loops"),
    [
        ("grill_me", "spec", 3),
        ("design_review", "design", 2),
        ("code_review", "implement", 3),
        ("qa", "implement", 5),
        ("sdd_audit", "implement", 2),
        ("sdd_audit", "spec", 2),
    ],
)
def test_allowed_loopbacks_and_max_limits(
    tmp_path: Path, from_stage: str, to_stage: str, max_loops: int
) -> None:
    slug = f"loop-{from_stage}-{to_stage}"
    proj_dir = init_project(slug, projects_dir=tmp_path)

    from_idx = STAGE_IDS.index(from_stage)
    to_idx = STAGE_IDS.index(to_stage)

    # Advance linearly up to from_stage (in_progress)
    for sid in STAGE_IDS[:from_idx]:
        transition_stage(proj_dir, sid, start=True)
        transition_stage(proj_dir, sid, done=True)
    transition_stage(proj_dir, from_stage, start=True)

    for attempt in range(max_loops):
        res = runner.invoke(
            app,
            [
                "stage",
                slug,
                from_stage,
                "--loop-to",
                to_stage,
                "--projects-dir",
                str(tmp_path),
            ],
        )
        assert res.exit_code == 0, f"loop {attempt + 1} failed: {res.stderr}"
        # Walk back up to from_stage
        transition_stage(proj_dir, to_stage, done=True)
        for sid in STAGE_IDS[to_idx + 1 : from_idx]:
            transition_stage(proj_dir, sid, start=True)
            transition_stage(proj_dir, sid, done=True)
        transition_stage(proj_dir, from_stage, start=True)

    # Next loopback must exceed max_loops and fail with exit code != 0
    res_exceeded = runner.invoke(
        app,
        [
            "stage",
            slug,
            from_stage,
            "--loop-to",
            to_stage,
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert res_exceeded.exit_code != 0
    assert "exceeded" in res_exceeded.stderr.lower()


def test_illegal_loopback_rejected(tmp_path: Path) -> None:
    proj_dir = init_project("bad-loop", projects_dir=tmp_path)
    for sid in ("intake", "spec", "grill_me", "design", "design_review", "decompose", "implement"):
        transition_stage(proj_dir, sid, start=True)
        if sid != "implement":
            transition_stage(proj_dir, sid, done=True)

    res = runner.invoke(
        app,
        [
            "stage",
            "bad-loop",
            "implement",
            "--loop-to",
            "spec",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert res.exit_code != 0


def test_gates_create_approve_reject(tmp_path: Path) -> None:
    proj_dir = init_project("gate-proj", projects_dir=tmp_path)

    r_create = runner.invoke(
        app,
        [
            "gate",
            "gate-proj",
            "G1",
            "--create",
            "--note",
            "Please approve spec",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_create.exit_code == 0

    r_approve = runner.invoke(
        app,
        [
            "gate",
            "gate-proj",
            "G1",
            "--approve",
            "--note",
            "Looks great",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_approve.exit_code == 0

    r_reject = runner.invoke(
        app,
        [
            "gate",
            "gate-proj",
            "G2",
            "--reject",
            "--note",
            "Needs ADR update",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_reject.exit_code == 0

    state = load_state(proj_dir)
    assert state["gates"]["G1"]["status"] == "approved"
    assert state["gates"]["G2"]["status"] == "rejected"

    r_bad = runner.invoke(
        app, ["gate", "gate-proj", "G9", "--approve", "--projects-dir", str(tmp_path)]
    )
    assert r_bad.exit_code != 0


def test_card_add_update_subtasks_and_events(tmp_path: Path) -> None:
    proj_dir = init_project("cards-proj", projects_dir=tmp_path)

    r_add = runner.invoke(
        app,
        [
            "card",
            "add",
            "cards-proj",
            "T-001",
            "--column",
            "ready",
            "--type",
            "task",
            "--title",
            "Auth API",
            "--author-vendor",
            "claude",
            "--reqs",
            "REQ-001,REQ-002",
            "--acs",
            "AC-001.1",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_add.exit_code == 0, r_add.stderr

    r_upd = runner.invoke(
        app,
        [
            "card",
            "update",
            "cards-proj",
            "T-001",
            "--column",
            "changes_requested",
            "--reviewer-vendor",
            "codex",
            "--review-round",
            "1",
            "--verdict",
            "changes_requested",
            "--subtask",
            "T-001.1=done",
            "--subtask",
            "T-001.2=in_progress",
            "--artifact",
            "reviews/T-001-r1.md",
            "--agent-role",
            "reviewer",
            "--agent-vendor",
            "codex",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_upd.exit_code == 0, r_upd.stderr

    # Verify all 10 columns are accepted
    for col in KANBAN_COLUMNS:
        r_col = runner.invoke(
            app,
            [
                "card",
                "update",
                "cards-proj",
                "T-001",
                "--column",
                col,
                "--projects-dir",
                str(tmp_path),
            ],
        )
        assert r_col.exit_code == 0

    r_bad_col = runner.invoke(
        app,
        [
            "card",
            "update",
            "cards-proj",
            "T-001",
            "--column",
            "invalid_col",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_bad_col.exit_code != 0

    r_ev = runner.invoke(
        app,
        [
            "event",
            "cards-proj",
            "--action",
            "custom_note",
            "--message",
            "Reviewed edge cases",
            "--card-id",
            "T-001",
            "--role",
            "reviewer",
            "--vendor",
            "codex",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r_ev.exit_code == 0

    state = load_state(proj_dir)
    card = state["cards"]["T-001"]
    assert card["review_round"] == 1
    assert card["verdict"] == "changes_requested"
    assert card["subtasks"]["T-001.1"]["status"] == "done"
    assert card["subtasks"]["T-001.2"]["status"] == "in_progress"
    assert "reviews/T-001-r1.md" in card["artifacts"]
    assert card["agent"] == {"role": "reviewer", "vendor": "codex"}

    events = read_events(proj_dir)
    assert any(e["action"] == "custom_note" and e["card_id"] == "T-001" for e in events)


def test_projects_dir_env_var_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACTORY_PROJECTS_DIR", str(tmp_path))
    res = runner.invoke(app, ["init", "env-isolated"])
    assert res.exit_code == 0
    assert (tmp_path / "env-isolated" / ".sdd" / "state.json").is_file()
    raw = json.loads((tmp_path / "env-isolated" / ".sdd" / "state.json").read_text(encoding="utf-8"))
    assert raw["project"] == "env-isolated"


def test_projects_dir_global_option_before_subcommand(tmp_path: Path) -> None:
    res = runner.invoke(app, ["--projects-dir", str(tmp_path), "init", "global-opt"])
    assert res.exit_code == 0
    assert (tmp_path / "global-opt" / ".sdd" / "state.json").is_file()
