"""Comprehensive tests for todo_focus.domain and todo_focus.db.

Traceability coverage:
- REQ-001 (AC-001.1, AC-001.2, AC-001.3, AC-001.4)
- REQ-002 (AC-002.1, AC-002.2, AC-002.3)
- REQ-003 (AC-003.1, AC-003.3, AC-003.4)
- REQ-004 (AC-004.1, AC-004.2, AC-004.3)
- NFR-001, NFR-002, NFR-003
"""

from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import sys
import time

import pytest

from todo_focus import (
    DomainError,
    TaskRepository,
    compute_is_overdue,
    normalize_tag_query,
    task_matches_filters,
    task_sort_key,
    utc_now_iso,
    utc_today_iso,
    validate_create_payload,
    validate_export_filters,
    validate_focus_payload,
    validate_iso_date,
    validate_list_filters,
    validate_patch_payload,
    validate_priority,
    validate_tags,
    validate_title,
)


@pytest.fixture()
def repo(tmp_path: Path) -> TaskRepository:
    """Return an isolated TaskRepository backed by a temporary SQLite WAL file."""
    return TaskRepository(tmp_path / "todo_focus.db")


def _insert_bulk_tasks(repo: TaskRepository, count: int = 2000) -> None:
    """Seed ``count`` realistic tasks (up to 20 tags each) inside one transaction."""
    with repo._write_tx() as conn:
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
                f"Подготовить отчёт #{i} для Клиента Alpha"
                if i % 2 == 0
                else f"Implement feature #{i} for Sprint"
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
                    i % 5,
                    created_at,
                    created_at,
                    completed_at,
                ),
            )


def test_REQ_001_AC_001_1_create_task_defaults_and_readonly_ignored(tmp_path: Path) -> None:
    """REQ-001 / AC-001.1: Create task persists defaults and ignores read-only server fields."""
    db_file = tmp_path / "nested" / "tasks.db"
    repo = TaskRepository(db_file)

    created = repo.create_task(
        {
            "id": 9999,
            "title": "  Сверстать лендинг\r\nс адаптивом  ",
            "status": "active",
            "focus_sessions": 42,
            "created_at": "1999-01-01T00:00:00.000000Z",
            "updated_at": "1999-01-01T00:00:00.000000Z",
            "completed_at": "1999-01-01T00:00:00.000000Z",
            "deadline": "2020-02-29",
        }
    )

    assert created["id"] == 1
    assert created["title"] == "Сверстать лендинг\r\nс адаптивом"
    assert created["priority"] == "medium"
    assert created["tags"] == []
    assert created["deadline"] == "2020-02-29"
    assert created["status"] == "active"
    assert created["is_overdue"] is True
    assert created["focus_sessions"] == 0
    assert created["completed_at"] is None
    assert created["created_at"].endswith("Z")
    assert created["updated_at"] == created["created_at"]

    # Persistence verified via a fresh repository instance.
    reopened = TaskRepository(db_file)
    fetched = reopened.get_task(created["id"])
    assert fetched == created
    assert reopened.health() == {"ok": True, "db": "connected", "tasks_count": 1}


def test_REQ_001_AC_001_2_status_lifecycle_preserves_completed_at_and_focus_sessions(
    repo: TaskRepository,
) -> None:
    """REQ-001 / AC-001.2: active->done->edit->active lifecycle invariants."""
    task = repo.create_task(
        {"title": "Client milestone", "priority": "high", "tags": ["Work"], "deadline": "2020-01-01"}
    )
    tid = task["id"]

    code1, res1 = repo.record_focus_session(tid, {"duration_sec": 1500, "client_session_id": "s-1"})
    code2, res2 = repo.record_focus_session(tid, {"duration_sec": 900, "client_session_id": "s-2"})
    assert code1 == 201 and res1["task"]["focus_sessions"] == 1
    assert code2 == 201 and res2["task"]["focus_sessions"] == 2

    # active -> done sets completed_at and clears overdue
    done_task = repo.patch_task(tid, {"status": "done"})
    original_completed_at = done_task["completed_at"]
    assert done_task["status"] == "done"
    assert original_completed_at is not None and original_completed_at.endswith("Z")
    assert done_task["is_overdue"] is False
    assert done_task["focus_sessions"] == 2

    time.sleep(0.01)

    # Edits while done (with and without status='done') preserve original completed_at
    edited_done = repo.patch_task(
        tid,
        {
            "title": "Client milestone updated",
            "tags": ["Client", "Done"],
            "completed_at": "1990-01-01T00:00:00.000000Z",
            "focus_sessions": 999,
        },
    )
    assert edited_done["title"] == "Client milestone updated"
    assert edited_done["tags"] == ["client", "done"]
    assert edited_done["completed_at"] == original_completed_at
    assert edited_done["focus_sessions"] == 2

    re_done = repo.patch_task(tid, {"status": "done"})
    assert re_done["completed_at"] == original_completed_at

    # Clearing deadline vs omitting deadline
    cleared_dl = repo.patch_task(tid, {"deadline": None})
    assert cleared_dl["deadline"] is None
    assert cleared_dl["completed_at"] == original_completed_at

    # done -> active clears completed_at while keeping focus_sessions & history intact
    reopened = repo.patch_task(tid, {"status": "active"})
    assert reopened["status"] == "active"
    assert reopened["completed_at"] is None
    assert reopened["focus_sessions"] == 2
    assert len(repo.list_focus_sessions(tid)) == 2


def test_REQ_001_AC_001_3_validation_errors_404_and_cascade_delete(repo: TaskRepository) -> None:
    """REQ-001 / AC-001.3: Reject invalid fields/dates/status with 400, 404 missing, 204 cascade delete."""
    # Title validation
    for bad_title in ["", "   ", "\t\n", "a" * 201, "bad\x00title", None, 123]:
        with pytest.raises(DomainError) as exc_info:
            validate_title(bad_title)
        assert exc_info.value.status_code == 400
        assert exc_info.value.code == "VALIDATION_ERROR"
        assert "title" in exc_info.value.field_errors

    assert validate_title("a" * 200) == "a" * 200
    assert validate_title("a") == "a"

    # Priority validation
    assert validate_priority(None) == "medium"
    for valid_prio in ("high", "medium", "low"):
        assert validate_priority(valid_prio) == valid_prio
    for bad_prio in ("HIGH", "urgent", "", None, 1, True):
        with pytest.raises(DomainError) as exc_info:
            validate_priority(bad_prio, default=None)
        assert exc_info.value.status_code == 400

    # POST status != active rejected; non-dict payloads rejected
    for bad_status in ("done", "pending", "", None, 123):
        with pytest.raises(DomainError) as exc_info:
            repo.create_task({"title": "Task", "status": bad_status})
        assert exc_info.value.status_code == 400
        assert "status" in exc_info.value.field_errors

    with pytest.raises(DomainError) as exc_info:
        validate_create_payload(["not", "a", "dict"])  # type: ignore[arg-type]
    assert exc_info.value.status_code == 400

    with pytest.raises(DomainError) as exc_info:
        validate_patch_payload(["not", "a", "dict"])  # type: ignore[arg-type]
    assert exc_info.value.status_code == 400

    # Strict YYYY-MM-DD + Gregorian date validation
    for bad_date in [
        "",
        "2026-02-30",
        "2026-02-29",
        "20260228",
        "2026-W09-6",
        "08.12.2026",
        "2026-12-08\n",
        " 2026-12-08 ",
        12345,
        True,
    ]:
        with pytest.raises(DomainError) as exc_info:
            validate_iso_date(bad_date)
        assert exc_info.value.status_code == 400
        assert "deadline" in exc_info.value.field_errors

    with pytest.raises(DomainError):
        validate_iso_date(None, allow_none=False)

    # PATCH rejects null for non-nullable fields and invalid status
    task = repo.create_task({"title": "Valid", "deadline": "2026-12-10"})
    tid = task["id"]
    for patch_bad in [
        {"title": None},
        {"priority": None},
        {"tags": None},
        {"status": None},
        {"status": "archived"},
        {"deadline": "2026-02-29"},
    ]:
        with pytest.raises(DomainError) as exc_info:
            repo.patch_task(tid, patch_bad)
        assert exc_info.value.status_code == 400

    # Missing IDs -> 404
    for op in (
        lambda: repo.get_task(99999),
        lambda: repo.patch_task(99999, {"title": "Nope"}),
        lambda: repo.delete_task(99999),
    ):
        with pytest.raises(DomainError) as exc_info:
            op()
        assert exc_info.value.status_code == 404
        assert exc_info.value.code == "TASK_NOT_FOUND"

    # ON DELETE CASCADE removes focus_sessions rows
    repo.record_focus_session(tid, {"duration_sec": 600, "client_session_id": "del-uuid"})
    assert len(repo.list_focus_sessions(tid)) == 1
    repo.delete_task(tid)

    with pytest.raises(DomainError) as exc_info:
        repo.get_task(tid)
    assert exc_info.value.status_code == 404

    with sqlite3.connect(repo.db_path) as raw_conn:
        remaining = raw_conn.execute(
            "SELECT COUNT(*) FROM focus_sessions WHERE task_id = ?", (tid,)
        ).fetchone()[0]
    assert remaining == 0


