"""Unit and CLI tests for SDD stage state machine, gates, cards, and events."""

from __future__ import annotations

import json
import subprocess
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
    upsert_card,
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


def test_auto_card_column_progression(tmp_path: Path) -> None:
    proj_dir = init_project("auto-cols", projects_dir=tmp_path)
    upsert_card(proj_dir, "E-01", card_type="epic", column="backlog", title="Main Epic")
    upsert_card(proj_dir, "E-BLK", card_type="epic", column="blocked", title="Blocked Epic")

    transition_stage(proj_dir, "intake", start=True)
    transition_stage(proj_dir, "intake", done=True)
    transition_stage(proj_dir, "spec", start=True)

    st = load_state(proj_dir)
    assert st["cards"]["E-01"]["column"] == "spec"
    assert st["cards"]["E-BLK"]["column"] == "blocked"

    # Also verify grill_me --start moves an epic in backlog -> spec
    upsert_card(proj_dir, "E-02", card_type="epic", column="backlog", title="Second Epic")
    transition_stage(proj_dir, "spec", done=True)
    transition_stage(proj_dir, "grill_me", start=True)
    assert load_state(proj_dir)["cards"]["E-02"]["column"] == "spec"
    transition_stage(proj_dir, "grill_me", done=True)

    for sid in ("design", "design_review", "decompose", "implement", "code_review"):
        transition_stage(proj_dir, sid, start=True)
        transition_stage(proj_dir, sid, done=True)

    upsert_card(proj_dir, "T-001", card_type="task", column="done", verdict="approve")
    upsert_card(proj_dir, "T-002", card_type="task", column="review", verdict="approve")
    upsert_card(proj_dir, "T-003", card_type="task", column="in_progress", verdict=None)

    transition_stage(proj_dir, "qa", start=True)
    st_qa = load_state(proj_dir)
    assert st_qa["cards"]["E-01"]["column"] == "testing"
    assert st_qa["cards"]["E-02"]["column"] == "testing"
    assert st_qa["cards"]["T-001"]["column"] == "testing"
    assert st_qa["cards"]["T-002"]["column"] == "testing"
    assert st_qa["cards"]["T-003"]["column"] == "in_progress"
    assert st_qa["cards"]["E-BLK"]["column"] == "blocked"
    transition_stage(proj_dir, "qa", done=True)

    transition_stage(proj_dir, "sdd_audit", start=True)
    st_audit = load_state(proj_dir)
    for cid in ("E-01", "E-02", "T-001", "T-002"):
        assert st_audit["cards"][cid]["column"] == "sdd_check"
    assert st_audit["cards"]["E-BLK"]["column"] == "blocked"

    transition_stage(proj_dir, "sdd_audit", done=True)
    st_audit_done = load_state(proj_dir)
    for cid in ("E-01", "E-02", "T-001", "T-002"):
        assert st_audit_done["cards"][cid]["column"] == "done"
    assert st_audit_done["cards"]["E-BLK"]["column"] == "blocked"

    # Also verify starting report moves any remaining sdd_check cards -> done
    upsert_card(proj_dir, "T-004", card_type="task", column="sdd_check", verdict="approve")
    transition_stage(proj_dir, "report", start=True)
    assert load_state(proj_dir)["cards"]["T-004"]["column"] == "done"

    events = read_events(proj_dir)
    moved_events = [e for e in events if e["action"] == "card_moved"]
    assert len(moved_events) >= 10


def test_gate_g3_release_git_tagging(tmp_path: Path) -> None:
    # 1. Non-git directory fails cleanly when --tag is supplied
    non_git_dir = tmp_path / "no-git-projects"
    init_project("no-git", projects_dir=non_git_dir)
    r_fail = runner.invoke(
        app,
        [
            "gate",
            "no-git",
            "G3",
            "--approve",
            "--tag",
            "v0.1.0",
            "--projects-dir",
            str(non_git_dir),
        ],
    )
    assert r_fail.exit_code != 0

    # 2. Real git repo tags release cleanly and prevents duplicate without --force-tag
    repo_dir = tmp_path / "git-repo"
    repo_dir.mkdir(parents=True)
    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "ci@factory-farm.ai"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Factory CI"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    projects_dir = repo_dir / "projects"
    proj_dir = init_project("rel-proj", projects_dir=projects_dir)
    subprocess.run(
        ["git", "add", "."],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "chore: init rel-proj"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )

    r_ok = runner.invoke(
        app,
        [
            "gate",
            "rel-proj",
            "G3",
            "--approve",
            "--tag",
            "v0.1.0",
            "--note",
            "Ship MVP",
            "--projects-dir",
            str(projects_dir),
        ],
    )
    assert r_ok.exit_code == 0, r_ok.stderr
    assert "release_tag=v0.1.0" in r_ok.stdout

    st = load_state(proj_dir)
    assert st["release_tag"] == "v0.1.0"
    assert st["gates"]["G3"]["release_tag"] == "v0.1.0"
    assert st["gates"]["G3"]["status"] == "approved"

    tag_list = subprocess.run(
        ["git", "tag", "-l"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.splitlines()
    assert "v0.1.0" in tag_list

    tag_obj = subprocess.run(
        ["git", "cat-file", "-p", "v0.1.0"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert "Release rel-proj v0.1.0 (Gate G3 approved)" in tag_obj

    events = read_events(proj_dir)
    assert any(e["action"] == "release_tagged" and "v0.1.0" in e["message"] for e in events)

    # Duplicate tag fails without --force-tag
    r_dup = runner.invoke(
        app,
        [
            "gate",
            "rel-proj",
            "G3",
            "--approve",
            "--tag",
            "v0.1.0",
            "--projects-dir",
            str(projects_dir),
        ],
    )
    assert r_dup.exit_code != 0

    # Succeeds with --force-tag
    r_force = runner.invoke(
        app,
        [
            "gate",
            "rel-proj",
            "G3",
            "--approve",
            "--tag",
            "v0.1.0",
            "--force-tag",
            "--projects-dir",
            str(projects_dir),
        ],
    )
    assert r_force.exit_code == 0, r_force.stderr
