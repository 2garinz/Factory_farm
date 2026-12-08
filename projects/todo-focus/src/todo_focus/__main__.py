"""CLI server entrypoint for Todo Focus MVP (`python -m todo_focus`).

Covers:
- REQ-001, REQ-002, REQ-003, REQ-004, REQ-005: Boots ThreadingHTTPServer exposing
  task CRUD, filtering, Pomodoro focus sessions, Markdown export, and static UI.
- NFR-001, NFR-002: Zero third-party runtime dependencies (Python 3.11+ stdlib only),
  graceful shutdown, and explicit UTF-8 output handling.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
import os
from pathlib import Path
import sys
from typing import Any

from .api import create_server

MIN_PORT = 0
MAX_PORT = 65535
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_DB = "todo_focus.db"


def _parse_port(raw_value: str) -> int:
    """Parse and validate a TCP port number in range 0..65535."""
    try:
        port = int(raw_value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid port {raw_value!r}: expected an integer between {MIN_PORT} and {MAX_PORT}"
        ) from exc
    if not (MIN_PORT <= port <= MAX_PORT):
        raise argparse.ArgumentTypeError(
            f"Port {port} out of range: expected an integer between {MIN_PORT} and {MAX_PORT}"
        )
    return port


def _safe_print_utf8(message: str) -> None:
    """Write a line to stdout safely, falling back to explicit UTF-8 bytes if needed."""
    try:
        print(message, flush=True)
    except UnicodeEncodeError:
        sys.stdout.buffer.write((message + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser with environment-backed defaults."""
    default_host = os.environ.get("TODO_FOCUS_HOST") or DEFAULT_HOST
    raw_port_env = os.environ.get("TODO_FOCUS_PORT")
    default_port: int | str = DEFAULT_PORT
    if raw_port_env is not None and raw_port_env != "":
        try:
            parsed_env_port = int(raw_port_env)
        except ValueError:
            default_port = raw_port_env
        else:
            default_port = (
                parsed_env_port
                if MIN_PORT <= parsed_env_port <= MAX_PORT
                else raw_port_env
            )
    default_db = os.environ.get("TODO_FOCUS_DB") or DEFAULT_DB

    parser = argparse.ArgumentParser(
        prog="todo_focus",
        description=(
            "Todo Focus MVP — local task manager, 25-minute Pomodoro timer, "
            "and escaped Markdown client report server."
        ),
    )
    parser.add_argument(
        "--host",
        default=default_host,
        help=f"Bind address (env: TODO_FOCUS_HOST, default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=_parse_port,
        default=default_port,
        help=f"TCP port {MIN_PORT}..{MAX_PORT} (env: TODO_FOCUS_PORT, default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--db",
        default=default_db,
        help=f"SQLite database path (env: TODO_FOCUS_DB, default: {DEFAULT_DB})",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    server_factory: Callable[[str, int, str | Path], Any] = create_server,
) -> int:
    """Parse CLI arguments, boot ThreadingHTTPServer, and handle graceful shutdown."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not isinstance(args.port, int) or isinstance(args.port, bool) or not (
        MIN_PORT <= args.port <= MAX_PORT
    ):
        parser.error(
            f"Port {args.port!r} out of range: expected an integer between {MIN_PORT} and {MAX_PORT}"
        )

    server = server_factory(args.host, args.port, args.db)
    try:
        raw_host, bound_port = server.server_address[:2]
        display_host = str(raw_host) or args.host
        url_host = f"[{display_host}]" if ":" in display_host else display_host
        _safe_print_utf8(
            f"Todo Focus listening on http://{url_host}:{bound_port} (db={args.db})"
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
        return 0
    finally:
        # BaseServer.shutdown() deadlocks if called when serve_forever() never entered its loop.
        shutdown_event = getattr(server, "_BaseServer__is_shut_down", None)
        if hasattr(server, "shutdown") and (
            shutdown_event is None or shutdown_event.is_set()
        ):
            server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