def test_REQ_001_AC_001_4_tags_contract_normalization_and_limits(repo: TaskRepository) -> None:
    """REQ-001 / AC-001.4: Strict list[str] tags, control char rejection, normalization, limits."""
    # Non-list / CSV / non-str items rejected
    for bad_tags in ["work,home", {"a": 1}, 123, True, None, [123], [None], [True]]:
        with pytest.raises(DomainError) as exc_info:
            validate_tags(bad_tags)
        assert exc_info.value.status_code == 400
        assert "tags" in exc_info.value.field_errors

    # Control chars rejected (even inside whitespace-only tags)
    for ctrl in ("\r", "\n", "\t", "\x00", "\x1f", "\x7f"):
        with pytest.raises(DomainError) as exc_info:
            validate_tags([f"tag{ctrl}x"])
        assert exc_info.value.status_code == 400

    # Length > 50 and > 20 unique tags rejected
    with pytest.raises(DomainError) as exc_info:
        validate_tags(["a" * 51])
    assert exc_info.value.status_code == 400

    with pytest.raises(DomainError) as exc_info:
        validate_tags([f"t{i}" for i in range(21)])
    assert exc_info.value.status_code == 400

    # Normalization: trim, collapse spaces, discard empty, casefold, preserve order & printable specials
    created = repo.create_task(
        {
            "title": "XSS & tag normalization test",
            "tags": [
                "  Work   Team ",
                "work team",
                "",
                "   ",
                "<img src=x onerror='window.__xss=2'>",
                "ПроЕкТ  А",
                "проект а",
                "  " + "x" * 50 + "  ",
            ],
        }
    )
    assert created["tags"] == [
        "work team",
        "<img src=x onerror='window.__xss=2'>",
        "проект а",
        "x" * 50,
    ]

    # Duplicates collapsing below 20 unique tags succeed
    twenty_unique = ["dup", "DUP"] + [f"u-{i}" for i in range(19)]
    assert len(validate_tags(twenty_unique)) == 20


