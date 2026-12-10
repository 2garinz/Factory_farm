"""Core constants, domain models, and exceptions for Factory Farm CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PACKAGE_ROOT = Path(__file__).resolve().parent.parent


class FactoryError(RuntimeError):
    """Base error for Factory Farm CLI operations."""


class StateError(FactoryError):
    """Raised on invalid state transitions, loop limits, or missing state."""


class ValidationError(FactoryError, ValueError):
    """Raised when spec/task linting or schema validation fails."""


class OrcaError(FactoryError):
    """Raised when Orca CLI execution fails or returns invalid JSON."""


@dataclass(frozen=True)
class StageDef:
    """Definition of a single SDD pipeline stage."""

    id: str
    number: str
    label: str


STAGES: tuple[StageDef, ...] = (
    StageDef("intake", "0", "Intake"),
    StageDef("spec", "1", "Spec"),
    StageDef("grill_me", "2", "Grill-me"),
    StageDef("design", "3", "Design"),
    StageDef("design_review", "3a", "Design Review"),
    StageDef("decompose", "4", "Decompose"),
    StageDef("implement", "5", "Implement"),
    StageDef("code_review", "6", "Code Review"),
    StageDef("qa", "7", "QA"),
    StageDef("sdd_audit", "8", "SDD Audit"),
    StageDef("report", "9", "Report"),
)

STAGE_IDS: tuple[str, ...] = tuple(s.id for s in STAGES)
STAGE_BY_ID: dict[str, StageDef] = {s.id: s for s in STAGES}
STAGE_INDEX: dict[str, int] = {s.id: idx for idx, s in enumerate(STAGES)}

ALLOWED_LOOPBACKS: dict[tuple[str, str], int] = {
    ("grill_me", "spec"): 3,
    ("design_review", "design"): 2,
    ("code_review", "implement"): 3,
    ("qa", "implement"): 5,
    ("sdd_audit", "implement"): 2,
    ("sdd_audit", "spec"): 2,
}

KANBAN_COLUMNS: tuple[str, ...] = (
    "backlog",
    "spec",
    "ready",
    "in_progress",
    "review",
    "changes_requested",
    "testing",
    "sdd_check",
    "done",
    "blocked",
)

KANBAN_COLUMN_SET: frozenset[str] = frozenset(KANBAN_COLUMNS)

# Fallback ring only when pipeline.yaml has no available_vendors / cross_review_map.
# Prefer factory/pipeline.yaml -> available_vendors (priority order) at runtime.
CIRCULAR_REVIEW_MAP: dict[str, str] = {
    "cursor": "antigravity",
    "antigravity": "claude",
    "claude": "codex",
    "codex": "cursor",
}

VALID_VENDORS: tuple[str, ...] = ("claude", "codex", "antigravity", "cursor")
# Default priority when pipeline.yaml omits available_vendors: cursor > antigravity > claude > codex.
DEFAULT_VENDOR_ROTATION: tuple[str, ...] = ("cursor", "antigravity", "claude", "codex")

CARD_TYPES: frozenset[str] = frozenset(
    {"epic", "task", "subtask", "bug", "gap", "spec-change"}
)

AUTONOMY_MODES: frozenset[str] = frozenset({"gated", "autonomous"})
GATE_IDS: tuple[str, ...] = ("G1", "G2", "G3")


@dataclass
class LintResult:
    """Structured result returned by spec and task linters."""

    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize lint result to JSON-friendly dictionary."""
        return {
            "ok": self.ok,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "stats": dict(self.stats),
        }


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted in ISO-8601 with Z suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt
