"""SQLite WAL repository for Todo Focus tasks and Pomodoro focus sessions.

Covers:
- REQ-001 (AC-001.1..AC-001.4): Task CRUD, status lifecycle (completed_at preservation/clear,
  focus_sessions preservation), ON DELETE CASCADE.
- REQ-002 (AC-002.1..AC-002.3): UTC overdue filtering, exact tag vs substring q matching,
  deterministic sorting.
- REQ-003 (AC-003.1, AC-003.3, AC-003.4): BEGIN IMMEDIATE atomic focus_sessions recording
  with client_session_id idempotency (201/200/409).
- REQ-004 (AC-004.1, AC-004.2): Completed tasks export queries ordered by completed_at DESC, id DESC.
- NFR-001, NFR-002: Zero third-party dependencies, WAL + foreign_keys=ON, 100% parameterized SQL (?).
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from .domain import (
    DomainError,
    compute_is_overdue,
    utc_now_iso,
    utc_today_iso,
    validate_create_payload,
    validate_export_filters,
    validate_focus_payload,
    validate_list_filters,
    validate_patch_payload,
)

_TASK_SELECT_COLS = (
    "id, title, priority, tags_json, deadline, status, "
    "focus_sessions, created_at, updated_at, completed_at"
)

_TASK_LIST_ORDER_BY = (
    "ORDER BY "
    "CASE status WHEN 'active' THEN 0 ELSE 1 END ASC, "
    "CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END ASC, "
    "deadline IS NULL ASC, "
    "deadline ASC, "
    "created_at DESC, "
    "id DESC"
)

_LIST_SQL_BY_STATUS: dict[str, str] = {
    "all": f"SELECT {_TASK_SELECT_COLS} FROM tasks {_TASK_LIST_ORDER_BY}",
    "active": f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE status = ? {_TASK_LIST_ORDER_BY}",
    "done": f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE status = ? {_TASK_LIST_ORDER_BY}",
    "overdue": (
        f"SELECT {_TASK_SELECT_COLS} FROM tasks "
        f"WHERE status = ? AND deadline IS NOT NULL AND deadline < ? {_TASK_LIST_ORDER_BY}"
    ),
}

_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        priority TEXT NOT NULL CHECK(priority IN ('high', 'medium', 'low')),
        tags_json TEXT NOT NULL,
        deadline TEXT,
        status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'done')),
        focus_sessions INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        completed_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS focus_sessions (
        id INTEGER PRIMARY KEY,
        task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        duration_sec INTEGER NOT NULL,
        client_session_id TEXT UNIQUE,
        completed_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_tasks_status_deadline
        ON tasks(status, deadline, created_at DESC, id DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_tasks_completed_sort
        ON tasks(status, completed_at DESC, id DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_focus_sessions_task_id
        ON focus_sessions(task_id, completed_at DESC, id DESC)
    """,
)