def test_REQ_002_AC_002_1_AC_002_2_AC_002_3_filtering_overdue_and_deterministic_sort(
    repo: TaskRepository,
) -> None:
    """REQ-002 / AC-002.1, AC-002.2, AC-002.3: UTC overdue boundaries, exact tag vs substring q, sorting."""
    today = "2026-12-08"

    t_past_active = repo.create_task(
        {"title": "Overdue task", "priority": "low", "tags": ["work"], "deadline": "2026-12-07"}
    )
    t_today_active = repo.create_task(
        {"title": "Due today", "priority": "high", "tags": ["homework"], "deadline": today}
    )
    t_future_active = repo.create_task(
        {"title": "Отчёт для Клиента", "priority": "high", "tags": ["Work", "Клиент"], "deadline": "2026-12-10"}
    )
    t_nodl_active = repo.create_task(
        {"title": "No deadline medium", "priority": "medium", "tags": ["misc"]}
    )
    t_done_past = repo.create_task(
        {"title": "Completed overdue", "priority": "high", "tags": ["work"], "deadline": "2026-12-01"}
    )
    repo.patch_task(t_done_past["id"], {"status": "done"})

    # AC-002.1: compute_is_overdue & status=active|done|overdue
    assert compute_is_overdue("active", "2026-12-07", today) is True
    assert compute_is_overdue("active", today, today) is False
    assert compute_is_overdue("active", None, today) is False
    assert compute_is_overdue("done", "2026-12-07", today) is False

    res_overdue = repo.list_tasks(status="overdue", today_utc=today)
    assert [t["id"] for t in res_overdue["items"]] == [t_past_active["id"]]

    res_active = repo.list_tasks(status="active", today_utc=today)
    assert {t["id"] for t in res_active["items"]} == {
        t_past_active["id"],
        t_today_active["id"],
        t_future_active["id"],
        t_nodl_active["id"],
    }

    res_done = repo.list_tasks(status="done", today_utc=today)
    assert [t["id"] for t in res_done["items"]] == [t_done_past["id"]]

    # AC-002.2: Exact tag=Work excludes 'homework', q searches title & tags (Cyrillic + Latin)
    res_tag_work = repo.list_tasks(status="active", tag="  Work  ", today_utc=today)
    assert {t["id"] for t in res_tag_work["items"]} == {t_future_active["id"], t_past_active["id"]}

    res_q_cyr = repo.list_tasks(q="клиент", today_utc=today)
    assert [t["id"] for t in res_q_cyr["items"]] == [t_future_active["id"]]

    res_q_home = repo.list_tasks(q="home", today_utc=today)
    assert [t["id"] for t in res_q_home["items"]] == [t_today_active["id"]]

    # Blank tag/q ignored
    res_blank = repo.list_tasks(status="all", tag="   ", q="   ", today_utc=today)
    assert res_blank["total"] == 5

    # AC-002.3: Zero matches -> 200 empty list; invalid/empty status -> 400
    empty = repo.list_tasks(status="done", tag="nonexistent", today_utc=today)
    assert empty == {"items": [], "total": 0}

    for bad_status in ("", "unknown", "open"):
        with pytest.raises(DomainError) as exc_info:
            repo.list_tasks(status=bad_status)
        assert exc_info.value.status_code == 400
        assert "status" in exc_info.value.field_errors

    # Deterministic sort check: active < done, high<medium<low, deadline ASC NULLS LAST, created_at DESC, id DESC
    t_same_prio_1 = repo.create_task({"title": "Same 1", "priority": "high", "deadline": "2026-12-10"})
    t_same_prio_2 = repo.create_task({"title": "Same 2", "priority": "high", "deadline": "2026-12-10"})
    all_items = repo.list_tasks(status="all", today_utc=today)["items"]
    expected_sorted = sorted(all_items, key=task_sort_key)
    assert [t["id"] for t in all_items] == [t["id"] for t in expected_sorted]
    ids_all = [t["id"] for t in all_items]
    assert ids_all.index(t_today_active["id"]) < ids_all.index(t_same_prio_2["id"])
    assert ids_all.index(t_same_prio_2["id"]) < ids_all.index(t_same_prio_1["id"])
    assert ids_all.index(t_nodl_active["id"]) < ids_all.index(t_past_active["id"])
    assert ids_all[-1] == t_done_past["id"]

    # Pure task_matches_filters consistency
    assert task_matches_filters(
        {"title": "Отчёт", "tags": ["Work"], "status": "active", "deadline": "2026-12-07"},
        status="overdue",
        tag="work",
        q="отчёт",
        today_utc=today,
    )
    assert not task_matches_filters(
        {"title": "Homework", "tags": ["homework"], "status": "active", "deadline": None},
        tag="work",
    )


