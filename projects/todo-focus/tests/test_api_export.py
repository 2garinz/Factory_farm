"""Comprehensive REST API, OpenAPI 3.1 parity, and Markdown export tests.

Traceability coverage:
- REQ-001 (AC-001.1, AC-001.2, AC-001.3, AC-001.4)
- REQ-002 (AC-002.1, AC-002.2, AC-002.3)
- REQ-003 (AC-003.1, AC-003.3, AC-003.4)
- REQ-004 (AC-004.1, AC-004.2, AC-004.3)
- REQ-005 (AC-005.1, AC-005.2, AC-005.3)
- NFR-001, NFR-002
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from datetime import datetime
import http.client
import json
from pathlib import Path
import re
import socket
import sys
import threading
from typing import Any, Iterator
from urllib.parse import quote

import pytest
import yaml

from todo_focus.api import SUPPORTED_ROUTES, TodoFocusHTTPServer, create_server
from todo_focus.domain import utc_today_iso
from todo_focus.exporter import escape_markdown, render_markdown_report

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OPENAPI_PATH = PROJECT_ROOT / ".sdd" / "openapi.yaml"
UTC_ISO_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z\Z")


@dataclass
class LiveServerInfo:
    """Running test HTTP server metadata and helpers."""

    server: TodoFocusHTTPServer
    host: str
    port: int
    db_path: Path
    static_dir: Path

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | str | dict[str, Any] | list[Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        """Send an HTTP request over TCP and return (status, lower-case headers, raw bytes)."""
        req_headers: dict[str, str] = {}
        if headers:
            req_headers.update(headers)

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
            resp_bytes = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, resp_bytes
        finally:
            conn.close()

    def request_json(
        self,
        method: str,
        path: str,
        *,
        body: bytes | str | dict[str, Any] | list[Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], Any]:
        """Send an HTTP request and parse its UTF-8 JSON response."""
        status, resp_headers, raw = self.request(method, path, body=body, headers=headers)
        assert "application/json" in resp_headers.get("content-type", "")
        assert "charset=utf-8" in resp_headers.get("content-type", "").lower()
        return status, resp_headers, json.loads(raw.decode("utf-8"))


@pytest.fixture()
def openapi_spec() -> dict[str, Any]:
    """Load the canonical OpenAPI 3.1.0 specification from .sdd/openapi.yaml."""
    return yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))


@pytest.fixture()
def live_server(tmp_path: Path) -> Iterator[LiveServerInfo]:
    """Boot a real ThreadingHTTPServer on an ephemeral port and clean up reliably."""
    db_path = tmp_path / "api_test.db"
    static_dir = tmp_path / "static"
    server = create_server("127.0.0.1", 0, db_path, static_dir=static_dir)
    assert isinstance(server, TodoFocusHTTPServer)
    host, port = server.server_address[:2]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield LiveServerInfo(
            server=server,
            host=str(host),
            port=int(port),
            db_path=db_path,
            static_dir=static_dir,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def _resolve_schema(spec: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve local #$ref component schema pointers."""
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/components/schemas/")
        name = ref.split("/")[-1]
        return spec["components"]["schemas"][name]
    return schema


def _assert_matches_openapi(
    spec: dict[str, Any], schema: dict[str, Any], value: Any, path: str = "$"
) -> None:
    """Validate a decoded JSON value against an OpenAPI 3.1 schema definition."""
    resolved = _resolve_schema(spec, schema)

    if "const" in resolved:
        assert value == resolved["const"], f"{path}: expected const {resolved['const']!r}, got {value!r}"
    if "enum" in resolved:
        assert value in resolved["enum"], f"{path}: {value!r} not in enum {resolved['enum']!r}"

    schema_type = resolved.get("type")
    allowed_types = schema_type if isinstance(schema_type, list) else ([schema_type] if schema_type else [])

    if value is None:
        assert "null" in allowed_types, f"{path}: unexpected null for types {allowed_types}"
        return

    if "object" in allowed_types:
        assert isinstance(value, dict), f"{path}: expected object, got {type(value).__name__}"
        for req_key in resolved.get("required", []):
            assert req_key in value, f"{path}: missing required key {req_key!r}"
        props = resolved.get("properties", {})
        addl = resolved.get("additionalProperties", True)
        for key, item in value.items():
            if key in props:
                _assert_matches_openapi(spec, props[key], item, f"{path}.{key}")
            elif addl is False:
                pytest.fail(f"{path}: unexpected additional property {key!r}")
            elif isinstance(addl, dict):
                _assert_matches_openapi(spec, addl, item, f"{path}.{key}")
        return

    if "array" in allowed_types:
        assert isinstance(value, list), f"{path}: expected array, got {type(value).__name__}"
        if "maxItems" in resolved:
            assert len(value) <= resolved["maxItems"], f"{path}: len {len(value)} > maxItems"
        if "items" in resolved:
            for idx, elem in enumerate(value):
                _assert_matches_openapi(spec, resolved["items"], elem, f"{path}[{idx}]")
        return

    if "boolean" in allowed_types:
        assert isinstance(value, bool), f"{path}: expected bool, got {type(value).__name__}"
        return

    if "integer" in allowed_types:
        assert isinstance(value, int) and not isinstance(value, bool), (
            f"{path}: expected int, got {type(value).__name__}"
        )
        if "minimum" in resolved:
            assert value >= resolved["minimum"], f"{path}: {value} < minimum {resolved['minimum']}"
        if "maximum" in resolved:
            assert value <= resolved["maximum"], f"{path}: {value} > maximum {resolved['maximum']}"
        return

    if "string" in allowed_types:
        assert isinstance(value, str), f"{path}: expected str, got {type(value).__name__}"
        if "minLength" in resolved:
            assert len(value) >= resolved["minLength"], f"{path}: len < minLength"
        if "maxLength" in resolved:
            assert len(value) <= resolved["maxLength"], f"{path}: len > maxLength"
        if "pattern" in resolved:
            assert re.fullmatch(resolved["pattern"], value), (
                f"{path}: {value!r} failed pattern {resolved['pattern']}"
            )
        if resolved.get("format") == "date-time":
            assert UTC_ISO_RE.fullmatch(value), f"{path}: invalid UTC date-time {value!r}"
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        return

    pytest.fail(f"{path}: unsupported schema types {allowed_types} for {value!r}")


