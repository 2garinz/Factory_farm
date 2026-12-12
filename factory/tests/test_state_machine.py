"""Unit and CLI tests for SDD stage state machine, gates, cards, and events."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from factory.cli.main import app
from factory.cli.models import KANBAN_COLUMNS, STAGE_IDS, StateError, utc_now_iso
from factory.cli.state import (
    init_project,
    load_state,
    read_events,
    save_state,
    transition_stage,
    update_gate,
    upsert_card,
)


runner = CliRunner()


_FIXTURE_ARTIFACTS = {
    "spec": ("01-spec.md", """# Spec: Stage gate example

## 1. Context and Goals
Keep an item.
## 2. Personas
Owner.
## 3. Functional Requirements
### REQ-001 Keep an item [MUST]
- AC-001.1 Given an item When it is saved Then it persists
## 4. Non-Functional Requirements
### NFR-001 Storage — save data within 100 ms
## 5. Out of Scope
Cloud.
## 6. Assumptions
Local.
## 7. Glossary
Item — a stored record.
## 8. Changelog
Version 1.
"""),
    "grill_me": ("02-questions.md", "# Round Summary\n- **Open `blocker` questions:** 0\n"),
    "design": ("03-design.md", "# Design\n- Store -> REQ-001\n## ADR-001 Local filesystem\n"),
    "design_review": ("reviews/design-r1.md", "# Review — reviewer: antigravity, author: claude\nVerdict: approve\n"),
    "decompose": ("04-tasks.yaml", """epics:
  - id: E-01
    title: Item storage
    reqs: [REQ-001]
    tasks:
      - id: T-001
        title: Save item
        reqs: [REQ-001]
        acs: [AC-001.1]
        deps: []
        size: S
        dod: [Test passes]
        owns: [src/store.py]
        subtasks: []
"""),
    "qa": (
        "reports/test-report.md",
        "# Test Report\nOverall Status: pass\nChecklist: `.sdd/reports/qa-checklist.md`\n",
    ),
    "sdd_audit": ("reports/sdd-audit.md", "# Audit\nVerdict: compliant\n"),
    "report": ("reports/final-report.md", "# Final report\n"),
}
_VALID_QA_CHECKLIST = """# QA Checklist

- **Status:** executed

## 2. AC Checklist (functional behavior)