def test_REQ_003_AC_003_1_AC_003_3_AC_003_4_focus_sessions_atomicity_and_idempotency(
    repo: TaskRepository,
) -> None:
    """REQ-003 / AC-003.1, AC-003.3, AC-003.4: Focus session validation, 404/409, and idempotency."""
    t_a = repo.create_task({"title": "Task A"})
    t_b = repo.create_task({"title": "Task B"})
    t_done = repo.create_task({"title": "Task Done"})
    repo.patch_task(t_done["id"], {"status": "done"})

    # Default duration 1500 & None client_session_id
    st1, body1 = repo.record_focus_session(t_a["id"], None)
    assert st1 == 201
    assert body1["session"]["duration_sec"] == 1500
    assert body1["session"]["client_session_id"] is None
    assert body1["task"]["focus_sessions"] == 1

    # Boundary durations (1 and 7200) and multiple None client_session_ids allowed
    st2, body2 = repo.record_focus_session(t_a["id"], {"duration_sec": 1})
    assert st2 == 201 and body2["task"]["focus_sessions"] == 2
    st3, body3 = repo.record_focus_session(t_a["id"], {"duration_sec": 7200, "client_session_id": "  uuid-a1  "})
    assert st3 == 201
    assert body3["session"]["client_session_id"] == "uuid-a1"
    assert body3["task"]["focus_sessions"] == 3

    # AC-003.4: Idempotent replay on Task A -> 200 without increment; on Task B -> 409 conflict
    st_replay, body_replay = repo.record_focus_session(
        t_a["id"], {"duration_sec": 1500, "client_session_id": "uuid-a1"}
    )
    assert st_replay == 200
    assert body_replay["session"]["id"] == body3["session"]["id"]
    assert body_replay["task"]["focus_sessions"] == 3
    assert len(repo.list_focus_sessions(t_a["id"])) == 3

    with pytest.raises(DomainError) as exc_info:
        repo.record_focus_session(t_b["id"], {"duration_sec": 1500, "client_session_id": "uuid-a1"})
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "CLIENT_SESSION_CONFLICT"
    assert repo.get_task(t_b["id"])["focus_sessions"] == 0

    # AC-003.3: 404 missing task, 409 done task, 400 invalid duration_sec / client_session_id
    with pytest.raises(DomainError) as exc_info:
        repo.record_focus_session(88888, {"duration_sec": 1500})
    assert exc_info.value.status_code == 404
    assert exc_info.value.code == "TASK_NOT_FOUND"

    with pytest.raises(DomainError) as exc_info:
        repo.record_focus_session(t_done["id"], {"duration_sec": 1500})
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "TASK_NOT_ACTIVE"

    for bad_dur in (None, True, False, 1500.0, "1500", 0, -1, 7201):
        with pytest.raises(DomainError) as exc_info:
            validate_focus_payload({"duration_sec": bad_dur})
        assert exc_info.value.status_code == 400
        assert "duration_sec" in exc_info.value.field_errors

    for bad_cid in ("", "   ", "x" * 129, "bad\nid", "bad\tid", "bad\x00id", 123):
        with pytest.raises(DomainError) as exc_info:
            validate_focus_payload({"client_session_id": bad_cid})
        assert exc_info.value.status_code == 400
        assert "client_session_id" in exc_info.value.field_errors