def _assert_error_envelope(
    spec: dict[str, Any],
    payload: Any,
    expected_code: str,
    expected_fields: set[str] | None = None,
) -> None:
    """Assert payload matches OpenAPI ErrorEnvelope and expected code/fields."""
    _assert_matches_openapi(spec, {"$ref": "#/components/schemas/ErrorEnvelope"}, payload)
    assert payload["error"]["code"] == expected_code
    assert isinstance(payload["error"]["message"], str) and payload["error"]["message"]
    if expected_fields is not None:
        assert expected_fields.issubset(set(payload["error"]["fieldErrors"].keys()))


def test_REQ_001_to_REQ_005_NFR_002_openapi_route_method_parity_and_stdlib_only(
    openapi_spec: dict[str, Any],
) -> None:
    """REQ-001..REQ-005 / NFR-002: OpenAPI 3.1 routes/methods match api.SUPPORTED_ROUTES & stdlib-only imports."""
    assert openapi_spec["openapi"] == "3.1.0"
    http_methods = {"get", "post", "put", "patch", "delete", "options", "head"}

    openapi_routes: dict[str, set[str]] = {}
    for route_path, path_item in openapi_spec["paths"].items():
        methods = {key.upper() for key in path_item.keys() if key.lower() in http_methods}
        openapi_routes[route_path] = methods

    api_routes = {route: set(methods) for route, methods in SUPPORTED_ROUTES.items()}
    assert api_routes == openapi_routes

    # Verify zero third-party imports in exporter.py and api.py (NFR-002)
    for mod_name in ("exporter.py", "api.py"):
        py_path = PROJECT_ROOT / "src" / "todo_focus" / mod_name
        tree = ast.parse(py_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in sys.stdlib_module_names, f"Non-stdlib import {top} in {mod_name}"
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                assert top in sys.stdlib_module_names, f"Non-stdlib import {top} in {mod_name}"


def test_NFR_001_NFR_002_health_endpoint_and_schema(
    live_server: LiveServerInfo, openapi_spec: dict[str, Any]
) -> None:
    """NFR-001 / NFR-002: GET /api/health returns connected HealthResponse and updates tasks_count."""
    status, _, body = live_server.request_json("GET", "/api/health")
    assert status == 200
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/HealthResponse"}, body)
    assert body == {"ok": True, "db": "connected", "tasks_count": 0}

    st_post, _, _ = live_server.request_json("POST", "/api/tasks", body={"title": "Health task"})
    assert st_post == 201

    status2, _, body2 = live_server.request_json("GET", "/api/health")
    assert status2 == 200
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/HealthResponse"}, body2)
    assert body2 == {"ok": True, "db": "connected", "tasks_count": 1}


def test_REQ_001_AC_001_1_AC_001_2_AC_001_3_AC_001_4_task_crud_lifecycle_and_validation(
    live_server: LiveServerInfo, openapi_spec: dict[str, Any]
) -> None:
    """REQ-001 / AC-001.1..AC-001.4: Full HTTP CRUD lifecycle, read-only fields, tags, dates, cascade delete."""
    # AC-001.1 & AC-001.4: POST creates active task, ignores read-only fields, normalizes tags, allows past deadline
    xss_tag = "<img src=x onerror='window.__xss=2'>"
    st, _, created = live_server.request_json(
        "POST",
        "/api/tasks",
        body={
            "title": "  Client   report  ",
            "priority": "high",
            "tags": ["  Work   Team ", "work team", xss_tag],
            "deadline": "2020-01-15",
            "status": "active",
            "id": 9999,
            "focus_sessions": 99,
            "created_at": "1999-01-01T00:00:00.000000Z",
            "updated_at": "1999-01-01T00:00:00.000000Z",
            "completed_at": "1999-01-01T00:00:00.000000Z",
        },
    )
    assert st == 201
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/TaskResponse"}, created)
    task = created["task"]
    task_id = task["id"]
    assert task_id == 1
    assert task["title"] == "Client   report"
    assert task["priority"] == "high"
    assert task["tags"] == ["work team", xss_tag]
    assert task["deadline"] == "2020-01-15"
    assert task["status"] == "active"
    assert task["is_overdue"] is True
    assert task["focus_sessions"] == 0
    assert task["completed_at"] is None
    assert not task["created_at"].startswith("1999-")

    # GET /api/tasks/{id}
    st_get, _, fetched = live_server.request_json("GET", f"/api/tasks/{task_id}")
    assert st_get == 200
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/TaskResponse"}, fetched)
    assert fetched["task"] == task

    # AC-001.2: Record a focus session, transition active -> done -> edit -> done -> active
    st_fs, _, _ = live_server.request_json("POST", f"/api/tasks/{task_id}/focus-sessions", body={})
    assert st_fs == 201

    st_done, _, done_resp = live_server.request_json(
        "PATCH", f"/api/tasks/{task_id}", body={"status": "done"}
    )
    assert st_done == 200
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/TaskResponse"}, done_resp)
    orig_completed_at = done_resp["task"]["completed_at"]
    assert orig_completed_at is not None
    assert done_resp["task"]["is_overdue"] is False

    # Editing fields or sending status='done' while already done preserves original completed_at
    st_done_edit, _, done_edited = live_server.request_json(
        "PATCH",
        f"/api/tasks/{task_id}",
        body={
            "title": "Updated while done",
            "status": "done",
            "completed_at": "1999-01-01T00:00:00.000000Z",
            "focus_sessions": 999,
        },
    )
    assert st_done_edit == 200
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/TaskResponse"}, done_edited)
    assert done_edited["task"]["title"] == "Updated while done"
    assert done_edited["task"]["completed_at"] == orig_completed_at
    assert done_edited["task"]["focus_sessions"] == 1

    # Reopening done -> active clears completed_at while preserving focus_sessions and history
    st_reopen, _, reopened = live_server.request_json(
        "PATCH", f"/api/tasks/{task_id}", body={"status": "active"}
    )
    assert st_reopen == 200
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/TaskResponse"}, reopened)
    assert reopened["task"]["status"] == "active"
    assert reopened["task"]["completed_at"] is None
    assert reopened["task"]["focus_sessions"] == 1
    assert len(live_server.server.repo.list_focus_sessions(task_id)) == 1

    # AC-001.3 & AC-001.4: Invalid POST/PATCH payloads -> 400 VALIDATION_ERROR
    bad_post_cases: list[tuple[dict[str, Any], set[str]]] = [
        ({"title": "   "}, {"title"}),
        ({"title": "x" * 201}, {"title"}),
        ({"title": "ok", "priority": "urgent"}, {"priority"}),
        ({"title": "ok", "status": "done"}, {"status"}),
        ({"title": "ok", "deadline": ""}, {"deadline"}),
        ({"title": "ok", "deadline": "20260228"}, {"deadline"}),
        ({"title": "ok", "deadline": "2026-W09-6"}, {"deadline"}),
        ({"title": "ok", "deadline": "2026-02-30"}, {"deadline"}),
        ({"title": "ok", "deadline": "2026-02-29"}, {"deadline"}),
        ({"title": "ok", "deadline": "08.12.2026"}, {"deadline"}),
        ({"title": "ok", "tags": "work,home"}, {"tags"}),
        ({"title": "ok", "tags": [123]}, {"tags"}),
        ({"title": "ok", "tags": ["bad\ntag"]}, {"tags"}),
        ({"title": "ok", "tags": [f"t{i}" for i in range(21)]}, {"tags"}),
        ({"title": "ok", "tags": ["a" * 51]}, {"tags"}),
    ]
    for bad_body, expected_fields in bad_post_cases:
        st_bad, _, err_body = live_server.request_json("POST", "/api/tasks", body=bad_body)
        assert st_bad == 400
        _assert_error_envelope(openapi_spec, err_body, "VALIDATION_ERROR", expected_fields)

    # AC-001.3: Unknown/bad IDs -> 404
    for bad_path, expected_code in (
        ("/api/tasks/99999", "TASK_NOT_FOUND"),
        ("/api/tasks/0", "TASK_NOT_FOUND"),
        ("/api/tasks/9999999999999999999999999", "TASK_NOT_FOUND"),
        ("/api/tasks/abc", "NOT_FOUND"),
        ("/api/tasks/-1", "NOT_FOUND"),
    ):
        st_nf, _, err_nf = live_server.request_json("GET", bad_path)
        assert st_nf == 404
        _assert_error_envelope(openapi_spec, err_nf, expected_code)

    st_patch_nf, _, err_patch_nf = live_server.request_json(
        "PATCH", "/api/tasks/99999", body={"title": "Missing"}
    )
    assert st_patch_nf == 404
    _assert_error_envelope(openapi_spec, err_patch_nf, "TASK_NOT_FOUND")

    st_del_nf, _, err_del_nf = live_server.request_json("DELETE", "/api/tasks/99999")
    assert st_del_nf == 404
    _assert_error_envelope(openapi_spec, err_del_nf, "TASK_NOT_FOUND")

    # AC-001.3: DELETE -> 204 No Content & cascades focus_sessions
    st_del, _, raw_del = live_server.request("DELETE", f"/api/tasks/{task_id}")
    assert st_del == 204
    assert raw_del == b""
    assert live_server.server.repo.list_focus_sessions(task_id) == []

    st_after_del, _, err_after_del = live_server.request_json("GET", f"/api/tasks/{task_id}")
    assert st_after_del == 404
    _assert_error_envelope(openapi_spec, err_after_del, "TASK_NOT_FOUND")


def test_REQ_002_AC_002_1_AC_002_2_AC_002_3_filtering_overdue_search_and_sort(
    live_server: LiveServerInfo, openapi_spec: dict[str, Any]
) -> None:
    """REQ-002 / AC-002.1..AC-002.3: Filter status/tag/q, blank query validation, deterministic sort."""
    today = utc_today_iso()

    def create(payload: dict[str, Any]) -> dict[str, Any]:
        st, _, data = live_server.request_json("POST", "/api/tasks", body=payload)
        assert st == 201
        return data["task"]

    t_overdue_high = create(
        {"title": "Просроченный отчёт Клиенту", "priority": "high", "tags": ["work"], "deadline": "2020-01-01"}
    )
    t_today_med = create(
        {"title": "Сегодняшняя задача", "priority": "medium", "tags": ["homework"], "deadline": today}
    )
    t_future_low = create(
        {"title": "Future Client Work", "priority": "low", "tags": ["work", "клиент"], "deadline": "2099-12-31"}
    )
    t_nodate_high = create(
        {"title": "No deadline high", "priority": "high", "tags": ["work"], "deadline": None}
    )
    t_done_past = create(
        {"title": "Done past task", "priority": "high", "tags": ["work"], "deadline": "2020-01-01"}
    )
    st_patch, _, _ = live_server.request_json("PATCH", f"/api/tasks/{t_done_past['id']}", body={"status": "done"})
    assert st_patch == 200

    # AC-002.1: status=active|done|overdue
    st_over, _, over_list = live_server.request_json("GET", "/api/tasks?status=overdue")
    assert st_over == 200
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/TaskListResponse"}, over_list)
    assert [t["id"] for t in over_list["items"]] == [t_overdue_high["id"]]

    st_active, _, active_list = live_server.request_json("GET", "/api/tasks?status=active")
    assert st_active == 200
    assert [t["id"] for t in active_list["items"]] == [
        t_overdue_high["id"],
        t_nodate_high["id"],
        t_today_med["id"],
        t_future_low["id"],
    ]

    st_done, _, done_list = live_server.request_json("GET", "/api/tasks?status=done")
    assert st_done == 200
    assert [t["id"] for t in done_list["items"]] == [t_done_past["id"]]

    # AC-002.2: Exact tag=Work excludes homework, q matches substring (Cyrillic & Latin), blank tag/q ignored
    st_tag, _, tag_list = live_server.request_json("GET", "/api/tasks?tag=Work")
    assert st_tag == 200
    returned_ids = [t["id"] for t in tag_list["items"]]
    assert t_today_med["id"] not in returned_ids
    assert returned_ids == [
        t_overdue_high["id"],
        t_nodate_high["id"],
        t_future_low["id"],
        t_done_past["id"],
    ]

    st_q, _, q_list = live_server.request_json(
        "GET", f"/api/tasks?tag=work&q={quote('КЛИЕНТ')}"
    )
    assert st_q == 200
    assert [t["id"] for t in q_list["items"]] == [t_overdue_high["id"], t_future_low["id"]]

    st_blank_filters, _, all_list = live_server.request_json("GET", "/api/tasks?tag=%20%20&q=%20")
    assert st_blank_filters == 200
    assert all_list["total"] == 5

    # AC-002.3: 0 matches returns 200 [], invalid/blank status returns 400 VALIDATION_ERROR
    st_empty, _, empty_list = live_server.request_json("GET", "/api/tasks?status=done&tag=missing")
    assert st_empty == 200
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/TaskListResponse"}, empty_list)
    assert empty_list == {"items": [], "total": 0}

    for bad_query in ("?status=", "?status=invalid", "?status=active&status=done"):
        st_bad, _, err_bad = live_server.request_json("GET", f"/api/tasks{bad_query}")
        assert st_bad == 400
        _assert_error_envelope(openapi_spec, err_bad, "VALIDATION_ERROR", {"status"})


def test_REQ_003_AC_003_1_AC_003_3_AC_003_4_focus_sessions_api_and_idempotency(
    live_server: LiveServerInfo, openapi_spec: dict[str, Any]
) -> None:
    """REQ-003 / AC-003.1, AC-003.3, AC-003.4: Focus sessions defaults, bounds, 404/409, and idempotency."""
    _, _, created_a = live_server.request_json("POST", "/api/tasks", body={"title": "Task A"})
    _, _, created_b = live_server.request_json("POST", "/api/tasks", body={"title": "Task B"})
    _, _, created_done = live_server.request_json("POST", "/api/tasks", body={"title": "Task Done"})
    id_a = created_a["task"]["id"]
    id_b = created_b["task"]["id"]
    id_done = created_done["task"]["id"]
    live_server.request_json("PATCH", f"/api/tasks/{id_done}", body={"status": "done"})

    # AC-003.1: Empty body and whitespace body default duration_sec to 1500 -> 201
    st1, _, fs1 = live_server.request_json("POST", f"/api/tasks/{id_a}/focus-sessions", body=b"")
    assert st1 == 201
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/FocusSessionCreatedResponse"}, fs1)
    assert fs1["session"]["duration_sec"] == 1500
    assert fs1["session"]["client_session_id"] is None
    assert fs1["task"]["focus_sessions"] == 1

    st2, _, fs2 = live_server.request_json("POST", f"/api/tasks/{id_a}/focus-sessions", body=b"  \n\t ")
    assert st2 == 201
    assert fs2["session"]["duration_sec"] == 1500
    assert fs2["task"]["focus_sessions"] == 2

    # Valid boundary durations 1 and 7200
    st3, _, fs3 = live_server.request_json(
        "POST", f"/api/tasks/{id_a}/focus-sessions", body={"duration_sec": 1}
    )
    assert st3 == 201 and fs3["task"]["focus_sessions"] == 3

    st4, _, fs4 = live_server.request_json(
        "POST",
        f"/api/tasks/{id_a}/focus-sessions",
        body={"duration_sec": 7200, "client_session_id": "uuid-focus-1"},
    )
    assert st4 == 201
    _assert_matches_openapi(openapi_spec, {"$ref": "#/components/schemas/FocusSessionCreatedResponse"}, fs4)
    assert fs4["task"]["focus_sessions"] == 4

    # AC-003.4: Replay same client_session_id on Task A -> 200 without increment; on Task B -> 409 conflict
    st_replay, _, replay_body = live_server.request_json(
        "POST",
        f"/api/tasks/{id_a}/focus-sessions",
        body={"duration_sec": 1500, "client_session_id": "uuid-focus-1"},
    )
    assert st_replay == 200
    _assert_matches_openapi(
        openapi_spec, {"$ref": "#/components/schemas/FocusSessionCreatedResponse"}, replay_body
    )
    assert replay_body["session"]["id"] == fs4["session"]["id"]
    assert replay_body["task"]["focus_sessions"] == 4

    st_conflict, _, conflict_err = live_server.request_json(
        "POST",
        f"/api/tasks/{id_b}/focus-sessions",
        body={"duration_sec": 1500, "client_session_id": "uuid-focus-1"},
    )
    assert st_conflict == 409
    _assert_error_envelope(openapi_spec, conflict_err, "CLIENT_SESSION_CONFLICT", {"client_session_id"})

    # AC-003.3: 404 missing/non-integer task, 409 done task, 400 invalid payloads
    for bad_path, code in (
        ("/api/tasks/99999/focus-sessions", "TASK_NOT_FOUND"),
        ("/api/tasks/9999999999999999999999999/focus-sessions", "TASK_NOT_FOUND"),
        ("/api/tasks/notint/focus-sessions", "NOT_FOUND"),
    ):
        st_nf, _, err_nf = live_server.request_json("POST", bad_path, body={})
        assert st_nf == 404
        _assert_error_envelope(openapi_spec, err_nf, code)

    st_done_err, _, err_done = live_server.request_json(
        "POST", f"/api/tasks/{id_done}/focus-sessions", body={"duration_sec": 1500}
    )
    assert st_done_err == 409
    _assert_error_envelope(openapi_spec, err_done, "TASK_NOT_ACTIVE", {"status"})

    for bad_dur in (None, True, False, 1500.0, "1500", 0, -1, 7201):
        st_bad, _, err_bad = live_server.request_json(
            "POST", f"/api/tasks/{id_a}/focus-sessions", body={"duration_sec": bad_dur}
        )
        assert st_bad == 400
        _assert_error_envelope(openapi_spec, err_bad, "VALIDATION_ERROR", {"duration_sec"})

    for bad_cid in ("", "   ", "a" * 129, "bad\nid", 123):
        st_bad_cid, _, err_cid = live_server.request_json(
            "POST", f"/api/tasks/{id_a}/focus-sessions", body={"client_session_id": bad_cid}
        )
        assert st_bad_cid == 400
        _assert_error_envelope(openapi_spec, err_cid, "VALIDATION_ERROR", {"client_session_id"})


def test_REQ_004_AC_004_1_AC_004_2_AC_004_3_AC_005_2_NFR_002_markdown_exporter_unit() -> None:
    """REQ-004 / AC-004.1..AC-004.3 / AC-005.2 / NFR-002: escape_markdown & render_markdown_report unit rules."""
    # Single-pass escaping and newline normalization
    raw = "Line1\r\nLine2\rLine3\n\\ `* _ [ ] < > # |"
    escaped = escape_markdown(raw)
    assert "\r" not in escaped and "\n" not in escaped
    assert escaped == r"Line1 Line2 Line3 \\ \`\* \_ \[ \] \< \> \# \|"

    xss_title = "<script>window.__xss=1</script>"
    xss_tag = "<img src=x onerror='window.__xss=2'>"
    assert escape_markdown(xss_title) == r"\<script\>window.\_\_xss=1\</script\>"
    assert escape_markdown(xss_tag) == r"\<img src=x onerror='window.\_\_xss=2'\>"

    # Empty state with and without filters
    empty_md = render_markdown_report([])
    assert empty_md.endswith("\n")
    assert "# Отчёт по выполненным задачам" in empty_md
    assert "Фильтры:" not in empty_md
    assert "Выполненные задачи не найдены." in empty_md
    assert "Итого: 0 задач, 0 фокус-сессий" in empty_md

    filtered_empty_md = render_markdown_report(
        [], tag="work_1", date_from="2026-12-01", date_to="2026-12-08"
    )
    assert r"Фильтры: tag=work\_1, с=2026-12-01, по=2026-12-08" in filtered_empty_md
    assert "Выполненные задачи не найдены." in filtered_empty_md
    assert "Итого: 0 задач, 0 фокус-сессий" in filtered_empty_md

    # Unsorted input still renders sorted by completed_at DESC, id DESC with bullet lines
    tasks = [
        {
            "id": 2,
            "title": "Older task",
            "priority": "low",
            "tags": [],
            "focus_sessions": 1,
            "completed_at": "2026-12-05T10:00:00.000000Z",
        },
        {
            "id": 5,
            "title": "[link](https://x) & # * _ | \\\r\nnext",
            "priority": "high",
            "tags": [xss_tag],
            "focus_sessions": 3,
            "completed_at": "2026-12-08T10:00:00.000000Z",
        },
        {
            "id": 4,
            "title": "Same ts lower id",
            "priority": "medium",
            "tags": ["work"],
            "focus_sessions": 2,
            "completed_at": "2026-12-08T10:00:00.000000Z",
        },
    ]
    report = render_markdown_report(tasks)
    bullet_lines = [line for line in report.splitlines() if line.startswith("- ")]
    assert len(bullet_lines) == 3
    assert bullet_lines[0] == (
        r"- \[link\](https://x) & \# \* \_ \| \\ next | приоритет: high | "
        r"теги: \<img src=x onerror='window.\_\_xss=2'\> | фокус-сессии: 3 | завершено: 2026-12-08"
    )
    assert bullet_lines[1].startswith("- Same ts lower id | приоритет: medium | теги: work")
    assert bullet_lines[2] == (
        "- Older task | приоритет: low | теги: - | фокус-сессии: 1 | завершено: 2026-12-05"
    )
    assert "Итого: 3 задач, 6 фокус-сессий" in report


def test_REQ_004_AC_004_1_AC_004_2_AC_004_3_AC_005_2_http_markdown_export(
    live_server: LiveServerInfo, openapi_spec: dict[str, Any]
) -> None:
    """REQ-004 / AC-004.1..AC-004.3 / AC-005.2: GET /api/export/markdown HTTP 200 empty, filters, download, escaping."""
    # Empty DB -> HTTP 200 both inline (download=0/omitted) and attachment (download=1)
    for query, expect_attachment in (("", False), ("?download=0", False), ("?download=1", True)):
        st, hdrs, raw = live_server.request("GET", f"/api/export/markdown{query}")
        assert st == 200
        assert hdrs["content-type"] == "text/markdown; charset=utf-8"
        if expect_attachment:
            assert hdrs["content-disposition"] == 'attachment; filename="todo-focus-report.md"'
        else:
            assert "content-disposition" not in hdrs
        md = raw.decode("utf-8")
        assert "# Отчёт по выполненным задачам" in md
        assert "Выполненные задачи не найдены." in md
        assert "Итого: 0 задач, 0 фокус-сессий" in md

    # Seed active task (must be excluded) and done tasks across UTC dates and tags
    _, _, active_t = live_server.request_json(
        "POST", "/api/tasks", body={"title": "Active hidden", "tags": ["work"]}
    )
    _, _, t1 = live_server.request_json(
        "POST", "/api/tasks", body={"title": "Dec 05 work", "priority": "low", "tags": ["work"]}
    )
    _, _, t2 = live_server.request_json(
        "POST", "/api/tasks", body={"title": "Dec 08 same ts A", "priority": "medium", "tags": ["work"]}
    )
    _, _, t3 = live_server.request_json(
        "POST",
        "/api/tasks",
        body={
            "title": "<script>window.__xss=1</script>\r\n[link](https://x) # * _ | \\",
            "priority": "high",
            "tags": ["work", "<img src=x onerror='window.__xss=2'>"],
        },
    )
    _, _, t_hw = live_server.request_json(
        "POST", "/api/tasks", body={"title": "Dec 08 homework", "tags": ["homework"]}
    )
    for tid in (t3["task"]["id"], t2["task"]["id"]):
        live_server.request_json("POST", f"/api/tasks/{tid}/focus-sessions", body={})

    for tid in (t1["task"]["id"], t2["task"]["id"], t3["task"]["id"], t_hw["task"]["id"]):
        live_server.request_json("PATCH", f"/api/tasks/{tid}", body={"status": "done"})

    with live_server.server.repo._write_tx() as conn:
        conn.execute(
            "UPDATE tasks SET completed_at = ? WHERE id = ?",
            ("2026-12-05T23:59:59.000000Z", t1["task"]["id"]),
        )
        conn.execute(
            "UPDATE tasks SET completed_at = ? WHERE id = ?",
            ("2026-12-08T10:00:00.000000Z", t2["task"]["id"]),
        )
        conn.execute(
            "UPDATE tasks SET completed_at = ? WHERE id = ?",
            ("2026-12-08T10:00:00.000000Z", t3["task"]["id"]),
        )
        conn.execute(
            "UPDATE tasks SET completed_at = ? WHERE id = ?",
            ("2026-12-08T12:00:00.000000Z", t_hw["task"]["id"]),
        )

    # Filter by exact tag=Work and UTC date range
    st_f, hdrs_f, raw_f = live_server.request(
        "GET", "/api/export/markdown?tag=Work&from=2026-12-05&to=2026-12-08&download=1"
    )
    assert st_f == 200
    assert hdrs_f["content-type"] == "text/markdown; charset=utf-8"
    assert hdrs_f["content-disposition"] == 'attachment; filename="todo-focus-report.md"'
    md_f = raw_f.decode("utf-8")
    assert "Active hidden" not in md_f
    assert "Dec 08 homework" not in md_f
    assert "Фильтры: tag=work, с=2026-12-05, по=2026-12-08" in md_f

    bullets = [line for line in md_f.splitlines() if line.startswith("- ")]
    assert len(bullets) == 3
    # Sorted by completed_at DESC, id DESC -> t3, t2, t1
    assert bullets[0].startswith(
        r"- \<script\>window.\_\_xss=1\</script\> \[link\](https://x) \# \* \_ \| \\"
    )
    assert r"\<img src=x onerror='window.\_\_xss=2'\>" in bullets[0]
    assert bullets[1].startswith("- Dec 08 same ts A |")
    assert bullets[2].startswith("- Dec 05 work |")
    assert "Итого: 3 задач, 2 фокус-сессий" in md_f
    assert active_t["task"]["title"] not in md_f

    # 0 matches with download=1 still returns HTTP 200
    st_zero, hdrs_zero, raw_zero = live_server.request(
        "GET", "/api/export/markdown?tag=nonexistent&download=1"
    )
    assert st_zero == 200
    assert hdrs_zero["content-disposition"] == 'attachment; filename="todo-focus-report.md"'
    md_zero = raw_zero.decode("utf-8")
    assert "Выполненные задачи не найдены." in md_zero
    assert "Итого: 0 задач, 0 фокус-сессий" in md_zero

    # AC-004.3: Invalid from/to/download query params -> 400 VALIDATION_ERROR
    bad_export_queries = [
        ("?from=", {"from"}),
        ("?to=", {"to"}),
        ("?download=", {"download"}),
        ("?from=2026-02-30", {"from"}),
        ("?to=2026-02-29", {"to"}),
        ("?from=20260228", {"from"}),
        ("?from=2026-W09-6", {"from"}),
        ("?from=2026-12-10&to=2026-12-01", {"from", "to"}),
        ("?download=2", {"download"}),
        ("?download=true", {"download"}),
        ("?from=2026-12-01&from=2026-12-02", {"from"}),
    ]
    for query, expected_fields in bad_export_queries:
        st_bad, _, err_bad = live_server.request_json("GET", f"/api/export/markdown{query}")
        assert st_bad == 400
        _assert_error_envelope(openapi_spec, err_bad, "VALIDATION_ERROR", expected_fields)


def test_REQ_001_to_REQ_005_NFR_002_protocol_errors_405_malformed_json_and_static(
    live_server: LiveServerInfo, openapi_spec: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-001..REQ-005 / NFR-002: 405 Allow headers, malformed/non-dict JSON, bad Content-Length, 500, static serving."""
    # 405 METHOD_NOT_ALLOWED with exact Allow header
    method_cases = [
        ("POST", "/api/health", "GET"),
        ("DELETE", "/api/tasks", "GET, POST"),
        ("PUT", "/api/tasks", "GET, POST"),
        ("OPTIONS", "/api/tasks", "GET, POST"),
        ("POST", "/api/tasks/1", "GET, PATCH, DELETE"),
        ("GET", "/api/tasks/1/focus-sessions", "POST"),
        ("POST", "/api/export/markdown", "GET"),
        ("POST", "/", "GET"),
        ("DELETE", "/styles.css", "GET"),
        ("PATCH", "/app.js", "GET"),
    ]
    for method, path, expected_allow in method_cases:
        st, hdrs, err = live_server.request_json(method, path)
        assert st == 405
        assert hdrs["allow"] == expected_allow
        _assert_error_envelope(openapi_spec, err, "METHOD_NOT_ALLOWED")

    # HEAD on unsupported route -> 405 with Allow header and empty body
    st_head, hdrs_head, raw_head = live_server.request("HEAD", "/api/tasks")
    assert st_head == 405
    assert hdrs_head["allow"] == "GET, POST"
    assert raw_head == b""

    # Unknown route -> 404 NOT_FOUND
    st_unk, _, err_unk = live_server.request_json("GET", "/api/does-not-exist")
    assert st_unk == 404
    _assert_error_envelope(openapi_spec, err_unk, "NOT_FOUND")

    # Malformed JSON / empty body / non-UTF8 / NaN on POST & PATCH -> 400 INVALID_JSON
    _, _, created = live_server.request_json("POST", "/api/tasks", body={"title": "Body test"})
    tid = created["task"]["id"]

    # POST without Content-Length header
    st_nocl, _, err_nocl = live_server.request_json("POST", "/api/tasks", body=None)
    assert st_nocl == 400
    _assert_error_envelope(openapi_spec, err_nocl, "INVALID_JSON")

    for target_method, target_path in (("POST", "/api/tasks"), ("PATCH", f"/api/tasks/{tid}")):
        for bad_raw in (b"", b"   ", b"{broken", b"\xff\xfe", b'{"title": NaN}'):
            st_mal, _, err_mal = live_server.request_json(target_method, target_path, body=bad_raw)
            assert st_mal == 400
            _assert_error_envelope(openapi_spec, err_mal, "INVALID_JSON")

    # Non-dict JSON payloads -> 400 VALIDATION_ERROR
    for target_method, target_path in (
        ("POST", "/api/tasks"),
        ("PATCH", f"/api/tasks/{tid}"),
        ("POST", f"/api/tasks/{tid}/focus-sessions"),
    ):
        for non_obj in (b"[]", b"123", b'"hello"', b"null"):
            st_non, _, err_non = live_server.request_json(target_method, target_path, body=non_obj)
            assert st_non == 400
            _assert_error_envelope(openapi_spec, err_non, "VALIDATION_ERROR")

    # Invalid / duplicate / oversized Content-Length and truncated body over raw TCP socket -> 400 ErrorEnvelope
    raw_socket_cases = [
        f"POST /api/tasks HTTP/1.0\r\nHost: {live_server.host}\r\nContent-Length: -5\r\n\r\n",
        f"POST /api/tasks HTTP/1.0\r\nHost: {live_server.host}\r\nContent-Length: abc\r\n\r\n",
        f"POST /api/tasks HTTP/1.0\r\nHost: {live_server.host}\r\nContent-Length: 2000000\r\n\r\n",
        f"POST /api/tasks HTTP/1.0\r\nHost: {live_server.host}\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{{}}",
        f"POST /api/tasks HTTP/1.0\r\nHost: {live_server.host}\r\nContent-Length: 20\r\n\r\n{{}}",
    ]
    for raw_req_str in raw_socket_cases:
        with socket.create_connection((live_server.host, live_server.port), timeout=5.0) as sock:
            sock.sendall(raw_req_str.encode("ascii"))
            sock.shutdown(socket.SHUT_WR)
            chunks: list[bytes] = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
            raw_resp = b"".join(chunks).decode("utf-8")
            assert raw_resp.startswith("HTTP/1.0 400")
            resp_json = json.loads(raw_resp.split("\r\n\r\n", 1)[1])
            _assert_matches_openapi(
                openapi_spec, {"$ref": "#/components/schemas/ErrorEnvelope"}, resp_json
            )

    # Unsupported HTTP method (e.g. PROPFIND) triggers JSON send_error envelope instead of HTML
    st_unimpl, _, err_unimpl = live_server.request_json("PROPFIND", "/api/tasks")
    assert st_unimpl == 501
    _assert_error_envelope(openapi_spec, err_unimpl, "METHOD_NOT_ALLOWED")

    # Unexpected server error -> 500 INTERNAL_ERROR ErrorEnvelope without stacktrace leak
    def _boom() -> dict[str, Any]:
        raise RuntimeError("simulated db failure")

    monkeypatch.setattr(live_server.server.repo, "health", _boom)
    st_500, _, err_500 = live_server.request_json("GET", "/api/health")
    assert st_500 == 500
    _assert_error_envelope(openapi_spec, err_500, "INTERNAL_ERROR")
    assert "simulated db failure" not in err_500["error"]["message"]

    # Static assets missing before T-103 -> 404 NOT_FOUND ErrorEnvelope
    for asset_path in ("/", "/styles.css", "/app.js"):
        st_missing, _, err_missing = live_server.request_json("GET", asset_path)
        assert st_missing == 404
        _assert_error_envelope(openapi_spec, err_missing, "NOT_FOUND")

    # Static assets present -> 200 with explicit UTF-8 Content-Type headers
    live_server.static_dir.mkdir(parents=True, exist_ok=True)
    (live_server.static_dir / "index.html").write_text("<!doctype html><h1>Задачи</h1>", encoding="utf-8")
    (live_server.static_dir / "styles.css").write_text("body { margin: 0; }", encoding="utf-8")
    (live_server.static_dir / "app.js").write_text("export const ready = true;", encoding="utf-8")

    expected_static = [
        ("/", "text/html; charset=utf-8", "<h1>Задачи</h1>"),
        ("/styles.css", "text/css; charset=utf-8", "margin: 0"),
        ("/app.js", "application/javascript; charset=utf-8", "ready = true"),
    ]
    for asset_path, expected_ct, snippet in expected_static:
        st_ok, hdrs_ok, raw_ok = live_server.request("GET", asset_path)
        assert st_ok == 200
        assert hdrs_ok["content-type"] == expected_ct
        assert snippet in raw_ok.decode("utf-8")