| ID | Check ID | REQ | Priority | Given / When / Then (short) | Method | Planned UI path / feature scenario | Result | Evidence |
|---|---|---|---|---|---|---|---|---|
| CHK-AC-001 | AC-001.1 | REQ-001 | MUST | item saves | feature | save flow | pass | test-report |
"""
_STAGE_GATES = {"grill_me": "G1", "design_review": "G2"}


def _write_stage_evidence(project: Path, stage: str) -> None:
    if stage in _FIXTURE_ARTIFACTS:
        relative, content = _FIXTURE_ARTIFACTS[stage]
        (project / ".sdd" / relative).write_text(content, encoding="utf-8")
    if stage == "intake" and not any(c["type"] == "epic" for c in load_state(project)["cards"].values()):
        upsert_card(project, "E-01", card_type="epic")
    elif stage in {"implement", "code_review"}:
        upsert_card(project, "T-001", card_type="task", author_vendor="claude", reviewer_vendor="codex")
        state = load_state(project)
        task = state["cards"]["T-001"]
        task["commit_sha"] = "a" * 40
        if stage == "code_review":
            task.update(verdict="approve", merged_commit="b" * 40)
        save_state(project, state)
    elif stage == "qa":
        (project / ".sdd" / "reports" / "qa-checklist.md").write_text(
            _VALID_QA_CHECKLIST, encoding="utf-8"
        )
    elif stage == "sdd_audit":
        reports = project / "reports"
        reports.mkdir(exist_ok=True)
        (reports / "junit.xml").write_text(
            '<testsuite><testcase name="test_REQ-001_AC-001.1"/></testsuite>', encoding="utf-8"
        )
        checklist = project / ".sdd" / "reports" / "qa-checklist.md"
        if not checklist.is_file():
            checklist.write_text(_VALID_QA_CHECKLIST, encoding="utf-8")
    elif stage == "report":
        (project / ".sdd/reports/final-report.html").write_text("<html>Final report</html>", encoding="utf-8")


def _skip_ui_approval(project: Path, *, reason: str = "test: no visible UI") -> None:
    """Record explicit G-UI skip so design --start can proceed in fixtures."""
    state = load_state(project)
    state["ui_approval"] = {
        "status": "skipped",
        "reason": reason,
        "updated_at": utc_now_iso(),
    }
    save_state(project, state)


def _finish_stage(project: Path, stage: str) -> None:
    _write_stage_evidence(project, stage)
    transition_stage(project, stage, done=True)
    if stage in _STAGE_GATES:
        update_gate(project, _STAGE_GATES[stage], approve=True)
    if stage == "grill_me":
        _skip_ui_approval(project)


def _advance_until(project: Path, target: str) -> None:
    for stage in STAGE_IDS:
        transition_stage(project, stage, start=True)
        if stage == target:
            break
        _finish_stage(project, stage)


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
    assert events[0]["action"] == "project_initialized"
    assert any(e["action"] == "project_repo_ready" for e in events)
    assert (proj_dir / ".git").exists()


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

        _write_stage_evidence(proj_dir, sid)
        r_done = runner.invoke(
            app,
            [
                "stage",
                "linear-proj",
                sid,
                "--done",
                "--projects-dir",
                str(tmp_path),
            ],
        )
        assert r_done.exit_code == 0, f"done {sid} failed: {r_done.stderr}"
        if sid in _STAGE_GATES:
            update_gate(proj_dir, _STAGE_GATES[sid], approve=True)
        if sid == "grill_me":
            _skip_ui_approval(proj_dir)

    state = load_state(proj_dir)
    assert state["current_stage"] == "report"
    for sid in STAGE_IDS:
        rec = state["stages"][sid]
        assert rec["status"] == "done"
        assert rec["started_at"] is not None
        assert rec["completed_at"] is not None
        assert rec["duration_sec"] is not None
        assert rec["duration_sec"] >= 0.0
        if sid in _FIXTURE_ARTIFACTS:
            assert rec["artifact"] == _FIXTURE_ARTIFACTS[sid][0]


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
    _advance_until(proj_dir, "design")
    _finish_stage(proj_dir, "design")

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

    _advance_until(proj_dir, from_stage)

    for attempt in range(max_loops):
        if from_stage == "code_review":
            upsert_card(proj_dir, "T-001", verdict="changes_requested", review_round=attempt + 1)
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
        _finish_stage(proj_dir, to_stage)
        for sid in STAGE_IDS[to_idx + 1 : from_idx]:
            transition_stage(proj_dir, sid, start=True)
            _finish_stage(proj_dir, sid)
        transition_stage(proj_dir, from_stage, start=True)

    # Next loopback must exceed max_loops and fail with exit code != 0
    if from_stage == "code_review":
        upsert_card(proj_dir, "T-001", verdict="changes_requested", review_round=max_loops + 1)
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
    _advance_until(proj_dir, "implement")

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
    _advance_until(proj_dir, "grill_me")
    _write_stage_evidence(proj_dir, "grill_me")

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
    transition_stage(proj_dir, "grill_me", done=True)
    _skip_ui_approval(proj_dir)
    transition_stage(proj_dir, "design", start=True)
    _finish_stage(proj_dir, "design")
    transition_stage(proj_dir, "design_review", start=True)
    _write_stage_evidence(proj_dir, "design_review")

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


def test_stages_reject_missing_evidence_and_unapproved_gate(tmp_path: Path) -> None:
    """Spec lint and human Gate G1 are prerequisites to design."""
    project = init_project("guarded", projects_dir=tmp_path)
    _advance_until(project, "spec")
    with pytest.raises(StateError, match="01-spec"):
        transition_stage(project, "spec", done=True)
    _finish_stage(project, "spec")
    transition_stage(project, "grill_me", start=True)
    _write_stage_evidence(project, "grill_me")
    transition_stage(project, "grill_me", done=True)
    with pytest.raises(StateError, match="G1 must be approved"):
        transition_stage(project, "design", start=True)
    update_gate(project, "G1", reject=True)
    with pytest.raises(StateError, match="G1 must be approved"):
        transition_stage(project, "design", start=True)
    update_gate(project, "G1", approve=True)
    with pytest.raises(StateError, match="never assessed"):
        transition_stage(project, "design", start=True)
    _skip_ui_approval(project)
    transition_stage(project, "design", start=True)


def test_design_start_requires_explicit_ui_disposition(tmp_path: Path) -> None:
    """G-UI: ui_approval None blocks design; skipped allows; pending blocks."""
    project = init_project("ui-gate", projects_dir=tmp_path)
    _advance_until(project, "grill_me")
    _finish_stage(project, "grill_me")
    # _finish_stage(grill_me) already skipped UI; clear it to simulate forgetful Coordinator
    state = load_state(project)
    state["ui_approval"] = None
    save_state(project, state)

    with pytest.raises(StateError, match="never assessed"):
        transition_stage(project, "design", start=True)

    state = load_state(project)
    state["ui_approval"] = {"status": "pending", "updated_at": utc_now_iso()}
    save_state(project, state)
    with pytest.raises(StateError, match="G-UI is pending"):
        transition_stage(project, "design", start=True)

    _skip_ui_approval(project)
    transition_stage(project, "design", start=True)
    assert load_state(project)["stages"]["design"]["status"] == "in_progress"


def test_loopback_to_spec_resets_ui_approval(tmp_path: Path) -> None:
    """Critical #2: sdd_audit->spec / grill_me->spec clear ui_approval and invalidate G-UI."""
    project = init_project("ui-loop-reset", projects_dir=tmp_path)
    _advance_until(project, "sdd_audit")
    assert load_state(project)["ui_approval"] is not None

    transition_stage(project, "sdd_audit", loop_to="spec")
    state = load_state(project)
    assert state["ui_approval"] is None
    assert any(
        e["action"] == "gate_invalidated" and "G-UI" in e["message"]
        for e in read_events(project)
    )

    # Re-walk to design: G1 was invalidated; after re-approval design still needs ui skip/require
    _finish_stage(project, "spec")
    transition_stage(project, "grill_me", start=True)
    _write_stage_evidence(project, "grill_me")
    transition_stage(project, "grill_me", done=True)
    update_gate(project, "G1", approve=True)
    with pytest.raises(StateError, match="never assessed"):
        transition_stage(project, "design", start=True)

    # grill_me->spec also resets a prior disposition
    _skip_ui_approval(project)
    transition_stage(project, "grill_me", loop_to="spec")
    assert load_state(project)["ui_approval"] is None
    _finish_stage(project, "spec")
    transition_stage(project, "grill_me", start=True)
    _write_stage_evidence(project, "grill_me")
    transition_stage(project, "grill_me", done=True)
    update_gate(project, "G1", approve=True)
    with pytest.raises(StateError, match="never assessed"):
        transition_stage(project, "design", start=True)


