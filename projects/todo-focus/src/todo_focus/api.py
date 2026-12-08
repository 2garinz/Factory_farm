"""Stdlib HTTP REST API server and static asset router for Todo Focus.

Covers:
- REQ-001 (AC-001.1..AC-001.4): Task CRUD endpoints (/api/tasks, /api/tasks/{id}).
- REQ-002 (AC-002.1..AC-002.3): Filtering and search query handling on GET /api/tasks.
- REQ-003 (AC-003.1, AC-003.3, AC-003.4): Atomic focus session recording endpoint.
- REQ-004 (AC-004.1..AC-004.3): Markdown summary export (/api/export/markdown).
- REQ-005 (AC-005.1..AC-005.3): Static asset serving (/, /styles.css, /app.js).
- NFR-001, NFR-002: Zero third-party runtime dependencies (Python 3.11+ stdlib only),
  UTF-8 responses, and uniform JSON ErrorEnvelope responses.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .db import TaskRepository
from .domain import DomainError, validate_export_filters
from .exporter import render_markdown_report

MAX_REQUEST_BODY_BYTES = 1_048_576  # 1 MiB
_SQLITE_MAX_INT = 9_223_372_036_854_775_807

SUPPORTED_ROUTES: dict[str, tuple[str, ...]] = {
    "/": ("GET",),
    "/styles.css": ("GET",),
    "/app.js": ("GET",),
    "/api/health": ("GET",),
    "/api/tasks": ("GET", "POST"),
    "/api/tasks/{id}": ("GET", "PATCH", "DELETE"),
    "/api/tasks/{id}/focus-sessions": ("POST",),
    "/api/export/markdown": ("GET",),
}

_STATIC_ASSETS: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}

_TASK_ITEM_RE = re.compile(r"\A/api/tasks/([^/]+)\Z")
_TASK_FOCUS_RE = re.compile(r"\A/api/tasks/([^/]+)/focus-sessions\Z")
_ASCII_INT_RE = re.compile(r"\A[0-9]+\Z")


def _reject_non_finite_json(token: str) -> Any:
    """Reject non-standard JSON constants (NaN, Infinity, -Infinity)."""
    raise ValueError(f"Non-standard JSON constant: {token}")


def _extract_query_params(
    query: str, allowed_keys: tuple[str, ...]
) -> dict[str, str | None]:
    """Parse query string keeping blank values so empty params are validated strictly."""
    parsed = parse_qs(query, keep_blank_values=True)
    result: dict[str, str | None] = {}
    for key in allowed_keys:
        if key not in parsed:
            result[key] = None
            continue
        values = parsed[key]
        if len(set(values)) > 1:
            raise DomainError(
                "VALIDATION_ERROR",
                f"Conflicting duplicate query parameter '{key}'",
                {key: "Duplicate conflicting query parameter"},
                status_code=400,
            )
        result[key] = values[-1]
    return result


def _parse_task_id(raw_id: str) -> int | None:
    """Parse an ASCII non-negative integer task ID from a URL segment."""
    if not _ASCII_INT_RE.fullmatch(raw_id):
        return None
    return int(raw_id)


def _match_route(path: str) -> tuple[str | None, int | None]:
    """Resolve URL path to a canonical route pattern and optional integer task ID."""
    if path in SUPPORTED_ROUTES:
        return path, None

    focus_match = _TASK_FOCUS_RE.fullmatch(path)
    if focus_match is not None:
        task_id = _parse_task_id(focus_match.group(1))
        if task_id is None:
            return None, None
        return "/api/tasks/{id}/focus-sessions", task_id

    item_match = _TASK_ITEM_RE.fullmatch(path)
    if item_match is not None:
        task_id = _parse_task_id(item_match.group(1))
        if task_id is None:
            return None, None
        return "/api/tasks/{id}", task_id

    return None, None


class TodoFocusHTTPServer(ThreadingHTTPServer):
    """Threaded stdlib HTTP server holding the TaskRepository and static directory."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[BaseHTTPRequestHandler],
        *,
        repo: TaskRepository,
        static_dir: Path,
    ) -> None:
        self.repo = repo
        self.static_dir = static_dir
        super().__init__(server_address, RequestHandlerClass)


