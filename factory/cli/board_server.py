"""Local HTTP + SSE Kanban board server with strict artifact path sandboxing."""

from __future__ import annotations

import json
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from factory.cli.board_sync import sync_board
from factory.cli.models import PACKAGE_ROOT

# Minimum seconds between live Orca syncs when multiple SSE/HTTP clients share a server.
DEFAULT_LIVE_SYNC_MIN_INTERVAL = 1.0


class FactoryBoardHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server carrying project and UI directory context."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        project_dir: Path,
        board_ui_dir: Path,
        stop_event: threading.Event,
        *,
        live_orca: bool = False,
        live_sync_min_interval: float = DEFAULT_LIVE_SYNC_MIN_INTERVAL,
    ) -> None:
        self.project_dir = project_dir
        self.sdd_dir = project_dir / ".sdd"
        self.board_ui_dir = board_ui_dir
        self.stop_event = stop_event
        self.live_orca = live_orca
        self.live_sync_min_interval = live_sync_min_interval
        self._sync_lock = threading.Lock()
        self._last_sync_mono = 0.0
        super().__init__(server_address, BoardRequestHandler)

    def sync_board_safe(self) -> dict[str, Any]:
        """Serialize board sync; debounce live Orca pulls so concurrent SSE clients do not thrash."""
        with self._sync_lock:
            now = time.monotonic()
            if (
                self.live_orca
                and self._last_sync_mono > 0.0
                and (now - self._last_sync_mono) < self.live_sync_min_interval
            ):
                board_path = self.sdd_dir / "board.json"
                if board_path.is_file():
                    return json.loads(board_path.read_text(encoding="utf-8"))
            board = sync_board(self.project_dir, live_orca=self.live_orca)
            self._last_sync_mono = time.monotonic()
            return board


