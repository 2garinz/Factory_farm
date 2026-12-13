import base64

import pytest

from factory.cli.models import StateError
from factory.cli.specs_and_reviews import render_worker_spec
from factory.cli.state import _gate_snapshot, _initial_state, _ux_evidence, _verify_stage_exit, save_state
from test_state_machine import _VALID_QA_CHECKLIST, _write_stage_evidence


ROWS = """
| CHK-UX-001 | menu | primary | 360 | manual-ui | Ordered in 3 taps, receipt visible | pass | reports/ux/s.png |
| CHK-UX-002 | menu | primary | 1280 | e2e | Ordered by keyboard, receipt visible | pass | reports/ux/l.png |
| CHK-UX-003 | menu | recovery | 360 | e2e | Retried offline order without losing cart | pass | reports/ux/r.png |
"""


@pytest.fixture
def ui(tmp_path):
    root = tmp_path / ".sdd"
    (root / "reports/ux").mkdir(parents=True)
    (root / "ui").mkdir()
    state = _initial_state(tmp_path.name, "Example", "gated")
    state["ui_approval"] = {"status": "approved", "decisions": [
        {"group": "menu", "decision": "ui/choice.json"},
    ]}
    save_state(tmp_path, state)
    (root / "ui/choice.json").write_text('{"group":"menu","manifest_path":"ui/manifest.json"}')
    (root / "ui/manifest.json").write_text('{"breakpoints_px":[360,768,1280]}')
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
    for name in ("s", "l", "r"):
        (root / f"reports/ux/{name}.png").write_bytes(png)
    return state


def test_ui_qa_and_gate_snapshot(tmp_path, ui):
    for stage in ("spec", "qa", "sdd_audit", "report"):
        _write_stage_evidence(tmp_path, stage)
    with pytest.raises(StateError, match="CHK-UX"):
        _verify_stage_exit(tmp_path, ui, "qa")
    (tmp_path / ".sdd/reports/qa-checklist.md").write_text(_VALID_QA_CHECKLIST + ROWS, encoding="utf-8")
    _verify_stage_exit(tmp_path, ui, "qa")
    snapshot = _gate_snapshot(tmp_path, ui, "G3")
    assert {"reports/ux/r.png", "ui/choice.json", "ui/manifest.json"} <= snapshot["artifacts"].keys()
    assert ".sdd/ui/choice.json" in render_worker_spec(tmp_path, "qa").read_text(encoding="utf-8")


@pytest.mark.parametrize("old,new", [
    ("1280", "768"), ("recovery", "primary"), ("e2e", "feature"), ("pass", "fail"),
    ("r.png", "s.png"), ("r.png", "missing.png"), ("reports/ux/r.png", "ui/choice.json"),
    ("menu", "other"), ("CHK-UX-003", "CHK-UX-001"),
])
def test_ui_evidence_required(tmp_path, ui, old, new):
    with pytest.raises(StateError):
        _ux_evidence(tmp_path, ui, ROWS.replace(old, new))


def test_skipped_ui_requires_no_images(tmp_path):
    assert not _ux_evidence(tmp_path, {"ui_approval": {"status": "skipped"}}, "")
