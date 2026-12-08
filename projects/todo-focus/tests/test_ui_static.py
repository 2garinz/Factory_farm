"""Static UI, bundle budget, XSS safety, and Vanilla ESM behavior tests.

Traceability coverage:
- REQ-001 (AC-001.1, AC-001.2, AC-001.4): Task form (create/edit), CSV tag split, empty date -> null.
- REQ-002 (AC-002.1, AC-002.2, AC-002.3): Filters bar (status/tag/q) and empty-state reset button.
- REQ-003 (AC-003.1, AC-003.2, AC-003.4): Fixed 1500s Pomodoro timer, localStorage, client_session_id, auto-reset.
- REQ-004 (AC-004.1, AC-004.3): Markdown export query omitting empty dates, preview/copy/download=1.
- REQ-005 (AC-005.1, AC-005.2, AC-005.3): Responsive 360px-1440px UI, no min= on dates, textContent XSS safety, error banner.
- NFR-001, NFR-002: Static payload <= 100 KB and zero external CDN/HTTP links.
"""

from __future__ import annotations

from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

STATIC_DIR = Path(__file__).resolve().parents[1] / "src" / "todo_focus" / "static"
MAX_STATIC_BYTES = 102_400


class _HtmlStructureParser(HTMLParser):
    """Collect tags, attributes, and IDs from index.html without third-party parsers."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict[str, str | None]] = []
        self.scripts: list[dict[str, str | None]] = []
        self.inputs: list[dict[str, str | None]] = []
        self.selects: list[dict[str, str | None]] = []
        self.elements_by_id: dict[str, tuple[str, dict[str, str | None]]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        elem_id = attr_map.get("id")
        if elem_id:
            self.elements_by_id[elem_id] = (tag, attr_map)
        if tag == "link":
            self.links.append(attr_map)
        elif tag == "script":
            self.scripts.append(attr_map)
        elif tag == "input":
            self.inputs.append(attr_map)
        elif tag == "select":
            self.selects.append(attr_map)


def _read_static(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def test_NFR_001_NFR_002_AC_005_1_static_bundle_size_and_zero_external_urls() -> None:
    """Verify static assets exist, stay <= 100 KB total, and contain zero external URLs (NFR-001, NFR-002, AC-005.1)."""
    required_files = ["index.html", "styles.css", "app.js"]
    for filename in required_files:
        path = STATIC_DIR / filename
        assert path.is_file(), f"Missing static file: {path}"

    all_files = [p for p in STATIC_DIR.rglob("*") if p.is_file()]
    total_bytes = sum(len(p.read_bytes()) for p in all_files)
    assert 0 < total_bytes <= MAX_STATIC_BYTES, f"Static bundle {total_bytes}B exceeds {MAX_STATIC_BYTES}B"

    for path in all_files:
        content = path.read_text(encoding="utf-8")
        assert "http://" not in content.lower(), f"Disallowed http:// found in {path.name}"
        assert "https://" not in content.lower(), f"Disallowed https:// found in {path.name}"

    html = _read_static("index.html")
    parser = _HtmlStructureParser()
    parser.feed(html)

    assert any(
        link.get("rel") == "stylesheet" and link.get("href") == "/styles.css"
        for link in parser.links
    )
    assert any(
        script.get("type") == "module" and script.get("src") == "/app.js"
        for script in parser.scripts
    )


def test_REQ_001_REQ_004_AC_005_1_html_structure_date_inputs_and_responsive_css() -> None:
    """Verify date inputs lack min=, no timer duration selector exists, and CSS supports 360-1440px (REQ-001, REQ-003, REQ-004, AC-005.1)."""
    html = _read_static("index.html")
    css = _read_static("styles.css")
    parser = _HtmlStructureParser()
    parser.feed(html)

    date_inputs = [inp for inp in parser.inputs if inp.get("type") == "date"]
    date_ids = {inp.get("id") for inp in date_inputs}
    assert date_ids == {"task-deadline", "export-from", "export-to"}
    for inp in date_inputs:
        assert "min" not in inp, f"<input type='date'> {inp.get('id')} must not set min="

    for required_id in (
        "error-banner",
        "timer-card",
        "timer-display",
        "timer-pause-btn",
        "timer-resume-btn",
        "timer-reset-btn",
        "task-form",
        "task-title",
        "task-priority",
        "task-deadline",
        "task-tags",
        "filters-form",
        "filter-status",
        "filter-tag",
        "filter-q",
        "filter-reset-btn",
        "tasks-empty",
        "empty-reset-filters-btn",
        "tasks-list",
        "export-form",
        "export-tag",
        "export-from",
        "export-to",
        "export-preview-btn",
        "export-copy-btn",
        "export-download-btn",
        "export-preview",
    ):
        assert required_id in parser.elements_by_id, f"Missing element #{required_id}"

    assert parser.elements_by_id["error-banner"][1].get("role") == "alert"

    # REQ-003: no user-configurable duration selector/input in the UI.
    for elem in [*parser.inputs, *parser.selects]:
        elem_id = (elem.get("id") or "").lower()
        elem_name = (elem.get("name") or "").lower()
        assert "duration" not in elem_id and "duration" not in elem_name

    # AC-005.1: responsive CSS rules & overflow protection across 360px..1440px.
    assert "box-sizing: border-box" in css
    assert "@media" in css
    assert "max-width: 760px" in css
    assert "min-width: 761px" in css
    assert "max-width: 100%" in css
    assert "overflow-x: clip" in css or "overflow-x: hidden" in css
    assert "overflow-wrap: anywhere" in css

    # Ensure no fixed min-width > 320px that would break 360px mobile viewports.
    for match in re.finditer(r"min-width\s*:\s*(\d+)px", css):
        px_val = int(match.group(1))
        if "@media" not in css[max(0, match.start() - 25) : match.start()]:
            assert px_val <= 320, f"Fixed min-width {px_val}px can overflow 360px screens"


def test_REQ_005_AC_005_2_safe_dom_rendering_without_unsafe_html_sinks() -> None:
    """Verify app.js renders user data via textContent/createTextNode without unsafe HTML sinks (REQ-005, AC-005.2, NFR-002)."""
    js = _read_static("app.js")
    assert "textContent" in js
    assert "createTextNode" in js
    assert "replaceChildren" in js

    for forbidden in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function(",
    ):
        assert forbidden not in js, f"Unsafe DOM/JS sink {forbidden!r} must not appear in app.js"


def test_REQ_001_REQ_002_REQ_004_client_api_contracts() -> None:
    """Verify tag splitting, empty deadline -> null, filter params, and Markdown download=1 contract (REQ-001, REQ-002, REQ-004)."""
    js = _read_static("app.js")
    assert '.split(",")' in js
    assert "/api/tasks" in js
    assert "/api/export/markdown" in js
    assert '"download", "1"' in js
    assert "navigator.clipboard" in js
    assert "normalizeDeadlineInput" in js


def test_REQ_003_AC_003_1_AC_003_2_AC_005_3_pomodoro_and_error_handling_structure() -> None:
    """Verify fixed 1500s timer, localStorage persistence, client_session_id, and 404/409/done/delete resets (REQ-003, AC-003.1, AC-003.2, AC-005.3)."""
    js = _read_static("app.js")
    assert "FOCUS_DURATION_SEC = 1500" in js
    assert "localStorage" in js
    assert "client_session_id" in js
    assert "duration_sec: FOCUS_DURATION_SEC" in js
    assert "/focus-sessions" in js
    assert "isSubmittingSession" in js
    assert "err.status === 404 || err.status === 409" in js
    assert "reconcileTimerWithTasks" in js
    assert "showError" in js


def test_REQ_001_to_REQ_005_node_esm_syntax_and_pure_helpers() -> None:
    """Validate app.js ES module syntax and pure helper logic via Node.js when available (REQ-001..REQ-005, AC-001.4, AC-003.2, AC-004.3)."""
    node_bin = shutil.which("node")
    if node_bin is None:
        return

    app_js = STATIC_DIR / "app.js"
    syntax_proc = subprocess.run(
        [node_bin, "--check", str(app_js)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert syntax_proc.returncode == 0, f"node --check failed: {syntax_proc.stderr}"

    script = """
