"""End-to-end live ThreadingHTTPServer TCP tests and CLI verification for Todo Focus.

Traceability coverage:
- REQ-001 (AC-001.1, AC-001.2, AC-001.3, AC-001.4)
- REQ-002 (AC-002.1, AC-002.2, AC-002.3)
- REQ-003 (AC-003.1, AC-003.3, AC-003.4)
- REQ-004 (AC-004.1, AC-004.2, AC-004.3)
- REQ-005 (AC-005.1, AC-005.2, AC-005.3)
- NFR-001, NFR-002, NFR-003
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from html.parser import HTMLParser
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Any, Iterator
from urllib.parse import quote

import pytest

from todo_focus.__main__ import build_parser, main as cli_main
from todo_focus.api import TodoFocusHTTPServer, create_server
from todo_focus.domain import utc_today_iso

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
MAX_STATIC_BYTES = 102_400
LISTENING_RE = re.compile(r"Todo Focus listening on http://([^:]+):(\d+) \(db=(.+)\)")


class _StaticHtmlParser(HTMLParser):
    """Minimal stdlib HTML parser to inspect <link>, <script>, and <input> attributes."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict[str, str | None]] = []
        self.scripts: list[dict[str, str | None]] = []
        self.date_inputs: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "link":
            self.links.append(attr_map)
        elif tag == "script":
            self.scripts.append(attr_map)
        elif tag == "input" and attr_map.get("type") == "date":
            self.date_inputs.append(attr_map)


@dataclass
class LiveE2EServer:
    """Running live ThreadingHTTPServer handle and HTTP helper methods."""

    server: TodoFocusHTTPServer
    host: str
    port: int
    db_path: Path

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | list[Any] | str | bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        """Execute a real TCP HTTP request and return (status, lower-case headers, raw bytes)."""
        req_headers = dict(headers) if headers else {}
        raw_body: bytes | None
        if body is None:
            raw_body = None
        elif isinstance(body, (dict, list)):
            raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
        elif isinstance(body, str):
            raw_body = body.encode("utf-8")
        else:
            raw_body = body

        conn = http.client.HTTPConnection(self.host, self.port, timeout=5.0)
        try:
            conn.request(method, path, body=raw_body, headers=req_headers)
            resp = conn.getresponse()
            data = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, data
        finally:
            conn.close()

    def request_json(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | list[Any] | str | bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], Any]:
        """Execute a real TCP HTTP request and parse its UTF-8 JSON body."""
        status, resp_headers, raw = self.request(method, path, body=body, headers=headers)
        content_type = resp_headers.get("content-type", "").lower()
        assert "application/json" in content_type
        assert "charset=utf-8" in content_type
        return status, resp_headers, json.loads(raw.decode("utf-8"))