def test_REQ_003_AC_003_4_concurrent_focus_sessions_begin_immediate(repo: TaskRepository) -> None:
    """REQ-003 / AC-003.4 / NFR-002: Concurrent identical client_session_id settles to exactly one 201."""
    task = repo.create_task({"title": "Concurrent Pomodoro"})
    tid = task["id"]

    def submit(_idx: int) -> int:
        status, _ = repo.record_focus_session(
            tid, {"duration_sec": 1500, "client_session_id": "concurrent-uuid-1"}
        )
        return status

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(submit, range(8)))

    assert statuses.count(201) == 1
    assert statuses.count(200) == 7
    assert repo.get_task(tid)["focus_sessions"] == 1
    assert len(repo.list_focus_sessions(tid)) == 1


def test_REQ_004_AC_004_1_AC_004_2_AC_004_3_export_queries_and_filters(repo: TaskRepository) -> None:
    """REQ-004 / AC-004.1, AC-004.2, AC-004.3: Export filters validation and completed_at DESC, id DESC order."""
    # Filter validation
    assert validate_export_filters("  Work ", "2026-12-01", "2026-12-08", None) == (
        "work",
        "2026-12-01",
        "2026-12-08",
        False,
    )
    assert validate_export_filters(None, None, None, "0")[3] is False
    assert validate_export_filters(None, None, None, "1")[3] is True

    for bad_params in [
        (None, "", None, None),
        (None, None, "", None),
        (None, "2026-02-30", None, None),
        (None, None, "2026-02-29", None),
        (None, "20260228", None, None),
        (None, "2026-W09-6", None, None),
        (None, "2026-12-10", "2026-12-01", None),
        (None, None, None, ""),
        (None, None, None, "2"),
        (None, None, None, "true"),
    ]:
        with pytest.raises(DomainError) as exc_info:
            validate_export_filters(*bad_params)
        assert exc_info.value.status_code == 400

    # Empty export -> []
    assert repo.list_completed_for_export() == []

    # Seed active + done tasks with controlled completed_at timestamps
    active_t = repo.create_task({"title": "Active excluded", "tags": ["work"]})
    done_1 = repo.create_task({"title": "Done older", "tags": ["work"]})
    done_2 = repo.create_task({"title": "Done same ts low id", "tags": ["work"]})
    done_3 = repo.create_task({"title": "Done same ts high id", "tags": ["work"]})
    done_other_tag = repo.create_task({"title": "Done homework", "tags": ["homework"]})

    with repo._write_tx() as conn:
        conn.execute(
            "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ?",
            ("2026-12-05T10:00:00.000000Z", done_1["id"]),
        )
        conn.execute(
            "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ?",
            ("2026-12-08T10:00:00.000000Z", done_2["id"]),
        )
        conn.execute(
            "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ?",
            ("2026-12-08T10:00:00.000000Z", done_3["id"]),
        )
        conn.execute(
            "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ?",
            ("2026-12-08T11:00:00.000000Z", done_other_tag["id"]),
        )

    exported_work = repo.list_completed_for_export(
        tag="Work", date_from="2026-12-05", date_to="2026-12-08"
    )
    assert [t["id"] for t in exported_work] == [done_3["id"], done_2["id"], done_1["id"]]
    assert active_t["id"] not in {t["id"] for t in exported_work}

    # Narrow date range
    exported_dec8 = repo.list_completed_for_export(
        tag="work", date_from="2026-12-08", date_to="2026-12-08"
    )
    assert [t["id"] for t in exported_dec8] == [done_3["id"], done_2["id"]]