import assert from "node:assert/strict";

const mod = await import(process.env.TODO_FOCUS_APP_URL);

// REQ-001, AC-001.4: comma tag splitting and deadline normalization
assert.deepEqual(
  mod.parseTagsInput("  Work   Team , , work, <img src=x onerror='window.__xss=2'> "),
  ["Work Team", "work", "<img src=x onerror='window.__xss=2'>"]
);
assert.equal(mod.normalizeDeadlineInput(""), null);
assert.equal(mod.normalizeDeadlineInput("  "), null);
assert.equal(mod.normalizeDeadlineInput("2025-01-15"), "2025-01-15");

// REQ-002, AC-002.1..AC-002.3: task query omits empty tag/q
assert.equal(mod.buildTasksQuery({ status: "overdue", tag: "  ", q: "" }), "/api/tasks?status=overdue");
assert.equal(
  mod.buildTasksQuery({ status: "active", tag: "work", q: "отчёт" }),
  "/api/tasks?status=active&tag=work&q=%D0%BE%D1%82%D1%87%D1%91%D1%82"
);

// REQ-004, AC-004.3: export query omits empty tag/from/to and adds download=1
assert.equal(mod.buildExportQuery({ tag: "", from: "", to: "", download: false }), "/api/export/markdown");
assert.equal(
  mod.buildExportQuery({ tag: "client", from: "", to: "2026-12-08", download: true }),
  "/api/export/markdown?tag=client&to=2026-12-08&download=1"
);

