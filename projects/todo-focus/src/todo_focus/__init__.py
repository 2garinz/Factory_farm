"""Todo Focus package exports (zero third-party runtime dependencies, NFR-002)."""

from __future__ import annotations

from .db import TaskRepository
from .domain import (
    DomainError,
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

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "DomainError",
    "TaskRepository",
    "compute_is_overdue",
    "normalize_tag_query",
    "task_matches_filters",
    "task_sort_key",
    "utc_now_iso",
    "utc_today_iso",
    "validate_create_payload",
    "validate_export_filters",
    "validate_focus_payload",
    "validate_iso_date",
    "validate_list_filters",
    "validate_patch_payload",
    "validate_priority",
    "validate_tags",
    "validate_title",
]