def test_NFR_002_wal_fk_parameterized_and_zero_third_party_imports(repo: TaskRepository) -> None:
    """NFR-002: Verify WAL, foreign_keys=ON, Windows unlink safety, and stdlib-only imports."""
    with repo._connect() as conn:
        journal = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
    assert str(journal).lower() == "wal"
    assert int(fk) == 1

    # Verify short-lived connections leave no permanent lock on Windows when deleting DB files.
    repo.create_task({"title": "Cleanup check"})
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(repo.db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    # Verify zero third-party imports in todo_focus modules
    pkg_dir = Path(__file__).resolve().parents[1] / "src" / "todo_focus"
    for py_file in sorted(pkg_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in sys.stdlib_module_names, f"Non-stdlib import {top} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                assert top in sys.stdlib_module_names, f"Non-stdlib import {top} in {py_file.name}"


def test_NFR_001_2000_tasks_p95_under_50ms(repo: TaskRepository) -> None:
    """NFR-001: 2,000-task SQLite filter/sort/export latency must stay < 50 ms p95."""
    _insert_bulk_tasks(repo, count=2000)

    queries = [
        lambda: repo.list_tasks(status="all", today_utc="2026-12-08"),
        lambda: repo.list_tasks(status="overdue", tag="work", today_utc="2026-12-08"),
        lambda: repo.list_tasks(status="active", tag="tag-10", q="клиент", today_utc="2026-12-08"),
        lambda: repo.list_completed_for_export(tag="work", date_from="2026-12-01", date_to="2026-12-28"),
    ]

    # Warmup
    for fn in queries:
        fn()

    samples_ms: list[float] = []
    for _ in range(10):
        for fn in queries:
            start = time.perf_counter()
            fn()
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            samples_ms.append(elapsed_ms)

    samples_ms.sort()
    p95_index = int(0.95 * len(samples_ms)) - 1
    p95_ms = samples_ms[max(0, p95_index)]
    print(f"\n[NFR-001 benchmark] 2000-task p95={p95_ms:.2f} ms (max={samples_ms[-1]:.2f} ms)")
    assert p95_ms < 50.0, f"Expected p95 < 50 ms on 2,000 tasks, got {p95_ms:.2f} ms"


def test_domain_helpers_misc_edge_cases() -> None:
    """REQ-001..REQ-004: Cover DomainError envelope, multi-field validation, and filter branches."""
    now_iso = utc_now_iso()
    today_iso = utc_today_iso()
    assert len(now_iso) == 27 and now_iso.endswith("Z")
    assert len(today_iso) == 10 and now_iso[:10] == today_iso

    err = DomainError("VALIDATION_ERROR", "Bad input", {"title": "Required"}, status_code=400)
    assert err.to_error_envelope() == {
        "error": {
            "code": "VALIDATION_ERROR",
            "message": "Bad input",
            "fieldErrors": {"title": "Required"},
        }
    }

    with pytest.raises(DomainError) as exc_info:
        validate_create_payload({})
    assert "title" in exc_info.value.field_errors

    with pytest.raises(DomainError) as exc_info:
        validate_create_payload(
            {
                "title": "   ",
                "priority": "urgent",
                "tags": "csv,not,list",
                "deadline": "2026-02-30",
                "status": "done",
            }
        )
    assert set(exc_info.value.field_errors) == {"title", "priority", "tags", "deadline", "status"}

    with pytest.raises(DomainError) as exc_info:
        validate_focus_payload(["bad"])  # type: ignore[arg-type]
    assert exc_info.value.status_code == 400

    assert normalize_tag_query(None) is None
    assert normalize_tag_query("   ") is None
    assert normalize_tag_query("  Foo   BAR ") == "foo bar"
    with pytest.raises(DomainError):
        normalize_tag_query(123)  # type: ignore[arg-type]

    assert validate_list_filters(None, "  ", " ") == ("all", None, None)
    with pytest.raises(DomainError) as exc_info:
        validate_list_filters("all", 123, 456)  # type: ignore[arg-type]
    assert set(exc_info.value.field_errors) == {"tag", "q"}

    with pytest.raises(DomainError) as exc_info:
        validate_export_filters(123, None, None, None)  # type: ignore[arg-type]
    assert "tag" in exc_info.value.field_errors

    done_task = {"title": "Finished", "tags": ["done"], "status": "done", "deadline": "2026-12-01"}
    active_task = {"title": "Active", "tags": ["work"], "status": "active", "deadline": "2026-12-10"}
    assert not task_matches_filters(done_task, status="active")
    assert not task_matches_filters(active_task, status="done")
    assert not task_matches_filters(active_task, status="overdue", today_utc="2026-12-08")
    assert not task_matches_filters(active_task, q="nonexistent")