@pytest.fixture()
def e2e_server(tmp_path: Path) -> Iterator[LiveE2EServer]:
    """Boot a real create_server() instance serving real static assets on 127.0.0.1:0."""
    db_path = tmp_path / "e2e.db"
    server = create_server("127.0.0.1", 0, db_path)
    assert isinstance(server, TodoFocusHTTPServer)
    host, port = server.server_address[:2]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield LiveE2EServer(
            server=server,
            host=str(host),
            port=int(port),
            db_path=db_path,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def _assert_error_envelope(payload: Any, expected_code: str) -> dict[str, Any]:
    """Validate canonical ErrorEnvelope shape for 4xx/5xx responses."""
    assert isinstance(payload, dict)
    assert set(payload.keys()) == {"error"}
    err = payload["error"]
    assert set(err.keys()) == {"code", "message", "fieldErrors"}
    assert err["code"] == expected_code
    assert isinstance(err["message"], str) and err["message"]
    assert isinstance(err["fieldErrors"], dict)
    return err


def _seed_2000_tasks(server: TodoFocusHTTPServer, count: int = 2000) -> None:
    """Seed ``count`` realistic tasks (up to 20 tags each) into the live WAL SQLite DB."""
    with server.repo._write_tx() as conn:
        for i in range(1, count + 1):
            status = "done" if i % 4 == 0 else "active"
            priority = ("high", "medium", "low")[i % 3]
            if i % 5 == 0:
                deadline = None
            elif i % 5 == 1:
                deadline = "2020-01-15"
            elif i % 5 == 2:
                deadline = "2099-12-31"
            else:
                deadline = f"2026-12-{(i % 28) + 1:02d}"

            tags = [f"tag-{j}" for j in range(19)]
            tags.append("work" if i % 7 == 0 else "homework" if i % 7 == 1 else "клиент")
            title = (
                f"Alpha client deliverable #{i}"
                if i % 2 == 0
                else f"Задача спринта #{i} (клиент)"
            )
            created_at = f"2026-12-{(i % 28) + 1:02d}T{(i % 24):02d}:{(i % 60):02d}:00.000000Z"
            completed_at = (
                f"2026-12-{(i % 28) + 1:02d}T12:00:00.000000Z" if status == "done" else None
            )
            conn.execute(
                (
                    "INSERT INTO tasks "
                    "(title, priority, tags_json, deadline, status, focus_sessions, created_at, updated_at, completed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                ),
                (
                    title,
                    priority,
                    json.dumps(tags, ensure_ascii=False),
                    deadline,
                    status,
                    i % 4,
                    created_at,
                    created_at,
                    completed_at,
                ),
            )


def test_REQ_005_AC_005_1_NFR_001_NFR_002_static_assets_and_health(
    e2e_server: LiveE2EServer,
) -> None:
    """REQ-005 / AC-005.1 / NFR-001 / NFR-002: Real static assets served over HTTP <= 100 KB, zero CDN, no min= on dates."""
    st_health, _, health = e2e_server.request_json("GET", "/api/health")
    assert st_health == 200
    assert health == {"ok": True, "db": "connected", "tasks_count": 0}

    expected_assets = [
        ("/", "text/html; charset=utf-8"),
        ("/styles.css", "text/css; charset=utf-8"),
        ("/app.js", "application/javascript; charset=utf-8"),
    ]
    total_bytes = 0
    bodies: dict[str, str] = {}

    for path, expected_ct in expected_assets:
        status, headers, raw = e2e_server.request("GET", path)
        assert status == 200
        assert headers["content-type"] == expected_ct
        total_bytes += len(raw)
        text = raw.decode("utf-8")
        assert "http://" not in text.lower()
        assert "https://" not in text.lower()
        bodies[path] = text

    assert 0 < total_bytes <= MAX_STATIC_BYTES

    parser = _StaticHtmlParser()
    parser.feed(bodies["/"])
    assert any(
        link.get("rel") == "stylesheet" and link.get("href") == "/styles.css"
        for link in parser.links
    )
    assert any(
        script.get("type") == "module" and script.get("src") == "/app.js"
        for script in parser.scripts
    )
    assert len(parser.date_inputs) >= 1
    for date_input in parser.date_inputs:
        assert "min" not in date_input


def test_REQ_001_AC_001_1_AC_001_2_AC_001_3_AC_001_4_task_crud_lifecycle_http(
    e2e_server: LiveE2EServer,
) -> None:
    """REQ-001 / AC-001.1..AC-001.4: Full HTTP task CRUD, read-only ignore, tag normalization, status lifecycle, and cascade delete."""
    # POST 201: ignores read-only fields, normalizes tags, accepts past deadline
    st, _, created_payload = e2e_server.request_json(
        "POST",
        "/api/tasks",
        body={
            "id": 999,
            "title": "  Подготовить релиз  ",
            "priority": "high",
            "tags": ["  Work   Team ", "work team", "<img src=x onerror='window.__xss=2'>"],
            "deadline": "2020-02-29",
            "status": "active",
            "focus_sessions": 50,
            "created_at": "1999-01-01T00:00:00.000000Z",
            "updated_at": "1999-01-01T00:00:00.000000Z",
            "completed_at": "1999-01-01T00:00:00.000000Z",
        },
    )
    assert st == 201
    task = created_payload["task"]
    task_id = task["id"]
    assert task_id == 1
    assert task["title"] == "Подготовить релиз"
    assert task["status"] == "active"
    assert task["focus_sessions"] == 0
    assert task["completed_at"] is None
    assert task["is_overdue"] is True
    assert task["tags"] == ["work team", "<img src=x onerror='window.__xss=2'>"]

    st_get, _, fetched = e2e_server.request_json("GET", f"/api/tasks/{task_id}")
    assert st_get == 200
    assert fetched["task"]["id"] == task_id

    # Record 1 focus session before transitioning active -> done
    st_fs, _, fs_payload = e2e_server.request_json(
        "POST",
        f"/api/tasks/{task_id}/focus-sessions",
        body={"duration_sec": 1500, "client_session_id": "lifecycle-sess-1"},
    )
    assert st_fs == 201
    assert fs_payload["task"]["focus_sessions"] == 1

    # active -> done sets UTC completed_at
    st_done, _, done_payload = e2e_server.request_json(
        "PATCH", f"/api/tasks/{task_id}", body={"status": "done"}
    )
    assert st_done == 200
    done_task = done_payload["task"]
    assert done_task["status"] == "done"
    assert done_task["is_overdue"] is False
    original_completed_at = done_task["completed_at"]
    assert isinstance(original_completed_at, str) and original_completed_at.endswith("Z")

    # Editing title/tags while done or sending repeated status="done" preserves completed_at
    time.sleep(0.01)
    st_edit_done, _, edited_done = e2e_server.request_json(
        "PATCH",
        f"/api/tasks/{task_id}",
        body={"title": "Обновлённый релиз", "tags": ["work team", "done-edit"], "status": "done"},
    )
    assert st_edit_done == 200
    assert edited_done["task"]["completed_at"] == original_completed_at
    assert edited_done["task"]["title"] == "Обновлённый релиз"

    # done -> active clears completed_at while keeping focus_sessions and session history
    st_reopen, _, reopened = e2e_server.request_json(
        "PATCH", f"/api/tasks/{task_id}", body={"status": "active"}
    )
    assert st_reopen == 200
    assert reopened["task"]["status"] == "active"
    assert reopened["task"]["completed_at"] is None
    assert reopened["task"]["focus_sessions"] == 1
    assert len(e2e_server.server.repo.list_focus_sessions(task_id)) == 1

    # Invalid fields -> 400 ErrorEnvelope
    bad_create_payloads: list[dict[str, Any]] = [
        {"title": "   "},
        {"title": "x" * 201},
        {"title": "Ok", "priority": "urgent"},
        {"title": "Ok", "status": "done"},
        {"title": "Ok", "tags": "csv,string"},
        {"title": "Ok", "tags": [123]},
        {"title": "Ok", "tags": ["bad\ttag"]},
        {"title": "Ok", "tags": ["a" * 51]},
        {"title": "Ok", "tags": [f"t{i}" for i in range(21)]},
        {"title": "Ok", "deadline": ""},
        {"title": "Ok", "deadline": "2026-02-30"},
        {"title": "Ok", "deadline": "2026-02-29"},
        {"title": "Ok", "deadline": "20260228"},
        {"title": "Ok", "deadline": "2026-W09-6"},
        {"title": "Ok", "deadline": "08.12.2026"},
    ]
    for payload in bad_create_payloads:
        st_bad, _, err_bad = e2e_server.request_json("POST", "/api/tasks", body=payload)
        assert st_bad == 400
        _assert_error_envelope(err_bad, "VALIDATION_ERROR")

    # Missing task -> 404 ErrorEnvelope
    for method in ("GET", "PATCH", "DELETE"):
        body_arg = {"title": "New"} if method == "PATCH" else None
        st_404, _, err_404 = e2e_server.request_json(method, "/api/tasks/999999", body=body_arg)
        assert st_404 == 404
        _assert_error_envelope(err_404, "TASK_NOT_FOUND")

    # DELETE -> 204 + ON DELETE CASCADE
    st_del, _, raw_del = e2e_server.request("DELETE", f"/api/tasks/{task_id}")
    assert st_del == 204
    assert raw_del == b""
    assert e2e_server.server.repo.list_focus_sessions(task_id) == []

    st_after_del, _, err_after_del = e2e_server.request_json("GET", f"/api/tasks/{task_id}")
    assert st_after_del == 404
    _assert_error_envelope(err_after_del, "TASK_NOT_FOUND")


def test_REQ_002_AC_002_1_AC_002_2_AC_002_3_filters_and_sort_over_http(
    e2e_server: LiveE2EServer,
) -> None:
    """REQ-002 / AC-002.1..AC-002.3: HTTP overdue, exact tag vs homework, Cyrillic/Latin q, empty 200 [], and invalid status 400."""
    today = date.fromisoformat(utc_today_iso())
    yesterday_str = (today - timedelta(days=1)).isoformat()
    today_str = today.isoformat()

    _, _, r_overdue = e2e_server.request_json(
        "POST",
        "/api/tasks",
        body={
            "title": "Просроченный отчёт Alpha",
            "priority": "low",
            "tags": ["Work", "Клиент"],
            "deadline": yesterday_str,
        },
    )
    _, _, r_today = e2e_server.request_json(
        "POST",
        "/api/tasks",
        body={
            "title": "Homework Sprint Task",
            "priority": "high",
            "tags": ["homework"],
            "deadline": today_str,
        },
    )
    _, _, r_nodl = e2e_server.request_json(
        "POST",
        "/api/tasks",
        body={
            "title": "Подготовить макет лендинга",
            "priority": "medium",
            "tags": ["work"],
            "deadline": None,
        },
    )
    _, _, r_done_past = e2e_server.request_json(
        "POST",
        "/api/tasks",
        body={
            "title": "Архив alpha",
            "priority": "high",
            "tags": ["work"],
            "deadline": yesterday_str,
        },
    )
    e2e_server.request_json(
        "PATCH", f"/api/tasks/{r_done_past['task']['id']}", body={"status": "done"}
    )

    id_overdue = r_overdue["task"]["id"]
    id_today = r_today["task"]["id"]
    id_nodl = r_nodl["task"]["id"]
    id_done = r_done_past["task"]["id"]

    # status=overdue returns ONLY active with deadline < today_utc
    st_ov, _, ov_list = e2e_server.request_json("GET", "/api/tasks?status=overdue")
    assert st_ov == 200
    assert [t["id"] for t in ov_list["items"]] == [id_overdue]
    assert ov_list["items"][0]["is_overdue"] is True

    # status=active deterministic sort: high -> medium -> low
    st_act, _, act_list = e2e_server.request_json("GET", "/api/tasks?status=active")
    assert st_act == 200
    assert [t["id"] for t in act_list["items"]] == [id_today, id_nodl, id_overdue]

    # status=done
    st_dn, _, dn_list = e2e_server.request_json("GET", "/api/tasks?status=done")
    assert st_dn == 200
    assert [t["id"] for t in dn_list["items"]] == [id_done]

    # tag=Work matches exact "work" and excludes "homework"
    st_tag, _, tag_list = e2e_server.request_json("GET", "/api/tasks?tag=Work")
    assert st_tag == 200
    assert [t["id"] for t in tag_list["items"]] == [id_nodl, id_overdue, id_done]

    # Cyrillic and Latin substring q combined with status & tag (AND logic)
    st_cyr, _, cyr_list = e2e_server.request_json(
        "GET", f"/api/tasks?status=active&tag=Work&q={quote('МАКЕТ')}"
    )
    assert st_cyr == 200
    assert [t["id"] for t in cyr_list["items"]] == [id_nodl]

    st_cyr_tag, _, cyr_tag_list = e2e_server.request_json(
        "GET", f"/api/tasks?q={quote('КЛИЕНТ')}"
    )
    assert st_cyr_tag == 200
    assert [t["id"] for t in cyr_tag_list["items"]] == [id_overdue]

    st_lat, _, lat_list = e2e_server.request_json("GET", "/api/tasks?q=ALPHA")
    assert st_lat == 200
    assert [t["id"] for t in lat_list["items"]] == [id_overdue, id_done]

    # Whitespace tag & q ignored
    st_ws, _, ws_list = e2e_server.request_json("GET", "/api/tasks?tag=%20%20&q=%20")
    assert st_ws == 200
    assert ws_list["total"] == 4

    # 0 matches -> HTTP 200 empty list
    st_empty, _, empty_list = e2e_server.request_json("GET", "/api/tasks?tag=nonexistent")
    assert st_empty == 200
    assert empty_list == {"items": [], "total": 0}

    # Empty or unknown status -> 400 ErrorEnvelope
    for bad_status in ("", "unknown"):
        st_bad, _, err_bad = e2e_server.request_json(
            "GET", f"/api/tasks?status={quote(bad_status)}"
        )
        assert st_bad == 400
        err = _assert_error_envelope(err_bad, "VALIDATION_ERROR")
        assert "status" in err["fieldErrors"]


def test_REQ_003_AC_003_1_AC_003_3_AC_003_4_focus_sessions_over_http(
    e2e_server: LiveE2EServer,
) -> None:
    """REQ-003 / AC-003.1 / AC-003.3 / AC-003.4: Pomodoro HTTP validation, 201/200 idempotency, 409 conflicts, 404, and cascade."""
    _, _, created_a = e2e_server.request_json("POST", "/api/tasks", body={"title": "Task A"})
    _, _, created_b = e2e_server.request_json("POST", "/api/tasks", body={"title": "Task B"})
    task_a_id = created_a["task"]["id"]
    task_b_id = created_b["task"]["id"]

    # Missing task -> 404
    st_404, _, err_404 = e2e_server.request_json(
        "POST", "/api/tasks/999999/focus-sessions", body={}
    )
    assert st_404 == 404
    _assert_error_envelope(err_404, "TASK_NOT_FOUND")

    # Invalid duration_sec (bool/0/7201/float/str/null) & client_session_id -> 400
    for bad_dur in (True, False, 0, -1, 7201, 25.5, "1500", None):
        st_400, _, err_400 = e2e_server.request_json(
            "POST",
            f"/api/tasks/{task_a_id}/focus-sessions",
            body={"duration_sec": bad_dur},
        )
        assert st_400 == 400
        err = _assert_error_envelope(err_400, "VALIDATION_ERROR")
        assert "duration_sec" in err["fieldErrors"]

    for bad_cid in ("", "   ", "bad\nid"):
        st_cid, _, err_cid = e2e_server.request_json(
            "POST",
            f"/api/tasks/{task_a_id}/focus-sessions",
            body={"duration_sec": 1500, "client_session_id": bad_cid},
        )
        assert st_cid == 400
        err = _assert_error_envelope(err_cid, "VALIDATION_ERROR")
        assert "client_session_id" in err["fieldErrors"]

    # Default empty JSON {} -> 201 with 1500s
    st_def, _, def_res = e2e_server.request_json(
        "POST", f"/api/tasks/{task_a_id}/focus-sessions", body={}
    )
    assert st_def == 201
    assert def_res["session"]["duration_sec"] == 1500
    assert def_res["task"]["focus_sessions"] == 1

    # Explicit client_session_id -> 201, then idempotent replay -> 200
    st_c1, _, c1_res = e2e_server.request_json(
        "POST",
        f"/api/tasks/{task_a_id}/focus-sessions",
        body={"duration_sec": 1500, "client_session_id": "uuid-e2e-1"},
    )
    assert st_c1 == 201
    assert c1_res["task"]["focus_sessions"] == 2

    st_replay, _, replay_res = e2e_server.request_json(
        "POST",
        f"/api/tasks/{task_a_id}/focus-sessions",
        body={"duration_sec": 1500, "client_session_id": "uuid-e2e-1"},
    )
    assert st_replay == 200
    assert replay_res["session"]["id"] == c1_res["session"]["id"]
    assert replay_res["task"]["focus_sessions"] == 2
    assert len(e2e_server.server.repo.list_focus_sessions(task_a_id)) == 2

    # Same client_session_id on another task -> 409 CLIENT_SESSION_CONFLICT
    st_conf, _, err_conf = e2e_server.request_json(
        "POST",
        f"/api/tasks/{task_b_id}/focus-sessions",
        body={"duration_sec": 1500, "client_session_id": "uuid-e2e-1"},
    )
    assert st_conf == 409
    _assert_error_envelope(err_conf, "CLIENT_SESSION_CONFLICT")

    # Done task -> 409 TASK_NOT_ACTIVE
    e2e_server.request_json("PATCH", f"/api/tasks/{task_b_id}", body={"status": "done"})
    st_done, _, err_done = e2e_server.request_json(
        "POST",
        f"/api/tasks/{task_b_id}/focus-sessions",
        body={"duration_sec": 1500, "client_session_id": "uuid-e2e-2"},
    )
    assert st_done == 409
    _assert_error_envelope(err_done, "TASK_NOT_ACTIVE")

    # DELETE cascades focus_sessions
    st_del, _, _ = e2e_server.request("DELETE", f"/api/tasks/{task_a_id}")
    assert st_del == 204
    assert e2e_server.server.repo.list_focus_sessions(task_a_id) == []


def test_REQ_004_AC_004_1_AC_004_2_AC_004_3_AC_005_2_markdown_export_http(
    e2e_server: LiveE2EServer,
) -> None:
    """REQ-004 / AC-004.1..AC-004.3 / AC-005.2: Empty HTTP 200 export, filters, download=1, sorting, and XSS/Markdown escaping."""
    today_str = utc_today_iso()

    # Empty state (0 done tasks) always returns HTTP 200, including download=1
    for path, expect_attach in (
        ("/api/export/markdown", False),
        ("/api/export/markdown?download=1", True),
    ):
        st_0, hdrs_0, raw_0 = e2e_server.request("GET", path)
        assert st_0 == 200
        assert hdrs_0["content-type"] == "text/markdown; charset=utf-8"
        if expect_attach:
            assert hdrs_0["content-disposition"] == 'attachment; filename="todo-focus-report.md"'
        else:
            assert "content-disposition" not in hdrs_0
        md_0 = raw_0.decode("utf-8")
        assert "# Отчёт по выполненным задачам" in md_0
        assert "Выполненные задачи не найдены." in md_0
        assert "Итого: 0 задач, 0 фокус-сессий" in md_0

    # Seed active task (excluded) + two done tasks including XSS/Markdown payload
    e2e_server.request_json("POST", "/api/tasks", body={"title": "Active Must Not Export"})

    _, _, xss_created = e2e_server.request_json(
        "POST",
        "/api/tasks",
        body={
            "title": "<script>window.__xss=1</script>\r\n*bold* _em_ [link](https://x) # | \\",
            "priority": "high",
            "tags": ["<img src=x onerror='window.__xss=2'>", "security"],
        },
    )
    xss_id = xss_created["task"]["id"]
    e2e_server.request_json("POST", f"/api/tasks/{xss_id}/focus-sessions", body={"duration_sec": 1500})
    e2e_server.request_json("PATCH", f"/api/tasks/{xss_id}", body={"status": "done"})

    time.sleep(0.01)
    _, _, work_created = e2e_server.request_json(
        "POST",
        "/api/tasks",
        body={"title": "Deliver client report", "priority": "medium", "tags": ["Work"]},
    )
    work_id = work_created["task"]["id"]
    e2e_server.request_json("PATCH", f"/api/tasks/{work_id}", body={"status": "done"})

    # Default export: newest done first (work_id before xss_id), escaped XSS payload, active excluded
    st_all, hdrs_all, raw_all = e2e_server.request("GET", "/api/export/markdown?download=0")
    assert st_all == 200
    assert hdrs_all["content-type"] == "text/markdown; charset=utf-8"
    assert "content-disposition" not in hdrs_all
    md_all = raw_all.decode("utf-8")
    assert "Active Must Not Export" not in md_all
    assert "\r" not in md_all
    assert re.search(r"(?<!\\)[<>]", md_all) is None
    assert r"\<script\>window.\_\_xss=1\</script\>" in md_all
    assert r"\<img src=x onerror='window.\_\_xss=2'\>" in md_all
    assert r"\*bold\* \_em\_ \[link\](https://x) \# \| \\" in md_all
    assert "Итого: 2 задач, 1 фокус-сессий" in md_all

    bullet_lines = [line for line in md_all.splitlines() if line.startswith("- ")]
    assert len(bullet_lines) == 2
    assert bullet_lines[0].startswith("- Deliver client report ")
    assert r"\<script\>" in bullet_lines[1]

    # Filter by tag=work and UTC from/to + download=1
    st_filt, hdrs_filt, raw_filt = e2e_server.request(
        "GET",
        f"/api/export/markdown?tag=Work&from={today_str}&to={today_str}&download=1",
    )
    assert st_filt == 200
    assert hdrs_filt["content-disposition"] == 'attachment; filename="todo-focus-report.md"'
    md_filt = raw_filt.decode("utf-8")
    assert "Deliver client report" in md_filt
    assert r"\<script\>" not in md_filt
    assert "Итого: 1 задач, 0 фокус-сессий" in md_filt

    # 0 matches with filters + download=1 still returns HTTP 200
    st_zero, hdrs_zero, raw_zero = e2e_server.request(
        "GET",
        "/api/export/markdown?tag=work&from=1999-01-01&to=1999-01-02&download=1",
    )
    assert st_zero == 200
    assert hdrs_zero["content-disposition"] == 'attachment; filename="todo-focus-report.md"'
    md_zero = raw_zero.decode("utf-8")
    assert "Выполненные задачи не найдены." in md_zero
    assert "Итого: 0 задач, 0 фокус-сессий" in md_zero

    # Invalid from/to/download -> 400 ErrorEnvelope
    bad_queries = [
        "/api/export/markdown?from=",
        "/api/export/markdown?to=2026-02-30",
        "/api/export/markdown?from=20260228",
        "/api/export/markdown?from=2026-W09-6",
        "/api/export/markdown?from=2026-12-10&to=2026-12-01",
        "/api/export/markdown?download=2",
        "/api/export/markdown?download=",
    ]
    for bad_path in bad_queries:
        st_err, _, err_json = e2e_server.request_json("GET", bad_path)
        assert st_err == 400
        _assert_error_envelope(err_json, "VALIDATION_ERROR")


def test_NFR_001_2000_tasks_live_http_p95_under_50ms(e2e_server: LiveE2EServer) -> None:
    """NFR-001: Live TCP HTTP GET /api/tasks and /api/export/markdown p95 latency < 50 ms on 2,000 tasks."""
    _seed_2000_tasks(e2e_server.server, count=2000)

    endpoints = [
        "/api/tasks?status=active&tag=work&q=alpha",
        "/api/tasks?status=overdue",
        "/api/export/markdown?tag=work&from=2026-12-01&to=2026-12-28",
    ]

    # Warmup
    for path in endpoints:
        st, _, _ = e2e_server.request("GET", path)
        assert st == 200

    samples_ms: list[float] = []
    for _ in range(10):
        for path in endpoints:
            start = time.perf_counter()
            st, _, raw = e2e_server.request("GET", path)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            assert st == 200
            assert len(raw) > 0
            samples_ms.append(elapsed_ms)

    samples_ms.sort()
    p95_index = max(0, int(0.95 * len(samples_ms)) - 1)
    p95_ms = samples_ms[p95_index]
    print(f"\n[NFR-001 live HTTP 2000-task] p95={p95_ms:.2f} ms (max={samples_ms[-1]:.2f} ms)")
    assert p95_ms < 50.0, f"Expected live HTTP p95 < 50 ms on 2,000 tasks, got {p95_ms:.2f} ms"


def test_REQ_005_AC_005_3_error_envelope_and_recovery_over_http(
    e2e_server: LiveE2EServer,
) -> None:
    """REQ-005 / AC-005.3: 400/404/409 responses return ErrorEnvelope without disrupting subsequent requests."""
    _, _, created = e2e_server.request_json(
        "POST", "/api/tasks", body={"title": "Keep filters alive", "tags": ["work"]}
    )
    tid = created["task"]["id"]

    # 400 malformed JSON and validation failure
    st_json, _, err_json = e2e_server.request_json("POST", "/api/tasks", body=b"{broken")
    assert st_json == 400
    _assert_error_envelope(err_json, "INVALID_JSON")

    st_val, _, err_val = e2e_server.request_json("POST", "/api/tasks", body={"title": ""})
    assert st_val == 400
    err_detail = _assert_error_envelope(err_val, "VALIDATION_ERROR")
    assert "title" in err_detail["fieldErrors"]

    # 409 on done task focus-session + 404 on deleted task
    e2e_server.request_json("PATCH", f"/api/tasks/{tid}", body={"status": "done"})
    st_409, _, err_409 = e2e_server.request_json(
        "POST", f"/api/tasks/{tid}/focus-sessions", body={"duration_sec": 1500}
    )
    assert st_409 == 409
    _assert_error_envelope(err_409, "TASK_NOT_ACTIVE")

    # Subsequent filtered GET still succeeds cleanly
    st_ok, _, listed = e2e_server.request_json("GET", "/api/tasks?status=done&tag=work")
    assert st_ok == 200
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == tid


def test_REQ_001_to_REQ_005_NFR_001_NFR_002_cli_main_and_subprocess(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-001, REQ-002, REQ-003, REQ-004, REQ-005, NFR-001, NFR-002: Verify __main__.py parser, env overrides, main() shutdown, and subprocess HTTP."""
    # Default parser values
    monkeypatch.delenv("TODO_FOCUS_HOST", raising=False)
    monkeypatch.delenv("TODO_FOCUS_PORT", raising=False)
    monkeypatch.delenv("TODO_FOCUS_DB", raising=False)
    parser = build_parser()
    assert parser.get_default("host") == "127.0.0.1"
    assert parser.get_default("port") == 8000
    assert parser.get_default("db") == "todo_focus.db"

    # Environment overrides
    monkeypatch.setenv("TODO_FOCUS_HOST", "0.0.0.0")
    monkeypatch.setenv("TODO_FOCUS_PORT", "9091")
    monkeypatch.setenv("TODO_FOCUS_DB", str(tmp_path / "env.db"))
    env_args = build_parser().parse_args([])
    assert env_args.host == "0.0.0.0"
    assert env_args.port == 9091
    assert env_args.db == str(tmp_path / "env.db")

    # Invalid CLI and env ports rejected
    for bad_port in ("-1", "65536", "not-a-port"):
        with pytest.raises(SystemExit):
            build_parser().parse_args(["--port", bad_port])

    for bad_env_port in ("70000", "-5", "abc"):
        monkeypatch.setenv("TODO_FOCUS_PORT", bad_env_port)
        with pytest.raises(SystemExit):
            build_parser().parse_args([])

    monkeypatch.delenv("TODO_FOCUS_HOST", raising=False)
    monkeypatch.delenv("TODO_FOCUS_PORT", raising=False)
    monkeypatch.delenv("TODO_FOCUS_DB", raising=False)

    # Stub server: KeyboardInterrupt returns 0 and calls shutdown() + server_close()
    class _StubServer:
        def __init__(self, host: str, port: int, db: str | Path) -> None:
            self.server_address = (host, 51234 if port == 0 else port)
            self.db = db
            self.shutdown_called = False
            self.closed = False

        def serve_forever(self) -> None:
            raise KeyboardInterrupt

        def shutdown(self) -> None:
            self.shutdown_called = True

        def server_close(self) -> None:
            self.closed = True

    created_stubs: list[_StubServer] = []

    def _stub_factory(host: str, port: int, db: str | Path) -> _StubServer:
        srv = _StubServer(host, port, db)
        created_stubs.append(srv)
        return srv

    cli_db = tmp_path / "cli_stub.db"
    rc_stub = cli_main(
        ["--host", "127.0.0.1", "--port", "0", "--db", str(cli_db)],
        server_factory=_stub_factory,
    )
    assert rc_stub == 0
    assert created_stubs[0].shutdown_called is True
    assert created_stubs[0].closed is True
    out_stub = capsys.readouterr().out
    assert f"Todo Focus listening on http://127.0.0.1:51234 (db={cli_db})" in out_stub

    # Real create_server with simulated KeyboardInterrupt on serve_forever (must close cleanly without deadlock)
    real_db = tmp_path / "cli_real.db"

    def _real_ki_factory(host: str, port: int, db: str | Path) -> TodoFocusHTTPServer:
        srv = create_server(host, port, db)
        assert isinstance(srv, TodoFocusHTTPServer)
        monkeypatch.setattr(srv, "serve_forever", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
        return srv

    rc_real = cli_main(
        ["--host", "127.0.0.1", "--port", "0", "--db", str(real_db)],
        server_factory=_real_ki_factory,
    )
    assert rc_real == 0
    out_real = capsys.readouterr().out
    assert "Todo Focus listening on http://127.0.0.1:" in out_real
    assert real_db.exists()

    # Real create_server running serve_forever in background thread, stopped via server.shutdown()
    live_cli_db = tmp_path / "cli_live_shutdown.db"
    holder: dict[str, TodoFocusHTTPServer] = {}
    ready_evt = threading.Event()
    rc_holder: list[int] = []

    def _live_factory(host: str, port: int, db: str | Path) -> TodoFocusHTTPServer:
        srv = create_server(host, port, db)
        assert isinstance(srv, TodoFocusHTTPServer)
        holder["server"] = srv
        ready_evt.set()
        return srv

    def _run_main() -> None:
        rc_holder.append(
            cli_main(
                ["--host", "127.0.0.1", "--port", "0", "--db", str(live_cli_db)],
                server_factory=_live_factory,
            )
        )

    cli_thread = threading.Thread(target=_run_main, daemon=True)
    cli_thread.start()
    try:
        assert ready_evt.wait(timeout=3.0)
        srv = holder["server"]
        # Give serve_forever a brief moment to enter its selector loop, then probe and shut down
        host, port = srv.server_address[:2]
        conn = http.client.HTTPConnection(str(host), int(port), timeout=5.0)
        try:
            conn.request("GET", "/api/health")
            resp = conn.getresponse()
            assert resp.status == 200
            resp.read()
        finally:
            conn.close()
        srv.shutdown()
        cli_thread.join(timeout=3.0)
        assert not cli_thread.is_alive()
        assert rc_holder == [0]
    finally:
        if "server" in holder:
            holder["server"].server_close()
        cli_thread.join(timeout=1.0)
    capsys.readouterr()

    # Subprocess smoke test: python -m todo_focus --host 127.0.0.1 --port 0 --db <tmp>
    sub_db = tmp_path / "subproc.db"
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(SRC_DIR)
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "todo_focus",
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--db",
            str(sub_db),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        line = proc.stdout.readline().strip()
        match = LISTENING_RE.search(line)
        assert match is not None, f"Unexpected CLI output: {line!r}, stderr={proc.stderr.read() if proc.stderr else ''}"
        bound_host, bound_port_str, _ = match.groups()
        bound_port = int(bound_port_str)

        conn = http.client.HTTPConnection(bound_host, bound_port, timeout=5.0)
        try:
            conn.request("GET", "/api/health")
            resp = conn.getresponse()
            health_data = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 200
            assert health_data == {"ok": True, "db": "connected", "tasks_count": 0}

            conn.request("GET", "/")
            ui_resp = conn.getresponse()
            ui_html = ui_resp.read().decode("utf-8")
            assert ui_resp.status == 200
            assert "Todo Focus" in ui_html
        finally:
            conn.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5.0)
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()
