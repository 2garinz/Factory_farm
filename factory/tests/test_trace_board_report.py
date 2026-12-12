"""Tests for traceability, board sync/export/HTTP/SSE server, metrics, and reporting."""

from __future__ import annotations

import json
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

from typer.testing import CliRunner

from factory.cli.board_server import create_board_server
from factory.cli.board_sync import export_board_snapshot, sync_board
from factory.cli.main import app
from factory.cli.models import KANBAN_COLUMNS
from factory.cli.reporting import generate_report
from factory.cli.state import init_project, load_state, save_state


runner = CliRunner()


def _seed_trace_project(proj_dir: Path) -> None:
    (proj_dir / ".sdd" / "01-spec.md").write_text(
        """# Spec: Trace App v1

## 1. Context & Goals
Test traceability end-to-end.

## 3. Functional Requirements
### REQ-001 Create item [MUST]
Stores items cleanly.
- AC-001.1 Given valid title When saving Then item persists

### REQ-002 Delete item [MUST]
Removes items cleanly.
- AC-002.1 Given existing item When deleting Then item is removed

### REQ-003 Export CSV [SHOULD]
Optional export.
- AC-003.1 Given items When exporting Then CSV downloads

## 4. Non-Functional Requirements
### NFR-001 Latency — p95 < 100 ms
""",
        encoding="utf-8",
    )
    (proj_dir / ".sdd" / "04-tasks.yaml").write_text(
        """epics:
  - id: E-01
    title: Items
    reqs: [REQ-001, REQ-002]
    tasks:
      - id: T-001
        title: Item CRUD
        reqs: [REQ-001, REQ-002]
        acs: [AC-001.1, AC-002.1]
        size: M
        deps: []
        owns: ["src/**", "tests/**"]
        dod: ["tests green"]
        subtasks: []
""",
        encoding="utf-8",
    )
    (proj_dir / "src" / "items.py").write_text(
        '"""Implements REQ-001 and REQ-002."""\ndef save_item():\n    return True\n',
        encoding="utf-8",
    )
    (proj_dir / "tests" / "test_items.py").write_text(
        '"""Covers AC-001.1 and REQ-002."""\ndef test_ac_001_1():\n    pass\n',
        encoding="utf-8",
    )