// REQ-003, AC-003.1, AC-003.2: fixed 1500s timer lifecycle & auto-reset
assert.equal(mod.FOCUS_DURATION_SEC, 1500);
assert.equal(mod.formatCountdown(1500), "25:00");
assert.equal(mod.formatCountdown(65), "01:05");
assert.equal(mod.formatCountdown(-5), "00:00");

const t0 = 1_700_000_000_000;
const timer = mod.createTimerState({ id: 7, title: "Write tests" }, t0, "uuid-abc");
assert.equal(timer.taskId, 7);
assert.equal(timer.clientSessionId, "uuid-abc");
assert.equal(timer.remainingSec, 1500);
assert.equal(mod.computeRemainingSec(timer, t0 + 5000), 1495);

const paused = mod.pauseTimerState(timer, t0 + 10000);
assert.equal(paused.status, "paused");
assert.equal(paused.remainingSec, 1490);
assert.equal(mod.computeRemainingSec(paused, t0 + 99999), 1490);

const resumed = mod.resumeTimerState(paused, t0 + 20000);
assert.equal(resumed.status, "running");
assert.equal(mod.computeRemainingSec(resumed, t0 + 25000), 1485);

// Reconciliation clears timer on done or missing task (unfiltered), keeps on filtered miss
assert.equal(mod.reconcileTimerWithTasks(resumed, [{ id: 7, status: "done", title: "Write tests" }], true), null);
assert.equal(mod.reconcileTimerWithTasks(resumed, [{ id: 8, status: "active", title: "Other" }], true), null);
assert.equal(mod.reconcileTimerWithTasks(resumed, [{ id: 8, status: "active", title: "Other" }], false).taskId, 7);

// AC-005.3: error details normalized cleanly
const details = mod.extractErrorDetails({ message: "Bad input", fieldErrors: { deadline: "Invalid date" } });
assert.equal(details.message, "Bad input");
assert.deepEqual(details.fieldEntries, [["deadline", "Invalid date"]]);

console.log(JSON.stringify({ ok: true }));
"""
    eval_proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", script],
        env={**os.environ, "TODO_FOCUS_APP_URL": app_js.resolve().as_uri()},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert eval_proc.returncode == 0, f"Node ESM helper test failed: {eval_proc.stderr}"
    assert json.loads(eval_proc.stdout.strip()) == {"ok": True}