def test_design_review_loopback_preserves_ui_approval(tmp_path: Path) -> None:
    """Loopback to design (after grill_me) must not clear ui_approval."""
    project = init_project("ui-loop-keep", projects_dir=tmp_path)
    _advance_until(project, "design_review")
    before = load_state(project)["ui_approval"]
    assert before is not None
    transition_stage(project, "design_review", loop_to="design")
    assert load_state(project)["ui_approval"] == before


def test_approved_ui_requires_nonempty_decisions(tmp_path: Path) -> None:
    """Major #2: approved with empty decisions blocks design."""
    project = init_project("ui-empty-dec", projects_dir=tmp_path)
    _advance_until(project, "grill_me")
    _finish_stage(project, "grill_me")
    state = load_state(project)
    state["ui_approval"] = {
        "status": "approved",
        "decisions": [],
        "updated_at": utc_now_iso(),
    }
    save_state(project, state)
    with pytest.raises(StateError, match="decisions list is empty"):
        transition_stage(project, "design", start=True)


def test_ui_skip_rejects_empty_reason(tmp_path: Path) -> None:
    """Major #2: factory ui skip requires a non-empty --reason."""
    init_project("ui-skip-reason", projects_dir=tmp_path)
    res = runner.invoke(
        app,
        ["ui", "skip", "ui-skip-reason", "--reason", "   ", "--projects-dir", str(tmp_path)],
    )
    assert res.exit_code != 0
    detail = " ".join(
        part
        for part in (
            res.stderr or "",
            res.stdout or "",
            str(res.exception or ""),
        )
        if part
    ).lower()
    assert "reason" in detail


