"""Single-command Factory Farm launcher: project hub + multi-project Kanban UI."""

from __future__ import annotations

import json
import re
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from factory.cli.board_sync import sync_board
from factory.cli.models import PACKAGE_ROOT, StateError, utc_now_iso
from factory.cli.state import init_project, load_state, resolve_projects_dir, validate_project_slug

_SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
DEFAULT_LIVE_SYNC_MIN_INTERVAL = 1.0


def list_projects(projects_dir: Path) -> list[dict[str, Any]]:
    """Return product folders under projects_dir that look like Factory projects."""
    root = resolve_projects_dir(projects_dir).resolve()
    if not root.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        sdd = child / ".sdd"
        state_path = sdd / "state.json"
        entry: dict[str, Any] = {
            "slug": child.name,
            "path": child.as_posix(),
            "has_sdd": sdd.is_dir(),
            "title": child.name,
            "stage": None,
            "autonomy": None,
            "updated_at": None,
            "board_url": f"/p/{child.name}/",
        }
        if state_path.is_file():
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
                if isinstance(state, dict):
                    entry["title"] = state.get("title") or entry["title"]
                    entry["stage"] = state.get("current_stage")
                    entry["autonomy"] = state.get("autonomy")
                    entry["updated_at"] = state.get("updated_at")
            except (OSError, json.JSONDecodeError):
                pass
        items.append(entry)
    return items