def test_traceability_vitest_junit_and_strict_mode(tmp_path: Path) -> None:
    proj_dir = init_project("trace-proj", projects_dir=tmp_path)
    _seed_trace_project(proj_dir)

    # Without reports: REQ-001/REQ-002 are linked, REQ-003 is missing; --strict fails!
    r_no_rep = runner.invoke(
        app, ["trace", "trace-proj", "--projects-dir", str(tmp_path)]
    )
    assert r_no_rep.exit_code == 0
    trace_json = json.loads(
        (proj_dir / ".sdd" / "reports" / "traceability.json").read_text(encoding="utf-8")
    )
    by_id = {r["id"]: r for r in trace_json["requirements"]}
    assert by_id["REQ-001"]["status"] == "linked"
    assert by_id["REQ-002"]["status"] == "linked"
    assert by_id["REQ-003"]["status"] == "missing"

    r_no_rep_strict = runner.invoke(
        app, ["trace", "trace-proj", "--strict", "--projects-dir", str(tmp_path)]
    )
    assert r_no_rep_strict.exit_code == 1

    # Add Vitest JSON (AC-001.1 passed -> infers REQ-001 passed) + JUnit XML (REQ-002 failed)
    reports_dir = proj_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "vitest.json").write_text(
        json.dumps(
            {
                "testResults": [
                    {
                        "assertionResults": [
                            {
                                "fullName": "Items AC-001.1 persists valid item",
                                "title": "AC-001.1 persists valid item",
                                "status": "passed",
                            }
                        ]
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (reports_dir / "junit.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuite name="pytest" tests="1" failures="1">
  <testcase classname="tests.test_items" name="test_REQ_002_delete">
    <failure message="AssertionError">failed</failure>
  </testcase>
</testsuite>
""",
        encoding="utf-8",
    )

    r_fail = runner.invoke(
        app, ["trace", "trace-proj", "--strict", "--projects-dir", str(tmp_path)]
    )
    assert r_fail.exit_code == 1
    trace_fail = json.loads(
        (proj_dir / ".sdd" / "reports" / "traceability.json").read_text(encoding="utf-8")
    )
    by_id_fail = {r["id"]: r for r in trace_fail["requirements"]}
    assert by_id_fail["REQ-001"]["status"] == "passed"
    assert by_id_fail["REQ-002"]["status"] == "failed"
    assert by_id_fail["REQ-003"]["status"] == "missing"

    # Fix junit.xml so REQ-002 passes -> --strict exits 0 even though SHOULD REQ-003 is missing
    (reports_dir / "junit.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuite name="pytest" tests="1" failures="0">
  <testcase classname="tests.test_items" name="test_REQ-002_delete" />
</testsuite>
""",
        encoding="utf-8",
    )
    r_pass = runner.invoke(
        app, ["trace", "trace-proj", "--strict", "--projects-dir", str(tmp_path)]
    )
    assert r_pass.exit_code == 0, r_pass.stderr


def test_traceability_git_commits_integration(tmp_path: Path) -> None:
    proj_dir = init_project("git-trace", projects_dir=tmp_path)
    _seed_trace_project(proj_dir)

    git_init = subprocess.run(
        ["git", "init"],
        cwd=str(proj_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if git_init.returncode != 0:
        return

    subprocess.run(
        ["git", "config", "user.email", "ci@example.com"],
        cwd=str(proj_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "CI Bot"],
        cwd=str(proj_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    subprocess.run(
        ["git", "add", "."],
        cwd=str(proj_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "feat(REQ-001): add item persistence"],
        cwd=str(proj_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )

    res = runner.invoke(
        app, ["trace", "git-trace", "--json", "--projects-dir", str(tmp_path)]
    )
    assert res.exit_code == 0
    payload = json.loads(res.stdout)
    req1 = next(r for r in payload["requirements"] if r["id"] == "REQ-001")
    assert any("REQ-001" in c for c in req1["commits"])


def test_board_sync_metrics_and_export_snapshot(tmp_path: Path) -> None:
    proj_dir = init_project("board-proj", projects_dir=tmp_path)
    _seed_trace_project(proj_dir)

    # Inject </script> inside 01-spec.md to verify XSS/HTML script tag escaping in snapshot
    spec_p = proj_dir / ".sdd" / "01-spec.md"
    spec_p.write_text(
        spec_p.read_text(encoding="utf-8") + "\n\nNote: literal </script><script>alert(1)</script>\n",
        encoding="utf-8",
    )
    (proj_dir / ".sdd" / "reviews" / "T-001-r1.md").write_text(
        "# Review T-001 round 1\nVerdict: changes_requested\n",
        encoding="utf-8",
    )

    runner.invoke(
        app,
        [
            "card",
            "add",
            "board-proj",
            "T-001",
            "--column",
            "done",
            "--title",
            "Item CRUD",
            "--author-vendor",
            "claude",
            "--reviewer-vendor",
            "codex",
            "--review-round",
            "2",
            "--verdict",
            "approve",
            "--subtask",
            "T-001.1=done",
            "--subtask",
            "T-001.2=pending",
            "--artifact",
            "reviews/T-001-r1.md",
            "--reqs",
            "REQ-001",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    runner.invoke(
        app,
        [
            "card",
            "add",
            "board-proj",
            "BUG-001",
            "--type",
            "bug",
            "--column",
            "in_progress",
            "--title",
            "Fix delete edge case",
            "--author-vendor",
            "antigravity",
            "--agent-role",
            "qa",
            "--agent-vendor",
            "antigravity",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    runner.invoke(
        app,
        [
            "card",
            "add",
            "board-proj",
            "GAP-001",
            "--type",
            "gap",
            "--column",
            "blocked",
            "--title",
            "Missing CSV spec",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    runner.invoke(
        app,
        [
            "event",
            "board-proj",
            "--action",
            "changes_requested",
            "--message",
            "Round 1 requested changes",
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
    st = load_state(proj_dir)
    st["metrics"]["estimated_cost_usd"] = 3.25
    save_state(proj_dir, st)

    board = sync_board(proj_dir)
    for key in (
        "project",
        "title",
        "updated_at",
        "autonomy",
        "orca_run_id",
        "current_stage",
        "stages",
        "gates",
        "columns",
        "cards",
        "reqs",
        "workers",
        "events",
        "metrics",
    ):
        assert key in board

    assert [c["id"] for c in board["columns"]] == list(KANBAN_COLUMNS)
    assert isinstance(board["cards"], list) and len(board["cards"]) == 3
    assert isinstance(board["stages"], list) and len(board["stages"]) == 11
    assert isinstance(board["gates"], list) and len(board["gates"]) == 3

    # ui_approval synthesizes G-UI into the board gates list
    st = load_state(proj_dir)
    st["ui_approval"] = {
        "status": "skipped",
        "reason": "board sync G-UI exposure",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    save_state(proj_dir, st)
    board_with_gui = sync_board(proj_dir)
    gate_ids = [g["id"] for g in board_with_gui["gates"]]
    assert gate_ids == ["G1", "G-UI", "G2", "G3"]
    gui = next(g for g in board_with_gui["gates"] if g["id"] == "G-UI")
    assert gui["status"] == "skipped"
    assert "board sync G-UI" in (gui.get("note") or "")

    m = board["metrics"]
    assert m["total_cards"] == 3
    assert m["done_cards"] == 1
    assert m["total_subtasks"] == 2
    assert m["done_subtasks"] == 1
    assert m["review_rounds_total"] == 2
    assert m["changes_requested_count"] == 1
    assert m["bugs_found"] == 1
    assert m["gaps_found"] == 1
    assert m["estimated_cost_usd"] == 3.25
    assert isinstance(m["vendor_activity"]["claude"], int)
    assert len(m["cross_reviews"]) == 1

    # Export snapshot using real factory/board UI
    snap_path = export_board_snapshot(proj_dir)
    assert snap_path.is_file()
    snap_html = snap_path.read_text(encoding="utf-8")
    assert "window.__FACTORY_SNAPSHOT__" in snap_html
    assert r"<\/script><script>alert(1)<\/script>" in snap_html
    assert "<script>alert(1)</script>" not in snap_html
    assert "reviews/T-001-r1.md" in snap_html

    # Also test fallback snapshot export when board_ui_dir has no index.html
    fallback_snap = export_board_snapshot(proj_dir, board_ui_dir=tmp_path / "empty-ui")
    assert fallback_snap.is_file()
    assert "window.__FACTORY_SNAPSHOT__" in fallback_snap.read_text(encoding="utf-8")


def test_board_server_routes_security_and_sse(tmp_path: Path) -> None:
    proj_dir = init_project("srv-proj", projects_dir=tmp_path)
    _seed_trace_project(proj_dir)
    (proj_dir / ".sdd" / "reviews" / "T-001-r1.md").write_text(
        "# Review T-001\nVerdict: approve\n", encoding="utf-8"
    )
    (tmp_path / "secret.txt").write_text("TOP SECRET", encoding="utf-8")
    sync_board(proj_dir)

    server, stop_event = create_board_server(proj_dir, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(f"{base}/") as resp:
            assert resp.status == 200
            assert "Factory Farm" in resp.read().decode("utf-8")

        with urllib.request.urlopen(f"{base}/styles.css") as resp:
            assert resp.status == 200
            assert len(resp.read().decode("utf-8")) > 0

        with urllib.request.urlopen(f"{base}/app.js") as resp:
            assert resp.status == 200
            assert "CANONICAL_COLUMNS" in resp.read().decode("utf-8")

        with urllib.request.urlopen(f"{base}/sample-board.json") as resp:
            assert resp.status == 200
            assert "coffee-memory" in resp.read().decode("utf-8")

        for expected_code, route in (
            (400, "/api/artifact?path="),
            (404, "/api/unknown"),
        ):
            try:
                urllib.request.urlopen(f"{base}{route}")
                raise AssertionError(f"Expected {expected_code} for {route}")
            except urllib.error.HTTPError as err:
                assert err.code == expected_code

        with urllib.request.urlopen(f"{base}/api/board") as resp:
            assert resp.status == 200
            board_data = json.loads(resp.read().decode("utf-8"))
            assert board_data["project"] == "srv-proj"

        with urllib.request.urlopen(f"{base}/api/artifact?path=01-spec.md") as resp:
            assert resp.status == 200
            art = json.loads(resp.read().decode("utf-8"))
            assert "REQ-001" in art["content"]

        with urllib.request.urlopen(f"{base}/api/artifact?path=.sdd/reviews/T-001-r1.md") as resp:
            assert resp.status == 200
            art_rev = json.loads(resp.read().decode("utf-8"))
            assert "Verdict: approve" in art_rev["content"]

        for bad_path in ("../secret.txt", "../../secret.txt", "/etc/passwd", "C:\\Windows\\win.ini"):
            try:
                urllib.request.urlopen(f"{base}/api/artifact?path={bad_path}")
                raise AssertionError(f"Expected 403 for {bad_path}")
            except urllib.error.HTTPError as err:
                assert err.code == 403

        try:
            urllib.request.urlopen(f"{base}/api/artifact?path=missing-file.md")
            raise AssertionError("Expected 404")
        except urllib.error.HTTPError as err:
            assert err.code == 404

        # Verify SSE /api/stream immediately emits `event: board` + `data: {...}`
        with urllib.request.urlopen(f"{base}/api/stream", timeout=5) as stream:
            assert stream.status == 200
            assert "text/event-stream" in stream.headers.get("Content-Type", "")
            line1 = stream.readline().decode("utf-8").strip()
            line2 = stream.readline().decode("utf-8").strip()
            assert line1 == "event: board"
            assert line2.startswith("data: ")
            sse_payload = json.loads(line2[len("data: ") :])
            assert sse_payload["project"] == "srv-proj"
    finally:
        stop_event.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_metrics_and_report_generation(tmp_path: Path) -> None:
    proj_dir = init_project("rep-proj", title="Report Demo", projects_dir=tmp_path)
    _seed_trace_project(proj_dir)

    r_met = runner.invoke(
        app, ["metrics", "rep-proj", "--json", "--projects-dir", str(tmp_path)]
    )
    assert r_met.exit_code == 0
    met_data = json.loads(r_met.stdout)
    assert met_data["project"] == "rep-proj"

    html_path, md_path = generate_report(proj_dir)
    assert html_path.is_file()
    assert md_path.is_file()
    assert "Report Demo" in html_path.read_text(encoding="utf-8")
    assert "REQ-001" in html_path.read_text(encoding="utf-8")
    assert "REQ-001" in md_path.read_text(encoding="utf-8")

    # Existing final-report.md is preserved unless --overwrite-md is specified
    md_path.write_text("# Custom Hand-Edited Report\n", encoding="utf-8")
    r_rep_preserve = runner.invoke(
        app, ["report", "rep-proj", "--projects-dir", str(tmp_path)]
    )
    assert r_rep_preserve.exit_code == 0
    assert md_path.read_text(encoding="utf-8") == "# Custom Hand-Edited Report\n"

    r_rep_overwrite = runner.invoke(
        app, ["report", "rep-proj", "--overwrite-md", "--projects-dir", str(tmp_path)]
    )
    assert r_rep_overwrite.exit_code == 0
    assert "# Final report: Report Demo" in md_path.read_text(encoding="utf-8")


def test_board_sync_live_orca_reconciliation_and_fallback(tmp_path: Path) -> None:
    from factory.cli.models import OrcaError
    from factory.cli.orca_client import plan_to_orca

    proj_dir = init_project("live-sync", projects_dir=tmp_path)
    _seed_trace_project(proj_dir)
    plan_to_orca(proj_dir, live=False)

    st = load_state(proj_dir)
    st["orca_run_id"] = "run_live_sync"
    save_state(proj_dir, st)
    orca_t1 = st["orca_task_map"]["T-001"]

    class FakeLiveOrca:
        def task_list(self, run_id=None, ready=False, status=None):
            return [{"id": orca_t1, "status": "ready"}]

        def worker_list(self, run_id=None):
            return [
                {
                    "dispatchId": "disp_live_9",
                    "taskId": orca_t1,
                    "agent": "codex",
                    "terminalState": "active",
                }
            ]

    board = sync_board(proj_dir, live_orca=True, orca_client=FakeLiveOrca())  # type: ignore[arg-type]
    t1_card = next(c for c in board["cards"] if c["id"] == "T-001")
    assert t1_card["column"] == "in_progress"
    assert t1_card["agent"]["dispatch"] == "disp_live_9"
    assert board["workers"][0]["dispatchId"] == "disp_live_9"

    class FailingLiveOrca:
        def task_list(self, run_id=None, ready=False, status=None):
            raise OrcaError("daemon offline")

        def worker_list(self, run_id=None):
            raise OrcaError("daemon offline")

    board_fallback = sync_board(proj_dir, live_orca=True, orca_client=FailingLiveOrca())  # type: ignore[arg-type]
    assert board_fallback["project"] == "live-sync"


def test_board_sync_watch_max_iterations(tmp_path: Path) -> None:
    proj_dir = init_project("watch-proj", projects_dir=tmp_path)
    _seed_trace_project(proj_dir)

    res = runner.invoke(
        app,
        [
            "board",
            "sync",
            "watch-proj",
            "--watch",
            "--interval",
            "0",
            "--max-iterations",
            "2",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert res.exit_code == 0, res.stderr
    assert "[1] Synced board.json" in res.stdout
    assert "[2] Synced board.json" in res.stdout
    board_path = proj_dir / ".sdd" / "board.json"
    assert board_path.is_file()
    board_data = json.loads(board_path.read_text(encoding="utf-8"))
    assert board_data["project"] == "watch-proj"


