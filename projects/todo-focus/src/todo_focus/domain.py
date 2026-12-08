"""Pure domain rules, validation, normalization, filtering, and deterministic sorting.

Covers:
- REQ-001 (AC-001.1, AC-001.2, AC-001.3, AC-001.4): Task field validation, tag
  normalization, strict Gregorian YYYY-MM-DD deadline validation, read-only filtering.
- REQ-002 (AC-002.1, AC-002.2, AC-002.3): UTC overdue computation, exact tag vs
  substring q matching (Cyrillic & Latin), deterministic sort order.
- REQ-003 (AC-003.1, AC-003.3, AC-003.4): Pomodoro focus session duration and
  client_session_id validation.
- REQ-004 (AC-004.1, AC-004.2, AC-004.3): Markdown export query filter validation.
- NFR-002: Zero third-party runtime dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import re
from typing import Any

VALID_PRIORITIES: frozenset[str] = frozenset({"high", "medium", "low"})
PRIORITY_RANK: dict[str, int] = {"high": 0, "medium": 1, "low": 2}
VALID_TASK_STATUSES: frozenset[str] = frozenset({"active", "done"})
VALID_LIST_STATUSES: frozenset[str] = frozenset({"all", "active", "done", "overdue"})
READ_ONLY_TASK_FIELDS: frozenset[str] = frozenset(
    {"id", "focus_sessions", "created_at", "updated_at", "completed_at"}
)

MAX_TITLE_LEN = 200
MAX_TAGS_COUNT = 20
MAX_TAG_LEN = 50
DEFAULT_FOCUS_DURATION_SEC = 1500
MIN_FOCUS_DURATION_SEC = 1
MAX_FOCUS_DURATION_SEC = 7200
MAX_CLIENT_SESSION_ID_LEN = 128

# Use \A and \Z so trailing newlines are strictly rejected.
ISO_DATE_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
MULTI_SPACE_RE = re.compile(r" +")


class DomainError(Exception):
    """Typed domain/validation error mapping directly to the API ErrorEnvelope."""

    def __init__(
        self,
        code: str,
        message: str,
        field_errors: dict[str, str] | None = None,
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field_errors: dict[str, str] = dict(field_errors) if field_errors else {}
        self.status_code = status_code

    def to_error_envelope(self) -> dict[str, Any]:
        """Serialize into the canonical OpenAPI ErrorEnvelope shape."""
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "fieldErrors": dict(self.field_errors),
            }
        }


def utc_now_iso() -> str:
    """Return fixed-width UTC ISO-8601 timestamp (YYYY-MM-DDTHH:MM:SS.ffffffZ)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def utc_today_iso() -> str:
    """Return current UTC calendar date (YYYY-MM-DD)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _has_disallowed_control_chars(value: str) -> bool:
    """Return True if value contains ASCII control chars (< 32 or 127)."""
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def validate_title(value: Any, *, field: str = "title") -> str:
    """Validate task title: non-empty trimmed str of 1..200 chars, no NUL byte (REQ-001)."""
    if not isinstance(value, str):
        raise DomainError(
            "VALIDATION_ERROR",
            "Title must be a string",
            {field: "Must be a string between 1 and 200 characters"},
            status_code=400,
        )
    if "\x00" in value:
        raise DomainError(
            "VALIDATION_ERROR",
            "Title must not contain null bytes",
            {field: "Must not contain null bytes"},
            status_code=400,
        )
    trimmed = value.strip()
    if not (1 <= len(trimmed) <= MAX_TITLE_LEN):
        raise DomainError(
            "VALIDATION_ERROR",
            f"Title must be 1..{MAX_TITLE_LEN} characters after trimming",
            {field: f"Must be between 1 and {MAX_TITLE_LEN} characters after trimming"},
            status_code=400,
        )
    return trimmed


def validate_priority(value: Any, *, default: str | None = "medium") -> str:
    """Validate task priority in {'high', 'medium', 'low'} (REQ-001)."""
    if value is None:
        if default is not None:
            value = default
        else:
            raise DomainError(
                "VALIDATION_ERROR",
                "Priority cannot be null",
                {"priority": "Must be one of: high, medium, low"},
                status_code=400,
            )
    if not isinstance(value, str) or value not in VALID_PRIORITIES:
        raise DomainError(
            "VALIDATION_ERROR",
            "Invalid priority value",
            {"priority": "Must be one of: high, medium, low"},
            status_code=400,
        )
    return value


def validate_tags(value: Any) -> list[str]:
    """Validate and normalize tags list[str] per REQ-001 / AC-001.4.

    Rules:
    - Strictly a JSON list of strings (rejects CSV strings, dicts, ints, bools, None).
    - Rejects control chars (including \\r, \\n, \\t, \\0) inside any element.
    - Trims, collapses repeated spaces, discards empty elements, casefolds,
      and deduplicates while preserving first-seen order.
    - Allows printable special chars (< > = ' ").
    - Enforces 1..50 chars per normalized tag and <= 20 unique tags.
    """
    if not isinstance(value, list):
        raise DomainError(
            "VALIDATION_ERROR",
            "Tags must be an array of strings",
            {"tags": "Must be a JSON array of strings"},
            status_code=400,
        )

    normalized_tags: list[str] = []
    seen: set[str] = set()

    for item in value:
        if not isinstance(item, str):
            raise DomainError(
                "VALIDATION_ERROR",
                "Every tag must be a string",
                {"tags": "All tag items must be strings"},
                status_code=400,
            )
        if _has_disallowed_control_chars(item):
            raise DomainError(
                "VALIDATION_ERROR",
                "Tags must not contain control characters",
                {"tags": "Control characters (\\r, \\n, \\t, \\0) are not allowed in tags"},
                status_code=400,
            )

        collapsed = MULTI_SPACE_RE.sub(" ", item.strip()).casefold()
        if not collapsed:
            continue
        if len(collapsed) > MAX_TAG_LEN:
            raise DomainError(
                "VALIDATION_ERROR",
                f"Tag exceeds maximum length of {MAX_TAG_LEN} characters",
                {"tags": f"Each normalized tag must be 1..{MAX_TAG_LEN} characters"},
                status_code=400,
            )
        if collapsed not in seen:
            seen.add(collapsed)
            normalized_tags.append(collapsed)

    if len(normalized_tags) > MAX_TAGS_COUNT:
        raise DomainError(
            "VALIDATION_ERROR",
            f"Too many unique tags (max {MAX_TAGS_COUNT})",
            {"tags": f"At most {MAX_TAGS_COUNT} unique tags are allowed"},
            status_code=400,
        )
    return normalized_tags


def normalize_tag_query(value: str | None) -> str | None:
    """Normalize an optional query tag (trim, collapse spaces, casefold; None if blank) (REQ-002, REQ-004)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise DomainError(
            "VALIDATION_ERROR",
            "Tag query must be a string",
            {"tag": "Must be a string"},
            status_code=400,
        )
    normalized = MULTI_SPACE_RE.sub(" ", value.strip()).casefold()
    return normalized or None


def validate_iso_date(
    value: Any, *, field: str = "deadline", allow_none: bool = True
) -> str | None:
    """Validate strict YYYY-MM-DD regex + real Gregorian calendar date (REQ-001, REQ-004)."""
    if value is None:
        if allow_none:
            return None
        raise DomainError(
            "VALIDATION_ERROR",
            f"{field} is required",
            {field: "Must match YYYY-MM-DD and be a valid Gregorian date"},
            status_code=400,
        )
    if not isinstance(value, str) or not ISO_DATE_RE.fullmatch(value):
        raise DomainError(
            "VALIDATION_ERROR",
            f"Invalid {field} format",
            {field: "Must match YYYY-MM-DD and be a valid Gregorian date"},
            status_code=400,
        )
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise DomainError(
            "VALIDATION_ERROR",
            f"Invalid {field} calendar date",
            {field: "Must match YYYY-MM-DD and be a valid Gregorian date"},
            status_code=400,
        ) from exc
    return value


def validate_create_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate POST /api/tasks payload, ignoring read-only fields (REQ-001, AC-001.1..AC-001.4)."""
    if not isinstance(payload, dict):
        raise DomainError(
            "VALIDATION_ERROR",
            "Request payload must be a JSON object",
            {},
            status_code=400,
        )

    field_errors: dict[str, str] = {}
    cleaned: dict[str, Any] = {}

    if "title" not in payload:
        field_errors["title"] = "Field is required"
    else:
        try:
            cleaned["title"] = validate_title(payload["title"])
        except DomainError as exc:
            field_errors.update(exc.field_errors)

    if "priority" in payload:
        try:
            cleaned["priority"] = validate_priority(payload["priority"], default=None)
        except DomainError as exc:
            field_errors.update(exc.field_errors)
    else:
        cleaned["priority"] = "medium"

    if "tags" in payload:
        try:
            cleaned["tags"] = validate_tags(payload["tags"])
        except DomainError as exc:
            field_errors.update(exc.field_errors)
    else:
        cleaned["tags"] = []

    if "deadline" in payload:
        try:
            cleaned["deadline"] = validate_iso_date(
                payload["deadline"], field="deadline", allow_none=True
            )
        except DomainError as exc:
            field_errors.update(exc.field_errors)
    else:
        cleaned["deadline"] = None

    if "status" in payload:
        raw_status = payload["status"]
        if not isinstance(raw_status, str) or raw_status != "active":
            field_errors["status"] = "New tasks must have status 'active'"
    cleaned["status"] = "active"

    if field_errors:
        raise DomainError(
            "VALIDATION_ERROR",
            "Task validation failed",
            field_errors,
            status_code=400,
        )
    return cleaned


def validate_patch_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate partial PATCH /api/tasks/{id} payload, ignoring read-only fields (REQ-001)."""
    if not isinstance(payload, dict):
        raise DomainError(
            "VALIDATION_ERROR",
            "Request payload must be a JSON object",
            {},
            status_code=400,
        )

    field_errors: dict[str, str] = {}
    updates: dict[str, Any] = {}

    if "title" in payload:
        try:
            updates["title"] = validate_title(payload["title"])
        except DomainError as exc:
            field_errors.update(exc.field_errors)

    if "priority" in payload:
        try:
            updates["priority"] = validate_priority(payload["priority"], default=None)
        except DomainError as exc:
            field_errors.update(exc.field_errors)

    if "tags" in payload:
        try:
            updates["tags"] = validate_tags(payload["tags"])
        except DomainError as exc:
            field_errors.update(exc.field_errors)

    if "deadline" in payload:
        try:
            updates["deadline"] = validate_iso_date(
                payload["deadline"], field="deadline", allow_none=True
            )
        except DomainError as exc:
            field_errors.update(exc.field_errors)

    if "status" in payload:
        raw_status = payload["status"]
        if not isinstance(raw_status, str) or raw_status not in VALID_TASK_STATUSES:
            field_errors["status"] = "Must be 'active' or 'done'"
        else:
            updates["status"] = raw_status

    if field_errors:
        raise DomainError(
            "VALIDATION_ERROR",
            "Task update validation failed",
            field_errors,
            status_code=400,
        )
    return updates


def validate_focus_payload(payload: dict[str, Any] | None) -> tuple[int, str | None]:
    """Validate POST /api/tasks/{id}/focus-sessions payload (REQ-003, AC-003.1..AC-003.4)."""
    if payload is None:
        return DEFAULT_FOCUS_DURATION_SEC, None
    if not isinstance(payload, dict):
        raise DomainError(
            "VALIDATION_ERROR",
            "Request payload must be a JSON object",
            {},
            status_code=400,
        )

    field_errors: dict[str, str] = {}
    duration_sec = DEFAULT_FOCUS_DURATION_SEC
    client_session_id: str | None = None

    if "duration_sec" in payload:
        raw_duration = payload["duration_sec"]
        if (
            isinstance(raw_duration, bool)
            or not isinstance(raw_duration, int)
            or not (MIN_FOCUS_DURATION_SEC <= raw_duration <= MAX_FOCUS_DURATION_SEC)
        ):
            field_errors["duration_sec"] = (
                f"Must be an integer between {MIN_FOCUS_DURATION_SEC} and {MAX_FOCUS_DURATION_SEC}"
            )
        else:
            duration_sec = raw_duration

    if "client_session_id" in payload and payload["client_session_id"] is not None:
        raw_cid = payload["client_session_id"]
        if not isinstance(raw_cid, str) or _has_disallowed_control_chars(raw_cid):
            field_errors["client_session_id"] = (
                f"Must be a string of 1..{MAX_CLIENT_SESSION_ID_LEN} chars without control characters"
            )
        else:
            trimmed_cid = raw_cid.strip()
            if not (1 <= len(trimmed_cid) <= MAX_CLIENT_SESSION_ID_LEN):
                field_errors["client_session_id"] = (
                    f"Must be between 1 and {MAX_CLIENT_SESSION_ID_LEN} characters after trimming"
                )
            else:
                client_session_id = trimmed_cid

    if field_errors:
        raise DomainError(
            "VALIDATION_ERROR",
            "Focus session validation failed",
            field_errors,
            status_code=400,
        )
    return duration_sec, client_session_id


def validate_list_filters(
    status: str | None, tag: str | None, q: str | None
) -> tuple[str, str | None, str | None]:
    """Validate and normalize GET /api/tasks query parameters (REQ-002, AC-002.1..AC-002.3)."""
    field_errors: dict[str, str] = {}

    if status is None:
        norm_status = "all"
    elif not isinstance(status, str) or status not in VALID_LIST_STATUSES:
        field_errors["status"] = "Must be one of: all, active, done, overdue"
        norm_status = "all"
    else:
        norm_status = status

    norm_tag: str | None = None
    try:
        norm_tag = normalize_tag_query(tag)
    except DomainError as exc:
        field_errors.update(exc.field_errors)

    norm_q: str | None = None
    if q is not None:
        if not isinstance(q, str):
            field_errors["q"] = "Must be a string"
        else:
            norm_q = q.strip().casefold() or None

    if field_errors:
        raise DomainError(
            "VALIDATION_ERROR",
            "Invalid task list filters",
            field_errors,
            status_code=400,
        )
    return norm_status, norm_tag, norm_q


def validate_export_filters(
    tag: str | None,
    date_from: str | None,
    date_to: str | None,
    download: str | None,
) -> tuple[str | None, str | None, str | None, bool]:
    """Validate and normalize GET /api/export/markdown query parameters (REQ-004, AC-004.2, AC-004.3)."""
    field_errors: dict[str, str] = {}

    norm_tag: str | None = None
    try:
        norm_tag = normalize_tag_query(tag)
    except DomainError as exc:
        field_errors.update(exc.field_errors)

    norm_from: str | None = None
    try:
        norm_from = validate_iso_date(date_from, field="from", allow_none=True)
    except DomainError as exc:
        field_errors.update(exc.field_errors)

    norm_to: str | None = None
    try:
        norm_to = validate_iso_date(date_to, field="to", allow_none=True)
    except DomainError as exc:
        field_errors.update(exc.field_errors)

    if norm_from is not None and norm_to is not None and norm_from > norm_to:
        field_errors["from"] = "Must be less than or equal to 'to'"
        field_errors["to"] = "Must be greater than or equal to 'from'"

    is_download = False
    if download is None or download == "0":
        is_download = False
    elif download == "1":
        is_download = True
    else:
        field_errors["download"] = "Must be '0' or '1'"

    if field_errors:
        raise DomainError(
            "VALIDATION_ERROR",
            "Invalid export query parameters",
            field_errors,
            status_code=400,
        )
    return norm_tag, norm_from, norm_to, is_download


def compute_is_overdue(
    status: str, deadline: str | None, today_utc: str | None = None
) -> bool:
    """Return True iff task is active with a deadline strictly before today's UTC date (REQ-002)."""
    ref_today = today_utc if today_utc is not None else utc_today_iso()
    return status == "active" and deadline is not None and deadline < ref_today


def task_matches_filters(
    task: dict[str, Any],
    *,
    status: str | None = "all",
    tag: str | None = None,
    q: str | None = None,
    today_utc: str | None = None,
) -> bool:
    """Return True iff task satisfies status, exact casefold tag, and substring q filters (REQ-002)."""
    norm_status, norm_tag, norm_q = validate_list_filters(status, tag, q)

    task_status = task.get("status", "")
    if norm_status == "active" and task_status != "active":
        return False
    if norm_status == "done" and task_status != "done":
        return False
    if norm_status == "overdue" and not compute_is_overdue(
        task_status, task.get("deadline"), today_utc
    ):
        return False

    tags = task.get("tags") or []
    if norm_tag is not None:
        if not any(isinstance(item, str) and item.casefold() == norm_tag for item in tags):
            return False

    if norm_q is not None:
        title_cf = str(task.get("title") or "").casefold()
        if norm_q not in title_cf and not any(
            isinstance(item, str) and norm_q in item.casefold() for item in tags
        ):
            return False

    return True


def task_sort_key(task: dict[str, Any]) -> tuple[Any, ...]:
    """Deterministic sort key: status ASC, priority rank, deadline ASC NULLS LAST, created_at DESC, id DESC."""
    deadline = task.get("deadline")
    created_at = str(task.get("created_at") or "")
    # Invert codepoints with a trailing sentinel (+1) so shorter prefixes sort AFTER longer ones.
    created_desc_key = tuple(-ord(ch) for ch in created_at) + (1,)
    return (
        0 if task.get("status") == "active" else 1,
        PRIORITY_RANK.get(str(task.get("priority", "")), 99),
        deadline is None,
        deadline or "",
        created_desc_key,
        -int(task.get("id", 0)),
    )