class FactoryLauncherHTTPServer(ThreadingHTTPServer):
    """Hub + per-project board server."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        projects_dir: Path,
        board_ui_dir: Path,
        stop_event: threading.Event,
        *,
        live_orca: bool = False,
        no_remote_default: bool = False,
        live_sync_min_interval: float = DEFAULT_LIVE_SYNC_MIN_INTERVAL,
    ) -> None:
        self.projects_dir = projects_dir.resolve()
        self.board_ui_dir = board_ui_dir
        self.stop_event = stop_event
        self.live_orca = live_orca
        self.no_remote_default = no_remote_default
        self.live_sync_min_interval = live_sync_min_interval
        self._sync_lock = threading.Lock()
        self._last_sync_mono: dict[str, float] = {}
        super().__init__(server_address, LauncherRequestHandler)

    def project_dir(self, slug: str) -> Path:
        return (self.projects_dir / slug).resolve()

    def sync_board_safe(self, project_dir: Path) -> dict[str, Any]:
        slug = project_dir.name
        with self._sync_lock:
            now = time.monotonic()
            last = self._last_sync_mono.get(slug, 0.0)
            board_path = project_dir / ".sdd" / "board.json"
            if (
                self.live_orca
                and last > 0.0
                and (now - last) < self.live_sync_min_interval
                and board_path.is_file()
            ):
                return json.loads(board_path.read_text(encoding="utf-8"))
            board = sync_board(project_dir, live_orca=self.live_orca)
            self._last_sync_mono[slug] = time.monotonic()
            return board


class LauncherRequestHandler(BaseHTTPRequestHandler):
    """Serves hub UI, project APIs, and nested Kanban boards under /p/<slug>/."""

    server: FactoryLauncherHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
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

    def _serve_file(self, path: Path, content_type: str, fallback: str | None = None) -> None:
        if path.is_file():
            data = path.read_bytes()
        elif fallback is not None:
            data = fallback.encode("utf-8")
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Missing asset: {path.name}"})
            return
        self._send_bytes(HTTPStatus.OK, content_type, data)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StateError(f"Invalid JSON body: {exc}") from exc
        if not isinstance(data, dict):
            raise StateError("JSON body must be an object.")
        return data

    def _board_payload(self, project_dir: Path) -> dict[str, Any]:
        if self.server.live_orca:
            return self.server.sync_board_safe(project_dir)
        board_path = project_dir / ".sdd" / "board.json"
        if not board_path.is_file():
            return self.server.sync_board_safe(project_dir)
        state_path = project_dir / ".sdd" / "state.json"
        if state_path.is_file() and state_path.stat().st_mtime > board_path.stat().st_mtime:
            return self.server.sync_board_safe(project_dir)
        return json.loads(board_path.read_text(encoding="utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path

        if route in {"/", "/index.html", "/hub.html"}:
            self._serve_file(self.server.board_ui_dir / "hub.html", "text/html; charset=utf-8")
            return
        if route == "/hub.js":
            self._serve_file(
                self.server.board_ui_dir / "hub.js",
                "application/javascript; charset=utf-8",
            )
            return
        if route == "/styles.css":
            self._serve_file(self.server.board_ui_dir / "styles.css", "text/css; charset=utf-8")
            return

        if route == "/api/projects":
            self._send_json(
                HTTPStatus.OK,
                {
                    "projects_dir": self.server.projects_dir.as_posix(),
                    "factory_dir": PACKAGE_ROOT.parent.as_posix(),
                    "projects": list_projects(self.server.projects_dir),
                    "generated_at": utc_now_iso(),
                },
            )
            return

        if route.startswith("/p/"):
            self._handle_project_get(route, parsed.query)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {route}"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/api/projects":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})
            return
        try:
            body = self._read_json_body()
            slug = re.sub(r"[-_\s]+", "-", str(body.get("slug") or "").lower()).strip("-")
            if not _SLUG_RE.fullmatch(slug):
                raise StateError(
                    "Project slug must be kebab-case: start with a letter, then a-z, 0-9, hyphens."
                )
            title = body.get("title")
            title_s = str(title).strip() if title is not None else None
            private = body.get("private")
            if private is not None and not isinstance(private, bool):
                raise StateError("private must be a boolean")
            no_remote = body.get("no_remote", False)
            if not isinstance(no_remote, bool):
                raise StateError("no_remote must be a boolean")
            autonomy = body.get("autonomy")
            autonomy_s = str(autonomy).strip().lower() if autonomy else None
            project_dir = init_project(
                slug,
                from_hub=True,
                projects_dir=self.server.projects_dir,
                title=title_s or None,
                autonomy=autonomy_s,
                create_remote=not (no_remote or self.server.no_remote_default),
                private=private,
            )
            # Ensure board.json exists for immediate UI open.
            try:
                sync_board(project_dir, live_orca=False)
            except Exception:  # pragma: no cover - board sync best-effort at create
                pass
            state = load_state(project_dir) if (project_dir / ".sdd" / "state.json").is_file() else {}
            self._send_json(
                HTTPStatus.CREATED,
                {
                    "ok": True,
                    "slug": slug,
                    "path": project_dir.as_posix(),
                    "board_url": f"/p/{slug}/",
                    "title": state.get("title") or title_s or slug,
                    "stage": state.get("current_stage"),
                },
            )
        except StateError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:  # pragma: no cover
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def _handle_project_get(self, route: str, query: str) -> None:
        # /p/<slug>/...
        parts = [p for p in route.split("/") if p]
        if len(parts) < 2 or parts[0] != "p":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Invalid project path"})
            return
        slug = parts[1]
        try:
            validate_project_slug(slug)
        except StateError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid project slug"})
            return
        project_dir = self.server.project_dir(slug)
        if not project_dir.is_dir() or not (project_dir / ".sdd").is_dir():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Project not found: {slug}"})
            return

        rest = "/" + "/".join(parts[2:]) if len(parts) > 2 else "/"
        if rest in {"/", "/index.html"}:
            self._serve_file(self.server.board_ui_dir / "index.html", "text/html; charset=utf-8")
            return
        if rest == "/styles.css":
            self._serve_file(self.server.board_ui_dir / "styles.css", "text/css; charset=utf-8")
            return
        if rest == "/app.js":
            self._serve_file(
                self.server.board_ui_dir / "app.js",
                "application/javascript; charset=utf-8",
            )
            return
        if rest == "/sample-board.json":
            self._serve_file(self.server.board_ui_dir / "sample-board.json", "application/json; charset=utf-8")
            return
        if rest == "/api/board":
            try:
                self._send_json(HTTPStatus.OK, self._board_payload(project_dir))
            except Exception as exc:  # pragma: no cover
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return
        if rest == "/api/artifact":
            self._handle_artifact(project_dir, query)
            return
        if rest == "/api/stream":
            self._handle_stream(project_dir)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown project route: {rest}"})

    def _handle_artifact(self, project_dir: Path, query_string: str) -> None:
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
        sdd_resolved = (project_dir / ".sdd").resolve()
        candidate = (sdd_resolved / rel_norm).resolve()
        if not candidate.is_relative_to(sdd_resolved) or candidate == sdd_resolved:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Path must stay inside .sdd directory"})
            return
        if not candidate.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Artifact not found: {rel_norm}"})
            return
        content = candidate.read_text(encoding="utf-8", errors="replace")
        self._send_json(HTTPStatus.OK, {"path": rel_norm, "content": content})

    def _handle_stream(self, project_dir: Path) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        board_path = project_dir / ".sdd" / "board.json"
        state_path = project_dir / ".sdd" / "state.json"

        def emit_board(board: dict[str, Any]) -> None:
            payload = f"event: board\ndata: {json.dumps(board, ensure_ascii=False)}\n\n"
            self.wfile.write(payload.encode("utf-8"))
            self.wfile.flush()

        try:
            initial = self._board_payload(project_dir)
            emit_board(initial)
            last_board_mtime = board_path.stat().st_mtime if board_path.is_file() else 0.0
            last_state_mtime = state_path.stat().st_mtime if state_path.is_file() else 0.0
            last_emitted_at = initial.get("updated_at")
            while not self.server.stop_event.is_set():
                time.sleep(0.5)
                if self.server.stop_event.is_set():
                    break
                cur_state = state_path.stat().st_mtime if state_path.is_file() else 0.0
                cur_board = board_path.stat().st_mtime if board_path.is_file() else 0.0
                if self.server.live_orca:
                    updated = self.server.sync_board_safe(project_dir)
                    new_board = board_path.stat().st_mtime if board_path.is_file() else 0.0
                    if updated.get("updated_at") != last_emitted_at or new_board > last_board_mtime:
                        emit_board(updated)
                        last_emitted_at = updated.get("updated_at")
                        last_board_mtime = new_board
                        last_state_mtime = cur_state
                elif cur_state > last_state_mtime:
                    updated = self.server.sync_board_safe(project_dir)
                    emit_board(updated)
                    last_state_mtime = cur_state
                    last_board_mtime = board_path.stat().st_mtime if board_path.is_file() else 0.0
                    last_emitted_at = updated.get("updated_at")
                elif cur_board > last_board_mtime:
                    updated = json.loads(board_path.read_text(encoding="utf-8"))
                    emit_board(updated)
                    last_board_mtime = cur_board
                    last_emitted_at = updated.get("updated_at")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


def serve_factory(
    *,
    projects_dir: Path | str | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    live_orca: bool = False,
    open_browser: bool = True,
    no_remote: bool = False,
    board_ui_dir: Path | None = None,
) -> None:
    """Run the Factory Farm hub UI until interrupted."""
    root = resolve_projects_dir(projects_dir)
    root.mkdir(parents=True, exist_ok=True)
    ui_dir = board_ui_dir if board_ui_dir is not None else (PACKAGE_ROOT / "board")
    stop_event = threading.Event()
    server = FactoryLauncherHTTPServer(
        (host, port),
        root,
        ui_dir,
        stop_event,
        live_orca=live_orca,
        no_remote_default=no_remote,
    )
    url = f"http://{host}:{port}/"
    typer_echo = print
    typer_echo(f"Factory Farm running at {url}")
    typer_echo(f"Projects directory: {root.resolve()}")
    typer_echo("Open a project from the hub, or create a new one in the UI.")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # pragma: no cover
            pass
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.shutdown()
        server.server_close()