def test_ui_commands_error_exit_and_global_projects_dir(tmp_path: Path) -> None:
    """Major #2: ui_* prints Error: on FactoryError; honors global --projects-dir."""
    missing = runner.invoke(
        app,
        ["--projects-dir", str(tmp_path), "ui", "status", "no-such-ui-proj"],
    )
    assert missing.exit_code == 1
    err_blob = f"{missing.stderr or ''}{missing.stdout or ''}"
    assert "Error:" in err_blob

    init_project("ui-global-dir", projects_dir=tmp_path)
    skip = runner.invoke(
        app,
        [
            "--projects-dir",
            str(tmp_path),
            "ui",
            "skip",
            "ui-global-dir",
            "--reason",
            "API-only MVP",
        ],
    )
    assert skip.exit_code == 0, skip.stdout + (skip.stderr or "")
    state = load_state(tmp_path / "ui-global-dir")
    assert state["ui_approval"]["status"] == "skipped"
    assert state["ui_approval"]["reason"] == "API-only MVP"


def test_g3_snapshot_includes_qa_checklist_hash(tmp_path: Path) -> None:
    """G3 artifact snapshot hashes reports/qa-checklist.md when present."""
    from factory.cli.state import _gate_snapshot

    project = init_project("g3-checklist-snap", projects_dir=tmp_path, autonomy="autonomous")
    _advance_until(project, "report")
    _finish_stage(project, "report")
    state = load_state(project)
    snap = _gate_snapshot(project, state, "G3")
    assert "reports/qa-checklist.md" in snap["artifacts"]
    assert "reports/final-report.html" in snap["artifacts"]


def test_changed_spec_stales_gates_and_spec_loopback_clears_them(tmp_path: Path) -> None:
    project = init_project("stale", projects_dir=tmp_path, autonomy="autonomous")
    _advance_until(project, "sdd_audit")
    spec = project / ".sdd/01-spec.md"
    spec.write_text(spec.read_text(encoding="utf-8") + "\n- Changed assumptions", encoding="utf-8")
    _write_stage_evidence(project, "sdd_audit")
    with pytest.raises(StateError, match="G1 approval is stale"):
        transition_stage(project, "sdd_audit", done=True)
    transition_stage(project, "sdd_audit", loop_to="spec")
    state = load_state(project)
    assert state["gates"]["G1"]["status"] == state["gates"]["G2"]["status"] == "pending"
    assert read_events(project)[-1]["action"] == "gate_invalidated"
    approved = [event for event in read_events(project) if event["action"] == "gate_approved"]
    assert {event["role"] for event in approved} == {"coordinator"}


def test_autonomous_gate_checks_current_round_blockers(tmp_path: Path) -> None:
    project = init_project("current-blockers", projects_dir=tmp_path, autonomy="autonomous")
    _advance_until(project, "grill_me")
    questions = project / ".sdd/02-questions.md"
    text = "# Grill-me R1\n- **Open `blocker` questions:** 3\n"
    questions.write_text(text, encoding="utf-8")
    with pytest.raises(StateError, match="unresolved blocker"):
        update_gate(project, "G1", approve=True)
    questions.write_text(
        text + "# Grill-me R2\n- Q-001 was a blocker and is now closed.\n- Open blocker count: 0\n",
        encoding="utf-8",
    )
    transition_stage(project, "grill_me", done=True)
    update_gate(project, "G1", approve=True)
    _skip_ui_approval(project)
    transition_stage(project, "design", start=True)