def _row_to_task(row: sqlite3.Row, today_utc: str) -> dict[str, Any]:
    """Convert a sqlite3.Row from tasks into the canonical Task DTO."""
    tags: list[str] = json.loads(row["tags_json"])
    status: str = row["status"]
    deadline: str | None = row["deadline"]
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "priority": str(row["priority"]),
        "tags": tags,
        "deadline": deadline,
        "status": status,
        "is_overdue": compute_is_overdue(status, deadline, today_utc),
        "focus_sessions": int(row["focus_sessions"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "completed_at": row["completed_at"],
    }


def _row_to_focus_session(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a sqlite3.Row from focus_sessions into the FocusSession DTO."""
    return {
        "id": int(row["id"]),
        "task_id": int(row["task_id"]),
        "duration_sec": int(row["duration_sec"]),
        "client_session_id": row["client_session_id"],
        "completed_at": str(row["completed_at"]),
    }


class TaskRepository:
    """Thread-safe SQLite WAL repository using short-lived per-operation connections."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a short-lived connection with WAL/FK/busy_timeout and always close it."""
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout = 5000;")
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _write_tx(self) -> Iterator[sqlite3.Connection]:
        """Execute write statements inside an explicit BEGIN IMMEDIATE transaction."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            else:
                conn.execute("COMMIT")

    def init_db(self) -> None:
        """Create tasks and focus_sessions tables and indexes if absent (NFR-002)."""
        with self._write_tx() as conn:
            for stmt in _DDL_STATEMENTS:
                conn.execute(stmt)

    def health(self) -> dict[str, Any]:
        """Return database connectivity status and total task count (NFR-001, NFR-002)."""
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM tasks").fetchone()
            tasks_count = int(row["cnt"]) if row is not None else 0
        return {"ok": True, "db": "connected", "tasks_count": tasks_count}

    def create_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a new active task inside BEGIN IMMEDIATE (REQ-001, AC-001.1)."""
        clean = validate_create_payload(payload)
        now_iso = utc_now_iso()
        today_iso = now_iso[:10]
        tags_json = json.dumps(clean["tags"], ensure_ascii=False)

        with self._write_tx() as conn:
            cur = conn.execute(
                (
                    "INSERT INTO tasks "
                    "(title, priority, tags_json, deadline, status, focus_sessions, created_at, updated_at, completed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)"
                ),
                (
                    clean["title"],
                    clean["priority"],
                    tags_json,
                    clean["deadline"],
                    "active",
                    0,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
        assert row is not None
        return _row_to_task(row, today_iso)

    def get_task(self, task_id: int, *, today_utc: str | None = None) -> dict[str, Any]:
        """Fetch a single task by ID or raise 404 TASK_NOT_FOUND (REQ-001, AC-001.3)."""
        ref_today = today_utc if today_utc is not None else utc_today_iso()
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        if row is None:
            raise DomainError("TASK_NOT_FOUND", f"Task {task_id} not found", {}, status_code=404)
        return _row_to_task(row, ref_today)

    def list_tasks(
        self,
        status: str | None = None,
        tag: str | None = None,
        q: str | None = None,
        today_utc: str | None = None,
    ) -> dict[str, Any]:
        """List and filter tasks with deterministic sort order (REQ-002, NFR-001)."""
        norm_status, norm_tag, norm_q = validate_list_filters(status, tag, q)
        ref_today = today_utc if today_utc is not None else utc_today_iso()

        sql = _LIST_SQL_BY_STATUS[norm_status]
        if norm_status in {"active", "done"}:
            params: tuple[Any, ...] = (norm_status,)
        elif norm_status == "overdue":
            params = ("active", ref_today)
        else:
            params = ()

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        items: list[dict[str, Any]] = []
        for row in rows:
            tags: list[str] = json.loads(row["tags_json"])
            if norm_tag is not None:
                if norm_tag not in tags and not any(t.casefold() == norm_tag for t in tags):
                    continue
            if norm_q is not None:
                title_cf = str(row["title"]).casefold()
                if norm_q not in title_cf and not any(norm_q in t.casefold() for t in tags):
                    continue

            row_status: str = row["status"]
            row_deadline: str | None = row["deadline"]
            items.append(
                {
                    "id": int(row["id"]),
                    "title": str(row["title"]),
                    "priority": str(row["priority"]),
                    "tags": tags,
                    "deadline": row_deadline,
                    "status": row_status,
                    "is_overdue": compute_is_overdue(row_status, row_deadline, ref_today),
                    "focus_sessions": int(row["focus_sessions"]),
                    "created_at": str(row["created_at"]),
                    "updated_at": str(row["updated_at"]),
                    "completed_at": row["completed_at"],
                }
            )

        return {"items": items, "total": len(items)}

    def patch_task(self, task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """Partially update task fields and enforce status/completed_at lifecycle (REQ-001, AC-001.2)."""
        updates = validate_patch_payload(payload)
        now_iso = utc_now_iso()
        today_iso = now_iso[:10]

        with self._write_tx() as conn:
            existing = conn.execute(
                f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if existing is None:
                raise DomainError(
                    "TASK_NOT_FOUND", f"Task {task_id} not found", {}, status_code=404
                )

            new_title = updates.get("title", existing["title"])
            new_priority = updates.get("priority", existing["priority"])
            new_tags_json = (
                json.dumps(updates["tags"], ensure_ascii=False)
                if "tags" in updates
                else existing["tags_json"]
            )
            new_deadline = updates["deadline"] if "deadline" in updates else existing["deadline"]

            old_status: str = existing["status"]
            new_status: str = updates.get("status", old_status)
            if old_status == "active" and new_status == "done":
                new_completed_at: str | None = now_iso
            elif old_status == "done" and new_status == "active":
                new_completed_at = None
            else:
                new_completed_at = existing["completed_at"]

            conn.execute(
                (
                    "UPDATE tasks "
                    "SET title = ?, priority = ?, tags_json = ?, deadline = ?, "
                    "status = ?, updated_at = ?, completed_at = ? "
                    "WHERE id = ?"
                ),
                (
                    new_title,
                    new_priority,
                    new_tags_json,
                    new_deadline,
                    new_status,
                    now_iso,
                    new_completed_at,
                    task_id,
                ),
            )
            updated_row = conn.execute(
                f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()

        assert updated_row is not None
        return _row_to_task(updated_row, today_iso)

    def delete_task(self, task_id: int) -> None:
        """Delete a task (and cascade focus_sessions) or raise 404 (REQ-001, AC-001.3)."""
        with self._write_tx() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            if cur.rowcount == 0:
                raise DomainError(
                    "TASK_NOT_FOUND", f"Task {task_id} not found", {}, status_code=404
                )

    def record_focus_session(
        self, task_id: int, payload: dict[str, Any] | None
    ) -> tuple[int, dict[str, Any]]:
        """Atomically record a completed focus session inside BEGIN IMMEDIATE (REQ-003, AC-003.1..AC-003.4)."""
        duration_sec, client_session_id = validate_focus_payload(payload)
        now_iso = utc_now_iso()
        today_iso = now_iso[:10]

        with self._write_tx() as conn:
            task_row = conn.execute(
                f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if task_row is None:
                raise DomainError(
                    "TASK_NOT_FOUND", f"Task {task_id} not found", {}, status_code=404
                )

            if client_session_id is not None:
                existing_session = conn.execute(
                    "SELECT id, task_id, duration_sec, client_session_id, completed_at "
                    "FROM focus_sessions WHERE client_session_id = ?",
                    (client_session_id,),
                ).fetchone()
                if existing_session is not None:
                    if int(existing_session["task_id"]) == task_id:
                        return (
                            200,
                            {
                                "session": _row_to_focus_session(existing_session),
                                "task": _row_to_task(task_row, today_iso),
                            },
                        )
                    raise DomainError(
                        "CLIENT_SESSION_CONFLICT",
                        "client_session_id already belongs to another task",
                        {"client_session_id": "Already used for another task"},
                        status_code=409,
                    )

            if task_row["status"] != "active":
                raise DomainError(
                    "TASK_NOT_ACTIVE",
                    "Focus sessions can only be recorded for active tasks",
                    {"status": "Task is not active"},
                    status_code=409,
                )

            cur = conn.execute(
                (
                    "INSERT INTO focus_sessions (task_id, duration_sec, client_session_id, completed_at) "
                    "VALUES (?, ?, ?, ?)"
                ),
                (task_id, duration_sec, client_session_id, now_iso),
            )
            conn.execute(
                "UPDATE tasks SET focus_sessions = focus_sessions + 1, updated_at = ? WHERE id = ?",
                (now_iso, task_id),
            )
            session_row = conn.execute(
                "SELECT id, task_id, duration_sec, client_session_id, completed_at "
                "FROM focus_sessions WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
            updated_task_row = conn.execute(
                f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()

        assert session_row is not None and updated_task_row is not None
        return (
            201,
            {
                "session": _row_to_focus_session(session_row),
                "task": _row_to_task(updated_task_row, today_iso),
            },
        )

    def list_completed_for_export(
        self,
        tag: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[dict[str, Any]]:
        """List completed tasks ordered by completed_at DESC, id DESC for export (REQ-004, AC-004.1, AC-004.2)."""
        norm_tag, norm_from, norm_to, _ = validate_export_filters(tag, date_from, date_to, None)
        today_iso = utc_today_iso()

        conditions: list[str] = ["status = ?", "completed_at IS NOT NULL"]
        params: list[Any] = ["done"]
        if norm_from is not None:
            conditions.append("substr(completed_at, 1, 10) >= ?")
            params.append(norm_from)
        if norm_to is not None:
            conditions.append("substr(completed_at, 1, 10) <= ?")
            params.append(norm_to)

        where_clause = " AND ".join(conditions)
        sql = (
            f"SELECT {_TASK_SELECT_COLS} FROM tasks "
            f"WHERE {where_clause} "
            "ORDER BY completed_at DESC, id DESC"
        )

        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            tags: list[str] = json.loads(row["tags_json"])
            if norm_tag is not None:
                if norm_tag not in tags and not any(t.casefold() == norm_tag for t in tags):
                    continue
            results.append(_row_to_task(row, today_iso))
        return results

    def list_focus_sessions(self, task_id: int) -> list[dict[str, Any]]:
        """Return focus session history rows for a task ordered newest-first (REQ-003)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, task_id, duration_sec, client_session_id, completed_at "
                "FROM focus_sessions WHERE task_id = ? ORDER BY completed_at DESC, id DESC",
                (task_id,),
            ).fetchall()
        return [_row_to_focus_session(row) for row in rows]