_FALLBACK_INDEX = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8" /><title>Factory Board</title><link rel="stylesheet" href="/styles.css" /></head>
<body><h1>Factory Board</h1><div id="app">Loading...</div><script type="module" src="/app.js"></script></body>
</html>
"""
_FALLBACK_CSS = "body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 24px; }\n"
_FALLBACK_JS = (
    'fetch("/api/board").then(r=>r.json()).then(b=>{'
    'document.getElementById("app").textContent = JSON.stringify({project: b.project, stage: b.current_stage, columns: b.columns}, null, 2);'
    "});\n"
)


class BoardRequestHandler(BaseHTTPRequestHandler):
    """Serves static board UI, /api/board, sandboxed /api/artifact, and /api/stream SSE."""

    server: FactoryBoardHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Suppress noisy stderr logging during embedded/test runs.
        return

    def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", raw)

    def _read_board_payload(self) -> dict[str, Any]:
        if self.server.live_orca:
            return self.server.sync_board_safe()
        board_path = self.server.sdd_dir / "board.json"
        if not board_path.is_file():
            return self.server.sync_board_safe()
        state_path = self.server.sdd_dir / "state.json"
        if state_path.is_file() and state_path.stat().st_mtime > board_path.stat().st_mtime:
            return self.server.sync_board_safe()
        return json.loads(board_path.read_text(encoding="utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path

        if route in {"/", "/index.html"}:
            self._serve_ui_asset("index.html", "text/html; charset=utf-8", _FALLBACK_INDEX)
            return
        if route == "/styles.css":
            self._serve_ui_asset("styles.css", "text/css; charset=utf-8", _FALLBACK_CSS)
            return
        if route == "/app.js":
            self._serve_ui_asset(
                "app.js", "application/javascript; charset=utf-8", _FALLBACK_JS
            )
            return
        if route == "/sample-board.json":
            sample_path = self.server.board_ui_dir / "sample-board.json"
            if sample_path.is_file():
                self._send_bytes(
                    HTTPStatus.OK,
                    "application/json; charset=utf-8",
                    sample_path.read_text(encoding="utf-8").encode("utf-8"),
                )
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "sample-board.json not found"})
            return

        if route == "/api/board":
            try:
                board = self._read_board_payload()
            except Exception as exc:  # pragma: no cover - defensive error boundary
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.OK, board)
            return

        if route == "/api/artifact":
            self._handle_artifact(parsed.query)
            return

        if route == "/api/stream":
            self._handle_stream()
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {route}"})

    def _serve_ui_asset(self, filename: str, content_type: str, fallback: str) -> None:
        asset_path = self.server.board_ui_dir / filename
        if asset_path.is_file():
            content = asset_path.read_text(encoding="utf-8")
        else:
            content = fallback
        self._send_bytes(HTTPStatus.OK, content_type, content.encode("utf-8"))

    def _handle_artifact(self, query_string: str) -> None:
        params = parse_qs(query_string, keep_blank_values=True)
        raw_values = params.get("path")
        if not raw_values or not raw_values[0].strip():
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing required 'path' query parameter"})
            return

        rel_raw = raw_values[0].strip()
        if "\x00" in rel_raw or rel_raw.startswith(("/", "\\")) or ":" in rel_raw.split("/")[0]:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden artifact path"})
            return

        rel_norm = rel_raw.replace("\\", "/")
        if ".." in rel_norm.split("/"):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Path traversal is forbidden"})
            return
        if rel_norm.startswith("./"):
            rel_norm = rel_norm[2:]
        if rel_norm.startswith(".sdd/"):
            rel_norm = rel_norm[len(".sdd/") :]

        sdd_resolved = self.server.sdd_dir.resolve()
        candidate = (sdd_resolved / rel_norm).resolve()
        if not candidate.is_relative_to(sdd_resolved) or candidate == sdd_resolved:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Path must stay inside .sdd directory"})
            return

        if not candidate.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Artifact not found: {rel_norm}"})
            return

        content = candidate.read_text(encoding="utf-8", errors="replace")
        self._send_json(HTTPStatus.OK, {"path": rel_norm, "content": content})

    def _handle_stream(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        def emit_board(board: dict[str, Any]) -> None:
            payload = f"event: board\ndata: {json.dumps(board, ensure_ascii=False)}\n\n"
            self.wfile.write(payload.encode("utf-8"))
            self.wfile.flush()

        board_path = self.server.sdd_dir / "board.json"
        state_path = self.server.sdd_dir / "state.json"

        try:
            initial_board = self._read_board_payload()
            emit_board(initial_board)
            last_board_mtime = board_path.stat().st_mtime if board_path.is_file() else 0.0
            last_state_mtime = state_path.stat().st_mtime if state_path.is_file() else 0.0
            last_emitted_at = initial_board.get("updated_at")

            while not self.server.stop_event.is_set():
                time.sleep(0.5)
                if self.server.stop_event.is_set():
                    break
                cur_state_mtime = state_path.stat().st_mtime if state_path.is_file() else 0.0
                cur_board_mtime = board_path.stat().st_mtime if board_path.is_file() else 0.0
                if self.server.live_orca:
                    updated = self.server.sync_board_safe()
                    updated_at = updated.get("updated_at")
                    new_board_mtime = (
                        board_path.stat().st_mtime if board_path.is_file() else 0.0
                    )
                    if updated_at != last_emitted_at or new_board_mtime > last_board_mtime:
                        emit_board(updated)
                        last_emitted_at = updated_at
                        last_board_mtime = new_board_mtime
                        last_state_mtime = cur_state_mtime
                elif cur_state_mtime > last_state_mtime:
                    updated = self.server.sync_board_safe()
                    emit_board(updated)
                    last_state_mtime = cur_state_mtime
                    last_board_mtime = board_path.stat().st_mtime if board_path.is_file() else 0.0
                    last_emitted_at = updated.get("updated_at")
                elif cur_board_mtime > last_board_mtime:
                    updated = json.loads(board_path.read_text(encoding="utf-8"))
                    emit_board(updated)
                    last_board_mtime = cur_board_mtime
                    last_emitted_at = updated.get("updated_at")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


def create_board_server(
    project_dir: Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    board_ui_dir: Path | None = None,
    live_orca: bool = False,
    live_sync_min_interval: float = DEFAULT_LIVE_SYNC_MIN_INTERVAL,
) -> tuple[FactoryBoardHTTPServer, threading.Event]:
    """Create a configured FactoryBoardHTTPServer and stop event without blocking."""
    ui_dir = board_ui_dir if board_ui_dir is not None else (PACKAGE_ROOT / "board")
    stop_event = threading.Event()
    server = FactoryBoardHTTPServer(
        (host, port),
        project_dir,
        ui_dir,
        stop_event,
        live_orca=live_orca,
        live_sync_min_interval=live_sync_min_interval,
    )
    return server, stop_event


def serve_board(
    project_dir: Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    board_ui_dir: Path | None = None,
    live_orca: bool = False,
    live_sync_min_interval: float = DEFAULT_LIVE_SYNC_MIN_INTERVAL,
) -> None:
    """Run local HTTP + SSE Kanban server until interrupted."""
    server, stop_event = create_board_server(
        project_dir,
        host=host,
        port=port,
        board_ui_dir=board_ui_dir,
        live_orca=live_orca,
        live_sync_min_interval=live_sync_min_interval,
    )
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.shutdown()
        server.server_close()