def test_grill_me_done_rejects_open_blockers_before_round_limit(tmp_path: Path) -> None:
    project = init_project("grill-blockers-early", projects_dir=tmp_path)
    _advance_until(project, "grill_me")
    questions = project / ".sdd/02-questions.md"
    questions.write_text(
        "# Grill-me R1\n- **Open `blocker` questions:** 2\n"
        "## Assumptions from unresolved blockers\n- Premature assumption\n",
        encoding="utf-8",
    )
    with pytest.raises(StateError, match="unresolved blocker"):
        transition_stage(project, "grill_me", done=True)


def test_grill_me_done_allows_assumptions_after_round_limit(tmp_path: Path) -> None:
    project = init_project("grill-assumptions-exit", projects_dir=tmp_path)
    _advance_until(project, "grill_me")
    questions = project / ".sdd/02-questions.md"
    questions.write_text(
        "# Grill-me R1\n- Open blocker count: 1\n"
        "# Grill-me R2\n- Open blocker count: 1\n"
        "# Grill-me R3\n- Open blocker count: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(StateError, match="not recorded as assumptions"):
        transition_stage(project, "grill_me", done=True)
    questions.write_text(
        "# Grill-me R1\n- **Open `blocker` questions:** 2\n"
        "# Grill-me R2\n- **Open `blocker` questions:** 1\n"
        "# Grill-me R3\n- **Open `blocker` questions:** 1\n"
        "## Assumptions from unresolved blockers\n"
        "- Q-009 treated as assumption after max rounds\n"
        "- Open blockers converted to assumptions: 1\n",
        encoding="utf-8",
    )
    state = transition_stage(project, "grill_me", done=True)
    assert state["stages"]["grill_me"]["status"] == "done"


def test_grill_me_done_allows_assumptions_when_loop_count_at_max(tmp_path: Path) -> None:
    project = init_project("grill-loop-cap-exit", projects_dir=tmp_path)
    _advance_until(project, "grill_me")
    state = load_state(project)
    state["loop_counts"] = {"grill_me->spec": 3}
    save_state(project, state)
    questions = project / ".sdd/02-questions.md"
    questions.write_text(
        "# Grill-me R4\n- **Open `blocker` questions:** 2\n"
        "- Open blockers converted to assumptions: 2\n",
        encoding="utf-8",
    )
    state = transition_stage(project, "grill_me", done=True)
    assert state["stages"]["grill_me"]["status"] == "done"


def test_live_approval_requires_decision_from_orca(tmp_path: Path) -> None:
    project = init_project("live-receipt", projects_dir=tmp_path)
    state = load_state(project)
    state["orca_run_id"] = "run_live_receipt"
    save_state(project, state)
    _advance_until(project, "grill_me")
    _write_stage_evidence(project, "grill_me")
    transition_stage(project, "grill_me", done=True)
    client = Mock()
    client.gate_create.return_value = {"id": "gate_real"}
    client.gate_list.return_value = [{"id": "gate_real", "status": "pending"}]
    update_gate(project, "G1", create=True, live=True, task_id="task_real", orca_client=client)
    with pytest.raises(StateError, match="awaiting resolution"):
        update_gate(project, "G1", approve=True, live=True, orca_client=client)
    with pytest.raises(StateError, match="different Orca execution mode"):
        update_gate(project, "G1", approve=True, local=True)
    client.gate_list.return_value = [{"id": "gate_real", "status": "resolved", "resolution": "approve"}]
    state = update_gate(project, "G1", approve=True, live=True, orca_client=client)
    client.gate_resolve.assert_not_called()
    assert state["gates"]["G1"]["orca_receipt"]["resolution"] == "approve"
    assert read_events(project)[-1]["role"] == "orca"


def test_live_run_approve_without_orca_gate_id_fails(tmp_path: Path) -> None:
    """orca_run_id present + approve without receipt is fail-closed (even without --live)."""
    project = init_project("live-no-receipt", projects_dir=tmp_path)
    _advance_until(project, "grill_me")
    _write_stage_evidence(project, "grill_me")
    transition_stage(project, "grill_me", done=True)
    state = load_state(project)
    state["orca_run_id"] = "run_live_abc123"
    save_state(project, state)

    with pytest.raises(StateError, match="missing orca_gate_id"):
        update_gate(project, "G1", approve=True)

    # --local escape hatch still allows pilot-style local approve
    approved = update_gate(project, "G1", approve=True, local=True)
    assert approved["gates"]["G1"]["status"] == "approved"
    assert approved["gates"]["G1"].get("orca_gate_id") is None
    assert approved["gates"]["G1"]["decision_source"] == "local"


def test_live_create_stores_orca_gate_id(tmp_path: Path) -> None:
    """Live create (inferred from orca_run_id) must call gate-create and persist the ID."""
    project = init_project("live-create-id", projects_dir=tmp_path)
    _advance_until(project, "grill_me")
    _write_stage_evidence(project, "grill_me")
    transition_stage(project, "grill_me", done=True)
    state = load_state(project)
    state["orca_run_id"] = "run_live_create"
    save_state(project, state)

    client = Mock()
    client.gate_create.return_value = {"id": "gate_from_orca"}
    # No explicit live=True — inferred from orca_run_id
    out = update_gate(
        project, "G1", create=True, task_id="task_real", orca_client=client
    )
    client.gate_create.assert_called_once()
    gate = out["gates"]["G1"]
    assert gate["orca_gate_id"] == "gate_from_orca"
    assert gate["orca_mode"] == "live"
    assert gate["created_at"] is not None
    assert gate["status"] == "pending"


def test_dry_run_run_id_still_allows_local_approve(tmp_path: Path) -> None:
    """Simulated run_dry_* IDs must not force live gate receipts."""
    project = init_project("dry-local-gate", projects_dir=tmp_path)
    _advance_until(project, "grill_me")
    _write_stage_evidence(project, "grill_me")
    transition_stage(project, "grill_me", done=True)
    state = load_state(project)
    state["orca_run_id"] = "run_dry_001"
    save_state(project, state)

    out = update_gate(project, "G1", approve=True)
    assert out["gates"]["G1"]["status"] == "approved"
    assert out["gates"]["G1"].get("orca_gate_id") is None
    assert out["gates"]["G1"]["decision_source"] == "local"


def test_review_loop_limits_are_independent(tmp_path: Path) -> None:
    project = init_project("independent-loops", projects_dir=tmp_path)
    _advance_until(project, "code_review")
    for tid, round_no in (("T-001", 1), ("T-001", 2), ("T-001", 3), ("T-002", 1)):
        upsert_card(project, tid, verdict="changes_requested", review_round=round_no)
        transition_stage(project, "code_review", loop_to="implement")
        _finish_stage(project, "implement")
        transition_stage(project, "code_review", start=True)
    cards = load_state(project)["cards"]
    assert cards["T-001"]["review_returns"] == 3
    assert cards["T-002"]["review_returns"] == 1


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
    _finish_stage(proj_dir, "spec")
    transition_stage(proj_dir, "grill_me", start=True)
    assert load_state(proj_dir)["cards"]["E-02"]["column"] == "spec"
    _finish_stage(proj_dir, "grill_me")

    for sid in ("design", "design_review", "decompose", "implement", "code_review"):
        transition_stage(proj_dir, sid, start=True)
        _finish_stage(proj_dir, sid)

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
    _finish_stage(proj_dir, "qa")

    transition_stage(proj_dir, "sdd_audit", start=True)
    st_audit = load_state(proj_dir)
    for cid in ("E-01", "E-02", "T-001", "T-002"):
        assert st_audit["cards"][cid]["column"] == "sdd_check"
    assert st_audit["cards"]["E-BLK"]["column"] == "blocked"

    _finish_stage(proj_dir, "sdd_audit")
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
    # G3 --tag writes the annotated tag into the product repository (projects/<slug>).
    projects_dir = tmp_path / "projects"
    proj_dir = init_project("rel-proj", projects_dir=projects_dir, create_remote=False)
    with pytest.raises(StateError, match="only active during report"):
        update_gate(proj_dir, "G3", approve=True, tag="v0.1.0")
    _advance_until(proj_dir, "report")
    _finish_stage(proj_dir, "report")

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
        cwd=str(proj_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.splitlines()
    assert "v0.1.0" in tag_list

    tag_obj = subprocess.run(
        ["git", "cat-file", "-p", "v0.1.0"],
        cwd=str(proj_dir),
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
