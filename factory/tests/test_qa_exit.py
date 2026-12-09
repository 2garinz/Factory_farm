"""Focused unit tests for QA / sdd_audit exit enforcement of qa-checklist.md."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.cli.models import StateError
from factory.cli.state import init_project, transition_stage

from test_state_machine import (
    _VALID_QA_CHECKLIST,
    _advance_until,
    _finish_stage,
    _write_stage_evidence,
)


def _write_qa_pair(
    project: Path,
    *,
    checklist: str,
    report: str = (
        "# Test Report\nOverall Status: pass\nChecklist: `.sdd/reports/qa-checklist.md`\n"
    ),
) -> None:
    reports = project / ".sdd" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "qa-checklist.md").write_text(checklist, encoding="utf-8")
    (reports / "test-report.md").write_text(report, encoding="utf-8")


def test_qa_exit_happy_path_with_executed_checklist(tmp_path: Path) -> None:
    project = init_project("qa-happy", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    _write_qa_pair(project, checklist=_VALID_QA_CHECKLIST)
    transition_stage(project, "qa", done=True)


def test_qa_exit_rejects_missing_checklist(tmp_path: Path) -> None:
    project = init_project("qa-missing", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    (project / ".sdd" / "reports" / "test-report.md").write_text(
        "# Test Report\nOverall Status: pass\nChecklist: `.sdd/reports/qa-checklist.md`\n",
        encoding="utf-8",
    )
    with pytest.raises(StateError, match=r"qa-checklist|Missing"):
        transition_stage(project, "qa", done=True)


def test_qa_exit_rejects_pending_must_ac_rows(tmp_path: Path) -> None:
    project = init_project("qa-pending", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    checklist = _VALID_QA_CHECKLIST.replace("| pass |", "| pending |", 1)
    _write_qa_pair(project, checklist=checklist)
    with pytest.raises(StateError, match=r"pass/passed|pending"):
        transition_stage(project, "qa", done=True)


@pytest.mark.parametrize(
    "bad_result",
    ["fail", "blocked", "", "n/a", "N/A"],
)
def test_qa_exit_rejects_non_pass_must_ac_results(
    tmp_path: Path, bad_result: str
) -> None:
    project = init_project(
        f"qa-result-{bad_result or 'empty'}".replace("/", "-"),
        projects_dir=tmp_path,
        create_remote=False,
    )
    _advance_until(project, "qa")
    replacement = f"| {bad_result} |" if bad_result else "|  |"
    checklist = _VALID_QA_CHECKLIST.replace("| pass |", replacement, 1)
    _write_qa_pair(project, checklist=checklist)
    with pytest.raises(StateError, match=r"pass/passed|Result"):
        transition_stage(project, "qa", done=True)


def test_qa_exit_rejects_missing_must_ac_from_spec(tmp_path: Path) -> None:
    project = init_project("qa-missing-ac", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    # Spec fixture has AC-001.1; checklist covers a different AC only.
    checklist = """# QA Checklist

- **Status:** executed

## 2. AC Checklist (functional behavior)

| ID | Check ID | REQ | Priority | Given / When / Then (short) | Method | Planned UI path / feature scenario | Result | Evidence |
|---|---|---|---|---|---|---|---|---|
| CHK-AC-999 | AC-999.1 | REQ-999 | MUST | unrelated | feature | nowhere | pass | none |
"""
    _write_qa_pair(project, checklist=checklist)
    with pytest.raises(StateError, match=r"missing MUST|AC-001\.1"):
        transition_stage(project, "qa", done=True)


def test_qa_exit_accepts_backtick_wrapped_method(tmp_path: Path) -> None:
    project = init_project("qa-backtick", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    checklist = _VALID_QA_CHECKLIST.replace("| feature |", "| `e2e` |", 1)
    _write_qa_pair(project, checklist=checklist)
    transition_stage(project, "qa", done=True)


def test_qa_exit_accepts_bold_backtick_method(tmp_path: Path) -> None:
    """Cells like **`e2e`** must clean to e2e (bold stripped before backticks)."""
    project = init_project("qa-bold-bt", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    checklist = _VALID_QA_CHECKLIST.replace("| feature |", "| **`e2e`** |", 1)
    _write_qa_pair(project, checklist=checklist)
    transition_stage(project, "qa", done=True)


def test_qa_exit_ignores_ac_ids_in_evidence_column(tmp_path: Path) -> None:
    """A SHOULD row that mentions AC-001.1 only in Evidence must not count as coverage."""
    project = init_project("qa-evidence-ac", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    checklist = """# QA Checklist

- **Status:** executed

## 2. AC Checklist (functional behavior)

| ID | Check ID | REQ | Priority | Given / When / Then (short) | Method | Planned UI path / feature scenario | Result | Evidence |
|---|---|---|---|---|---|---|---|---|
| CHK-AC-999 | AC-999.1 | REQ-999 | SHOULD | unrelated | feature | nowhere | pass | mentions AC-001.1 casually |
"""
    _write_qa_pair(project, checklist=checklist)
    with pytest.raises(StateError, match=r"missing MUST|AC-001\.1"):
        transition_stage(project, "qa", done=True)


def test_qa_exit_rejects_placeholder_method_list(tmp_path: Path) -> None:
    project = init_project("qa-placeholder", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    checklist = _VALID_QA_CHECKLIST.replace(
        "| feature |", "| manual-ui / e2e / feature |", 1
    )
    _write_qa_pair(project, checklist=checklist)
    with pytest.raises(StateError, match=r"functional method|placeholder"):
        transition_stage(project, "qa", done=True)


def test_qa_exit_rejects_unit_only_must_ac_method(tmp_path: Path) -> None:
    project = init_project("qa-unit", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    checklist = _VALID_QA_CHECKLIST.replace("| feature |", "| unit |", 1)
    _write_qa_pair(project, checklist=checklist)
    with pytest.raises(StateError, match=r"functional method|unit"):
        transition_stage(project, "qa", done=True)


def test_qa_exit_rejects_draft_checklist_status(tmp_path: Path) -> None:
    project = init_project("qa-draft", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    checklist = _VALID_QA_CHECKLIST.replace("Status:** executed", "Status:** draft", 1)
    _write_qa_pair(project, checklist=checklist)
    with pytest.raises(StateError, match=r"Status: executed"):
        transition_stage(project, "qa", done=True)


def test_qa_exit_rejects_test_report_without_checklist_mention(tmp_path: Path) -> None:
    project = init_project("qa-no-mention", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    _write_qa_pair(
        project,
        checklist=_VALID_QA_CHECKLIST,
        report="# Test Report\nOverall Status: pass\nNo checklist reference here.\n",
    )
    with pytest.raises(StateError, match=r"qa-checklist"):
        transition_stage(project, "qa", done=True)


def test_sdd_audit_exit_rejects_unit_only_checklist(tmp_path: Path) -> None:
    project = init_project("audit-unit", projects_dir=tmp_path, create_remote=False)
    _advance_until(project, "qa")
    _write_qa_pair(project, checklist=_VALID_QA_CHECKLIST)
    _finish_stage(project, "qa")
    transition_stage(project, "sdd_audit", start=True)
    _write_stage_evidence(project, "sdd_audit")
    checklist = project / ".sdd" / "reports" / "qa-checklist.md"
    checklist.write_text(
        _VALID_QA_CHECKLIST.replace("| feature |", "| unit |", 1),
        encoding="utf-8",
    )
    with pytest.raises(StateError, match=r"functional method|unit"):
        transition_stage(project, "sdd_audit", done=True)