class TodoFocusRequestHandler(BaseHTTPRequestHandler):
    """HTTP request router implementing Todo Focus REST API and static delivery."""

    server: TodoFocusHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """Suppress default stderr request logs to keep server and test output clean."""
        return

    def send_error(
        self,
        code: int,
        message: str | None = None,
        explain: str | None = None,
    ) -> None:
        """Emit JSON ErrorEnvelope instead of BaseHTTPRequestHandler's default HTML."""
        error_code = "BAD_REQUEST" if code == 400 else "INTERNAL_ERROR"
        if code == 404:
            error_code = "NOT_FOUND"
        elif code == 405:
            error_code = "METHOD_NOT_ALLOWED"
        elif code == 501:
            error_code = "METHOD_NOT_ALLOWED"
        self._send_error_envelope(
            code,
            error_code,
            message or "HTTP error",
            {},
        )

    def do_GET(self) -> None:
        """Handle HTTP GET requests."""
        self._dispatch()

    def do_POST(self) -> None:
        """Handle HTTP POST requests."""
        self._dispatch()

    def do_PATCH(self) -> None:
        """Handle HTTP PATCH requests."""
        self._dispatch()

    def do_DELETE(self) -> None:
        """Handle HTTP DELETE requests."""
        self._dispatch()

    def do_PUT(self) -> None:
        """Route HTTP PUT through method-not-allowed / 404 handling."""
        self._dispatch()

    def do_HEAD(self) -> None:
        """Route HTTP HEAD through dispatch (headers only)."""
        self._dispatch()

    def do_OPTIONS(self) -> None:
        """Route HTTP OPTIONS through method-not-allowed / 404 handling."""
        self._dispatch()

    def _dispatch(self) -> None:
        """Match route, validate method, execute handler, and serialize errors."""
        try:
            parsed = urlsplit(self.path)
            route_pattern, task_id = _match_route(parsed.path)

            if route_pattern is None:
                raise DomainError(
                    "NOT_FOUND",
                    f"Route not found: {parsed.path}",
                    {},
                    status_code=404,
                )

            allowed_methods = SUPPORTED_ROUTES[route_pattern]
            if self.command not in allowed_methods:
                self._send_error_envelope(
                    405,
                    "METHOD_NOT_ALLOWED",
                    f"Method {self.command} is not allowed for {route_pattern}",
                    {},
                    extra_headers={"Allow": ", ".join(allowed_methods)},
                )
                return

            if route_pattern in _STATIC_ASSETS:
                self._handle_static(route_pattern)
                return

            if route_pattern == "/api/health":
                self._send_json(200, self.server.repo.health())
                return

            if route_pattern == "/api/tasks":
                if self.command == "GET":
                    params = _extract_query_params(parsed.query, ("status", "tag", "q"))
                    payload = self.server.repo.list_tasks(
                        status=params["status"],
                        tag=params["tag"],
                        q=params["q"],
                    )
                    self._send_json(200, payload)
                else:
                    body = self._read_json_body(allow_empty=False)
                    task = self.server.repo.create_task(body)
                    self._send_json(201, {"task": task})
                return

            if route_pattern == "/api/tasks/{id}":
                assert task_id is not None
                if task_id > _SQLITE_MAX_INT:
                    raise DomainError(
                        "TASK_NOT_FOUND",
                        f"Task {task_id} not found",
                        {},
                        status_code=404,
                    )
                if self.command == "GET":
                    task = self.server.repo.get_task(task_id)
                    self._send_json(200, {"task": task})
                elif self.command == "PATCH":
                    body = self._read_json_body(allow_empty=False)
                    task = self.server.repo.patch_task(task_id, body)
                    self._send_json(200, {"task": task})
                else:
                    self.server.repo.delete_task(task_id)
                    self._send_no_content()
                return

            if route_pattern == "/api/tasks/{id}/focus-sessions":
                assert task_id is not None
                if task_id > _SQLITE_MAX_INT:
                    raise DomainError(
                        "TASK_NOT_FOUND",
                        f"Task {task_id} not found",
                        {},
                        status_code=404,
                    )
                body = self._read_json_body(allow_empty=True)
                status_code, result = self.server.repo.record_focus_session(task_id, body)
                self._send_json(status_code, result)
                return

            if route_pattern == "/api/export/markdown":
                self._handle_export_markdown(parsed.query)
                return

        except DomainError as exc:
            self._send_json(exc.status_code, exc.to_error_envelope())
        except Exception:
            self._send_error_envelope(
                500,
                "INTERNAL_ERROR",
                "Internal server error",
                {},
            )

    def _handle_static(self, route_pattern: str) -> None:
        """Serve static UI asset bytes from static_dir with explicit UTF-8 headers."""
        filename, content_type = _STATIC_ASSETS[route_pattern]
        static_root = self.server.static_dir.resolve()
        candidate = (static_root / filename).resolve()
        if not candidate.is_relative_to(static_root) or not candidate.is_file():
            raise DomainError(
                "NOT_FOUND",
                f"Static asset not found: {filename}",
                {},
                status_code=404,
            )
        content = candidate.read_bytes()
        self._send_bytes(200, content_type, content)

    def _handle_export_markdown(self, query: str) -> None:
        """Validate export query parameters, fetch completed tasks, and render Markdown."""
        params = _extract_query_params(query, ("tag", "from", "to", "download"))
        norm_tag, norm_from, norm_to, is_download = validate_export_filters(
            params["tag"],
            params["from"],
            params["to"],
            params["download"],
        )
        tasks = self.server.repo.list_completed_for_export(
            tag=norm_tag,
            date_from=norm_from,
            date_to=norm_to,
        )
        markdown_text = render_markdown_report(
            tasks,
            tag=norm_tag,
            date_from=norm_from,
            date_to=norm_to,
        )
        headers: dict[str, str] = {}
        if is_download:
            headers["Content-Disposition"] = 'attachment; filename="todo-focus-report.md"'
        self._send_bytes(
            200,
            "text/markdown; charset=utf-8",
            markdown_text.encode("utf-8"),
            extra_headers=headers,
        )

    def _read_json_body(self, *, allow_empty: bool) -> dict[str, Any]:
        """Read and validate Content-Length, UTF-8 decoding, and JSON object payload."""
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) > 1:
            raise DomainError(
                "INVALID_JSON",
                "Duplicate Content-Length headers",
                {},
                status_code=400,
            )

        if lengths:
            raw_len_str = lengths[0].strip()
            if not _ASCII_INT_RE.fullmatch(raw_len_str):
                raise DomainError(
                    "INVALID_JSON",
                    "Invalid Content-Length header",
                    {},
                    status_code=400,
                )
            content_length = int(raw_len_str)
            if content_length > MAX_REQUEST_BODY_BYTES:
                raise DomainError(
                    "VALIDATION_ERROR",
                    f"Request body exceeds {MAX_REQUEST_BODY_BYTES} bytes",
                    {},
                    status_code=400,
                )
        else:
            content_length = 0

        raw_bytes = self.rfile.read(content_length) if content_length > 0 else b""
        if len(raw_bytes) != content_length:
            raise DomainError(
                "INVALID_JSON",
                "Incomplete request body",
                {},
                status_code=400,
            )

        if not raw_bytes.strip():
            if allow_empty:
                return {}
            raise DomainError(
                "INVALID_JSON",
                "Request body must not be empty",
                {},
                status_code=400,
            )

        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DomainError(
                "INVALID_JSON",
                "Request body must be valid UTF-8",
                {},
                status_code=400,
            ) from exc

        try:
            data = json.loads(text, parse_constant=_reject_non_finite_json)
        except (json.JSONDecodeError, ValueError) as exc:
            raise DomainError(
                "INVALID_JSON",
                "Malformed JSON request body",
                {},
                status_code=400,
            ) from exc

        if not isinstance(data, dict):
            raise DomainError(
                "VALIDATION_ERROR",
                "Request payload must be a JSON object",
                {},
                status_code=400,
            )
        return data

    def _send_json(
        self,
        status_code: int,
        payload: dict[str, Any],
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        """Serialize JSON with ensure_ascii=False and send UTF-8 HTTP response."""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status_code,
            "application/json; charset=utf-8",
            body,
            extra_headers=extra_headers,
        )

    def _send_error_envelope(
        self,
        status_code: int,
        code: str,
        message: str,
        field_errors: dict[str, str],
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        """Send a canonical ErrorEnvelope JSON response."""
        self._send_json(
            status_code,
            {
                "error": {
                    "code": code,
                    "message": message,
                    "fieldErrors": dict(field_errors),
                }
            },
            extra_headers=extra_headers,
        )

    def _send_no_content(self) -> None:
        """Send HTTP 204 No Content with no body."""
        try:
            self.send_response(204)
            self.end_headers()
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass

    def _send_bytes(
        self,
        status_code: int,
        content_type: str,
        body: bytes,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        """Send response status, headers, and payload bytes safely."""
        try:
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if extra_headers:
                for key, value in extra_headers.items():
                    self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass


def create_server(
    host: str,
    port: int,
    db_path: str | Path,
    static_dir: Path | None = None,
) -> ThreadingHTTPServer:
    """Create a configured TodoFocusHTTPServer ready to serve requests."""
    repo = TaskRepository(db_path)
    resolved_static_dir = (
        Path(static_dir)
        if static_dir is not None
        else Path(__file__).resolve().parent / "static"
    )
    return TodoFocusHTTPServer(
        (host, port),
        TodoFocusRequestHandler,
        repo=repo,
        static_dir=resolved_static_dir,
    )
