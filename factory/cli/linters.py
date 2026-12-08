"""Deterministic spec and task-plan linters for Factory Farm SDD."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from factory.cli.models import LintResult


REQ_HEADING_RE = re.compile(
    r"^###\s+(REQ-(\d+))\s+(.+?)\s+\[(MUST|SHOULD|COULD|WONT|WON'T)\]\s*$",
    re.IGNORECASE,
)
REQ_ANY_HEADING_RE = re.compile(r"^###\s+(REQ-(\d+))(?:\s+(.*))?$")
AC_LINE_RE = re.compile(r"^[-*]\s+\*{0,2}(AC-(\d+)\.\d+)\*{0,2}(?::|\s)\s*(.+)$")
NFR_HEADING_RE = re.compile(r"^###\s+(NFR-\d+)\s+(.+)$")

VAGUE_ADJECTIVES: tuple[str, ...] = (
    r"быстр\w*",
    r"удобн\w*",
    r"над[её]жн\w*",
    r"безопасн\w*",
    r"fast",
    r"user-friendly",
    r"reliable",
    r"scalable",
    r"easy",
)
VAGUE_ADJ_RE = re.compile(
    r"\b(" + "|".join(VAGUE_ADJECTIVES) + r")\b",
    re.IGNORECASE,
)
MEASURABLE_RE = re.compile(
    r"\d+|(?:\b(?:ms|sec|rps|mb|gb|kb|px)\b)|%|(?:(?<=[\s\d<>=~])(?:мс|с)\b)",
    re.IGNORECASE,
)
CONCRETE_MEASURE_RE = re.compile(
    r'(?:\d+|(?:\b(?:ms|sec|rps|mb|gb|kb|px)\b)|%|(?:(?<=[\s\d<>=~])(?:мс|с)\b)|"[^"\n]+"|\'[^\'\n]+\'|`[^`\n]+`|«[^»\n]+»)',
    re.IGNORECASE,
)

GIVEN_RE = re.compile(r"\bgiven\b", re.IGNORECASE)
WHEN_RE = re.compile(r"\bwhen\b", re.IGNORECASE)
THEN_RE = re.compile(r"\bthen\b", re.IGNORECASE)
RU_GIVEN_RE = re.compile(r"\bдано\b", re.IGNORECASE)
RU_WHEN_RE = re.compile(r"\bкогда\b", re.IGNORECASE)
RU_THEN_RE = re.compile(r"\bтогда\b", re.IGNORECASE)


@dataclass
class ParsedSpec:
    """Structured parse output from .sdd/01-spec.md."""

    sections: list[tuple[str, str]] = field(default_factory=list)
    reqs: dict[str, dict[str, Any]] = field(default_factory=dict)
    acs: dict[str, dict[str, Any]] = field(default_factory=dict)
    nfrs: list[dict[str, Any]] = field(default_factory=list)
    duplicate_reqs: list[str] = field(default_factory=list)
    duplicate_acs: list[str] = field(default_factory=list)
    duplicate_nfrs: list[str] = field(default_factory=list)
    missing_priority_reqs: list[str] = field(default_factory=list)
    req_section_acs: dict[str, list[str]] = field(default_factory=dict)


def _has_gwt(text: str) -> bool:
    """Return True if text contains Given/When/Then or Дано/Когда/Тогда."""
    en_ok = bool(GIVEN_RE.search(text) and WHEN_RE.search(text) and THEN_RE.search(text))
    ru_ok = bool(RU_GIVEN_RE.search(text) and RU_WHEN_RE.search(text) and RU_THEN_RE.search(text))
    return en_ok or ru_ok


def parse_spec_text(text: str) -> ParsedSpec:
    """Parse requirements, acceptance criteria, NFRs, and sections from spec markdown."""
    parsed = ParsedSpec()
    lines = text.splitlines()

    # 1. Collect H2 sections and their bodies.
    current_h2: str | None = None
    h2_lines: list[str] = []
    for line in lines:
        if line.startswith("## "):
            if current_h2 is not None:
                parsed.sections.append((current_h2, "\n".join(h2_lines).strip()))
            current_h2 = line[3:].strip()
            h2_lines = []
        elif current_h2 is not None:
            h2_lines.append(line)
    if current_h2 is not None:
        parsed.sections.append((current_h2, "\n".join(h2_lines).strip()))

    # 2. Parse REQ, AC, and NFR blocks line-by-line.
    active_req_id: str | None = None
    active_ac_id: str | None = None
    active_nfr: dict[str, Any] | None = None
    seen_nfrs: set[str] = set()

    for raw_line in lines:
        stripped = raw_line.strip()

        if stripped.startswith("## "):
            active_req_id = None
            active_ac_id = None
            if active_nfr is not None:
                active_nfr["text"] = (
                    active_nfr["title"] + "\n" + "\n".join(active_nfr["body_lines"])
                ).strip()
                parsed.nfrs.append(active_nfr)
                active_nfr = None
            continue

        if stripped.startswith("### "):
            active_ac_id = None
            if active_nfr is not None:
                active_nfr["text"] = (
                    active_nfr["title"] + "\n" + "\n".join(active_nfr["body_lines"])
                ).strip()
                parsed.nfrs.append(active_nfr)
                active_nfr = None

            req_match = REQ_HEADING_RE.match(stripped)
            if req_match:
                req_id = req_match.group(1).upper()
                req_num = str(int(req_match.group(2)))
                title = " ".join(req_match.group(3).split())
                priority = req_match.group(4).upper().replace("WON'T", "WONT")
                if req_id in parsed.reqs:
                    parsed.duplicate_reqs.append(req_id)
                else:
                    parsed.reqs[req_id] = {
                        "id": req_id,
                        "num": req_num,
                        "title": title,
                        "priority": priority,
                        "description": "",
                        "desc_lines": [],
                        "acs": [],
                    }
                    parsed.req_section_acs.setdefault(req_id, [])
                active_req_id = req_id
                continue

            req_any = REQ_ANY_HEADING_RE.match(stripped)
            if req_any:
                req_id = req_any.group(1).upper()
                parsed.missing_priority_reqs.append(req_id)
                active_req_id = req_id
                parsed.req_section_acs.setdefault(req_id, [])
                continue

            nfr_match = NFR_HEADING_RE.match(stripped)
            if nfr_match:
                active_req_id = None
                nfr_id = nfr_match.group(1).upper()
                nfr_title = " ".join(nfr_match.group(2).split())
                if nfr_id in seen_nfrs:
                    parsed.duplicate_nfrs.append(nfr_id)
                seen_nfrs.add(nfr_id)
                active_nfr = {
                    "id": nfr_id,
                    "title": nfr_title,
                    "body_lines": [],
                    "text": nfr_title,
                }
                continue

            active_req_id = None
            continue

        if active_nfr is not None and stripped:
            active_nfr["body_lines"].append(stripped)

        ac_match = AC_LINE_RE.match(stripped)
        if ac_match:
            ac_id = ac_match.group(1).upper()
            ac_req_num = str(int(ac_match.group(2)))
            ac_text = ac_match.group(3).strip()
            if ac_id in parsed.acs:
                parsed.duplicate_acs.append(ac_id)
                active_ac_id = None
            else:
                parsed.acs[ac_id] = {
                    "id": ac_id,
                    "req_num": ac_req_num,
                    "text": ac_text,
                    "parent_req_id": active_req_id,
                }
                if active_req_id is not None:
                    parsed.req_section_acs.setdefault(active_req_id, []).append(ac_id)
                active_ac_id = ac_id
            continue

        # Support indented continuation lines under an AC bullet.
        if active_ac_id is not None and raw_line.startswith(("  ", "\t")) and stripped and not stripped.startswith(("-", "*", "#")):
            parsed.acs[active_ac_id]["text"] += " " + stripped
        elif active_req_id is not None and active_req_id in parsed.reqs and stripped and active_ac_id is None:
            parsed.reqs[active_req_id]["desc_lines"].append(stripped)
        elif stripped:
            active_ac_id = None

    if active_nfr is not None:
        active_nfr["text"] = (
            active_nfr["title"] + "\n" + "\n".join(active_nfr["body_lines"])
        ).strip()
        parsed.nfrs.append(active_nfr)

    for req_rec in parsed.reqs.values():
        desc_lines = req_rec.pop("desc_lines", [])
        req_rec["description"] = " ".join(desc_lines).strip()

    # Link ACs to REQs by matching numeric prefix or enclosing REQ section.
    num_to_req: dict[str, str] = {rec["num"]: req_id for req_id, rec in parsed.reqs.items()}
    for ac_id, ac_rec in parsed.acs.items():
        owner_id = num_to_req.get(ac_rec["req_num"]) or ac_rec.get("parent_req_id")
        if owner_id and owner_id in parsed.reqs and ac_id not in parsed.reqs[owner_id]["acs"]:
            parsed.reqs[owner_id]["acs"].append(ac_id)

    return parsed


def parse_spec_file(spec_path: Path) -> ParsedSpec:
    """Read and parse .sdd/01-spec.md with explicit UTF-8 encoding."""
    return parse_spec_text(spec_path.read_text(encoding="utf-8"))


def _section_matches(heading: str, keywords: tuple[str, ...], exclude: tuple[str, ...] = ()) -> bool:
    low = heading.lower()
    if any(ex in low for ex in exclude):
        return False
    return any(kw in low for kw in keywords)


def lint_spec(project_dir: Path) -> LintResult:
    """Validate .sdd/01-spec.md structure, REQs, ACs, Given/When/Then, and NFR measurability."""
    spec_path = project_dir / ".sdd" / "01-spec.md"
    if not spec_path.is_file():
        return LintResult(
            ok=False,
            errors=[f"Missing specification file: {spec_path}"],
            warnings=[],
            stats={},
        )

    text = spec_path.read_text(encoding="utf-8")
    parsed = parse_spec_text(text)
    errors: list[str] = []
    warnings: list[str] = []

    # Check required H2 sections exist and are non-empty.
    required_section_specs = [
        (
            "Context & Goals",
            ("контекст", "цели", "обзор", "context", "goal", "overview", "purpose", "vision"),
            (),
        ),
        (
            "Functional Requirements",
            ("функциональн", "требован", "functional", "requirement"),
            ("нефункциональн", "non-functional", "non functional"),
        ),
        (
            "Non-Functional Requirements",
            ("нефункциональн", "non-functional", "non functional", "nfr"),
            (),
        ),
    ]
    for label, keywords, exclude in required_section_specs:
        matches = [
            (h, body)
            for h, body in parsed.sections
            if _section_matches(h, keywords, exclude)
        ]
        if not matches:
            errors.append(f"Missing required section: {label}")
        elif not any(body.strip() for _, body in matches):
            errors.append(f"Required section '{matches[0][0]}' is empty")

    recommended_sections = [
        ("Personas", ("персон", "persona", "users", "роли")),
        ("Out of Scope", ("вне рамок", "out of scope", "non-goals")),
        ("Assumptions", ("допущен", "assumption")),
        ("Glossary", ("глоссар", "glossary")),
    ]
    for label, keywords in recommended_sections:
        matches = [(h, body) for h, body in parsed.sections if _section_matches(h, keywords)]
        if not matches:
            warnings.append(f"Recommended section missing: {label}")
        elif not any(body.strip() for _, body in matches):
            warnings.append(f"Recommended section '{matches[0][0]}' is empty")

    for req_id in parsed.missing_priority_reqs:
        errors.append(
            f"{req_id} heading is missing MoSCoW priority tag [MUST|SHOULD|COULD|WONT]"
        )

    for dup_req in parsed.duplicate_reqs:
        errors.append(f"Duplicate requirement ID: {dup_req}")

    for dup_ac in parsed.duplicate_acs:
        errors.append(f"Duplicate acceptance criterion ID: {dup_ac}")

    for dup_nfr in parsed.duplicate_nfrs:
        errors.append(f"Duplicate NFR ID: {dup_nfr}")

    if not parsed.reqs and not parsed.missing_priority_reqs:
        errors.append("No functional requirements (### REQ-xxx ... [MUST|SHOULD|COULD|WONT]) found")

    # Every REQ must have >= 1 matching AC.
    for req_id, req_rec in parsed.reqs.items():
        prefix_acs = [
            ac_id for ac_id, ac_rec in parsed.acs.items() if ac_rec["req_num"] == req_rec["num"]
        ]
        section_acs = parsed.req_section_acs.get(req_id, [])
        if not prefix_acs and not section_acs:
            errors.append(f"{req_id} has no acceptance criteria (expected AC-{req_id.split('-')[1]}.x)")
        elif not prefix_acs and section_acs:
            warnings.append(
                f"{req_id} has acceptance criteria {section_acs} whose ID prefix does not match {req_id}"
            )

    # Orphan ACs whose prefix number does not map to any REQ.
    known_nums = {rec["num"] for rec in parsed.reqs.values()}
    for ac_id, ac_rec in parsed.acs.items():
        if ac_rec["req_num"] not in known_nums and not ac_rec.get("parent_req_id"):
            errors.append(f"Orphan acceptance criterion {ac_id}: no matching REQ exists")
        if not _has_gwt(ac_rec["text"]):
            errors.append(
                f"{ac_id} must follow Given/When/Then (or Дано/Когда/Тогда) format"
            )

    # NFR measurability check.
    for nfr in parsed.nfrs:
        nfr_text = nfr["text"]
        vague_match = VAGUE_ADJ_RE.search(nfr_text)
        if vague_match and not MEASURABLE_RE.search(nfr_text):
            errors.append(
                f"{nfr['id']} uses vague wording ('{vague_match.group(1)}') without a measurable numeric metric or unit"
            )

    # REQ / AC vague-wording check (warnings only; do not fail lint).
    for req_id, req_rec in parsed.reqs.items():
        req_text = f"{req_rec['title']} {req_rec.get('description', '')}".strip()
        ac_texts = [
            parsed.acs[ac_id]["text"]
            for ac_id in req_rec.get("acs") or []
            if ac_id in parsed.acs
        ]
        req_block_text = " ".join([req_text, *ac_texts]).strip()
        req_vague = VAGUE_ADJ_RE.search(req_text)
        if req_vague and not CONCRETE_MEASURE_RE.search(req_block_text):
            warnings.append(
                f"{req_id} uses vague wording ('{req_vague.group(1)}') without a concrete metric, HTTP code, or quoted literal across REQ and ACs"
            )

    for ac_id, ac_rec in parsed.acs.items():
        ac_text = ac_rec["text"]
        ac_vague = VAGUE_ADJ_RE.search(ac_text)
        if ac_vague and not CONCRETE_MEASURE_RE.search(ac_text):
            warnings.append(
                f"{ac_id} uses vague wording ('{ac_vague.group(1)}') without a concrete metric, HTTP code, or quoted literal"
            )

    priority_counts = {"MUST": 0, "SHOULD": 0, "COULD": 0, "WONT": 0}
    for req in parsed.reqs.values():
        priority_counts[req["priority"]] = priority_counts.get(req["priority"], 0) + 1

    stats = {
        "reqs_count": len(parsed.reqs),
        "must_count": priority_counts["MUST"],
        "should_count": priority_counts["SHOULD"],
        "could_count": priority_counts["COULD"],
        "wont_count": priority_counts["WONT"],
        "acs_count": len(parsed.acs),
        "nfrs_count": len(parsed.nfrs),
    }
    return LintResult(ok=len(errors) == 0, errors=errors, warnings=warnings, stats=stats)


def _normalize_glob(pattern: str) -> tuple[list[str], bool]:
    """Normalize a file/glob pattern into slash-separated path segments."""
    raw = pattern.strip().replace("\\", "/")
    while raw.startswith("./"):
        raw = raw[2:]
    raw = raw.lstrip("/")
    while "//" in raw:
        raw = raw.replace("//", "/")
    trailing_slash = raw.endswith("/")
    raw = raw.rstrip("/")
    if not raw:
        return [], trailing_slash
    segments = raw.split("/")
    if trailing_slash and segments[-1] != "**":
        segments.append("**")
    return segments, trailing_slash


@lru_cache(maxsize=4096)
def _char_globs_overlap(seg1: str, seg2: str) -> bool:
    """Return True if two single-segment glob expressions (supporting * and ?) can match a common string."""
    n, m = len(seg1), len(seg2)

    @lru_cache(maxsize=None)
    def dp(i: int, j: int) -> bool:
        if i == n and j == m:
            return True
        if i < n and seg1[i] == "*":
            return dp(i + 1, j) or (j < m and dp(i, j + 1))
        if j < m and seg2[j] == "*":
            return dp(i, j + 1) or (i < n and dp(i + 1, j))
        if i < n and j < m:
            if seg1[i] == "?" or seg2[j] == "?" or seg1[i] == seg2[j]:
                return dp(i + 1, j + 1)
        return False

    return dp(0, 0)


@lru_cache(maxsize=4096)
def _char_match(text: str, pattern: str) -> bool:
    """Return True if literal single-segment text matches a glob segment supporting * and ?."""
    n, m = len(text), len(pattern)

    @lru_cache(maxsize=None)
    def dp(i: int, j: int) -> bool:
        if i == n and j == m:
            return True
        if j < m and pattern[j] == "*":
            return dp(i, j + 1) or (i < n and dp(i + 1, j))
        if i < n and j < m and (pattern[j] == "?" or text[i] == pattern[j]):
            return dp(i + 1, j + 1)
        return False

    return dp(0, 0)


def matches_glob(path: str, pattern: str) -> bool:
    """Return True if a concrete slash-separated file path matches an owns glob pattern."""
    path_segs, _ = _normalize_glob(path)
    pat_segs, _ = _normalize_glob(pattern)
    if not path_segs or not pat_segs:
        return False

    has_wild = any("*" in s or "?" in s for s in pat_segs)
    if not has_wild and len(pat_segs) < len(path_segs) and path_segs[: len(pat_segs)] == pat_segs:
        return True

    n, m = len(path_segs), len(pat_segs)

    @lru_cache(maxsize=None)
    def dp(i: int, j: int) -> bool:
        if i == n and j == m:
            return True
        if j < m and pat_segs[j] == "**":
            if dp(i, j + 1):
                return True
            if i < n and dp(i + 1, j):
                return True
            return False
        if i < n and j < m and _char_match(path_segs[i], pat_segs[j]):
            return dp(i + 1, j + 1)
        return False

    return dp(0, 0)


def globs_overlap(pattern1: str, pattern2: str) -> bool:
    """Return True if two path/glob patterns can match any common file or nested directory."""
    segs1, _ = _normalize_glob(pattern1)
    segs2, _ = _normalize_glob(pattern2)
    if not segs1 or not segs2:
        return False

    # If one pattern is a literal directory prefix of the other (no wildcards), they collide.
    has_wild1 = any("*" in s or "?" in s for s in segs1)
    has_wild2 = any("*" in s or "?" in s for s in segs2)
    if not has_wild1 and len(segs1) < len(segs2) and segs2[: len(segs1)] == segs1:
        return True
    if not has_wild2 and len(segs2) < len(segs1) and segs1[: len(segs2)] == segs2:
        return True

    n, m = len(segs1), len(segs2)

    @lru_cache(maxsize=None)
    def dp(i: int, j: int) -> bool:
        if i == n and j == m:
            return True
        if i < n and segs1[i] == "**":
            if dp(i + 1, j):
                return True
            if j < m and dp(i, j + 1):
                return True
            return False
        if j < m and segs2[j] == "**":
            if dp(i, j + 1):
                return True
            if i < n and dp(i + 1, j):
                return True
            return False
        if i < n and j < m and _char_globs_overlap(segs1[i], segs2[j]):
            return dp(i + 1, j + 1)
        return False

    return dp(0, 0)


def _compute_transitive_reachability(
    task_ids: list[str], deps_map: dict[str, list[str]]
) -> dict[str, set[str]]:
    """Compute transitive downstream reachability for every task in the DAG."""
    adj: dict[str, list[str]] = {tid: [] for tid in task_ids}
    for tid, deps in deps_map.items():
        for dep in deps:
            if dep in adj:
                adj[dep].append(tid)

    reachable: dict[str, set[str]] = {}
    for start in task_ids:
        seen: set[str] = set()
        queue = deque(adj[start])
        while queue:
            cur = queue.popleft()
            if cur in seen:
                continue
            seen.add(cur)
            queue.extend(adj.get(cur, []))
        reachable[start] = seen
    return reachable


def _detect_cycles(task_ids: list[str], deps_map: dict[str, list[str]]) -> list[list[str]]:
    """Detect directed cycles in task dependencies (edge dep -> task)."""
    adj: dict[str, list[str]] = {tid: [] for tid in task_ids}
    for tid, deps in deps_map.items():
        for dep in deps:
            if dep in adj:
                adj[dep].append(tid)

    color: dict[str, int] = {tid: 0 for tid in task_ids}  # 0=white, 1=gray, 2=black
    stack: list[str] = []
    cycles: list[list[str]] = []

    def dfs(node: str) -> None:
        color[node] = 1
        stack.append(node)
        for nxt in adj[node]:
            if color[nxt] == 1:
                idx = stack.index(nxt)
                cycles.append(stack[idx:] + [nxt])
            elif color[nxt] == 0:
                dfs(nxt)
        stack.pop()
        color[node] = 2

    for tid in task_ids:
        if color[tid] == 0:
            dfs(tid)
    return cycles


def lint_tasks(project_dir: Path) -> LintResult:
    """Validate .sdd/04-tasks.yaml schema, spec coverage, DAG acyclicity, and parallel owns."""
    tasks_path = project_dir / ".sdd" / "04-tasks.yaml"
    spec_path = project_dir / ".sdd" / "01-spec.md"

    if not tasks_path.is_file():
        return LintResult(
            ok=False,
            errors=[f"Missing tasks plan file: {tasks_path}"],
            warnings=[],
            stats={},
        )

    try:
        data = yaml.safe_load(tasks_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return LintResult(
            ok=False,
            errors=[f"Invalid YAML in {tasks_path}: {exc}"],
            warnings=[],
            stats={},
        )

    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(data, dict) or not isinstance(data.get("epics"), list) or not data["epics"]:
        return LintResult(
            ok=False,
            errors=["04-tasks.yaml must contain a non-empty 'epics' list"],
            warnings=[],
            stats={},
        )

    parsed_spec: ParsedSpec | None = None
    owners_by_ac: dict[str, str] = {}
    if spec_path.is_file():
        parsed_spec = parse_spec_file(spec_path)
        owners_by_ac = {
            ac_id: req_id
            for req_id, req in parsed_spec.reqs.items()
            for ac_id in req["acs"]
        }
    else:
        errors.append(f"Missing spec file for cross-checking: {spec_path}")

    seen_ids: set[str] = set()
    tasks_by_id: dict[str, dict[str, Any]] = {}
    task_order: list[str] = []
    deps_map: dict[str, list[str]] = {}
    covered_reqs: set[str] = set()
    subtask_count = 0

    for e_idx, epic in enumerate(data["epics"]):
        if not isinstance(epic, dict):
            errors.append(f"Epic at index {e_idx} must be a mapping")
            continue
        epic_id = epic.get("id")
        if not isinstance(epic_id, str) or not epic_id.strip():
            errors.append(f"Epic at index {e_idx} is missing string 'id'")
            continue
        if epic_id in seen_ids:
            errors.append(f"Duplicate ID across plan: {epic_id}")
        seen_ids.add(epic_id)

        if not isinstance(epic.get("title"), str) or not epic["title"].strip():
            errors.append(f"Epic {epic_id} is missing non-empty 'title'")
        if not isinstance(epic.get("reqs"), list):
            errors.append(f"Epic {epic_id} must define 'reqs' as a list")
        elif parsed_spec is not None:
            for r in epic["reqs"]:
                if r not in parsed_spec.reqs:
                    errors.append(f"Epic {epic_id} references unknown requirement '{r}'")

        epic_tasks = epic.get("tasks")
        if not isinstance(epic_tasks, list):
            errors.append(f"Epic {epic_id} must define 'tasks' as a list")
            continue

        for t_idx, task in enumerate(epic_tasks):
            if not isinstance(task, dict):
                errors.append(f"Task at {epic_id}.tasks[{t_idx}] must be a mapping")
                continue
            tid = task.get("id")
            if not isinstance(tid, str) or not tid.strip():
                errors.append(f"Task at {epic_id}.tasks[{t_idx}] is missing string 'id'")
                continue
            is_dup_task = tid in seen_ids
            if is_dup_task:
                errors.append(f"Duplicate ID across plan: {tid}")
            seen_ids.add(tid)
            if not is_dup_task:
                tasks_by_id[tid] = task
                task_order.append(tid)

            if not isinstance(task.get("title"), str) or not task["title"].strip():
                errors.append(f"Task {tid} is missing non-empty 'title'")

            for req_key in ("reqs", "acs", "owns", "dod"):
                val = task.get(req_key)
                if not isinstance(val, list):
                    errors.append(f"Task {tid} must define '{req_key}' as a list")

            task_req_ids: set[str] = set()
            if isinstance(task.get("reqs"), list):
                if not task["reqs"]:
                    errors.append(f"Task {tid} must reference at least one REQ")
                for req_id in task["reqs"]:
                    if not isinstance(req_id, str) or not req_id.strip():
                        errors.append(f"Task {tid} requirement IDs must be non-empty strings")
                        continue
                    task_req_ids.add(req_id)
                    covered_reqs.add(req_id)
                    if parsed_spec is not None and req_id not in parsed_spec.reqs:
                        errors.append(f"Task {tid} references unknown requirement '{req_id}'")

            if isinstance(task.get("acs"), list):
                if not task["acs"]:
                    errors.append(f"Task {tid} must reference at least one acceptance criterion")
                for ac_id in task["acs"]:
                    if not isinstance(ac_id, str) or not ac_id.strip():
                        errors.append(f"Task {tid} acceptance criterion IDs must be non-empty strings")
                        continue
                    if parsed_spec is None:
                        continue
                    owner = owners_by_ac.get(ac_id)
                    if ac_id not in parsed_spec.acs or owner is None:
                        errors.append(f"Task {tid} references unknown acceptance criterion '{ac_id}'")
                    elif owner not in task_req_ids:
                        errors.append(
                            f"Task {tid} acceptance criterion '{ac_id}' belongs to {owner}, "
                            "which is absent from the task's 'reqs'"
                        )

            size = task.get("size")
            if size not in {"S", "M", "L"}:
                errors.append(f"Task {tid} has invalid size '{size}' (expected S, M, or L)")

            deps = task.get("deps")
            if deps is None:
                errors.append(f"Task {tid} must define 'deps' list (use [] if none)")
                deps = []
            elif not isinstance(deps, list):
                errors.append(f"Task {tid} field 'deps' must be a list")
                deps = []
            if not is_dup_task:
                deps_map[tid] = [str(d) for d in deps]
            else:
                for d in deps:
                    if str(d) not in deps_map.get(tid, []):
                        deps_map.setdefault(tid, []).append(str(d))

            if isinstance(task.get("owns"), list) and not task["owns"]:
                errors.append(f"Task {tid} must declare non-empty 'owns' path patterns")
            if isinstance(task.get("dod"), list) and not task["dod"]:
                errors.append(f"Task {tid} must declare non-empty 'dod' items")

            subtasks = task.get("subtasks")
            if subtasks is None:
                subtasks_list: list[Any] = []
                if size == "L":
                    errors.append(f"Task {tid} has size 'L' and must define at least 2 subtasks")
            elif not isinstance(subtasks, list):
                errors.append(f"Task {tid} field 'subtasks' must be a list")
                subtasks_list = []
            else:
                subtasks_list = subtasks
                if size == "L" and len(subtasks_list) < 2:
                    errors.append(
                        f"Task {tid} has size 'L' and must have >= 2 subtasks (found {len(subtasks_list)})"
                    )

            for s_idx, sub in enumerate(subtasks_list):
                subtask_count += 1
                if not isinstance(sub, dict):
                    errors.append(f"Subtask {tid}.subtasks[{s_idx}] must be a mapping")
                    continue
                sid = sub.get("id")
                stitle = sub.get("title")
                if not isinstance(sid, str) or not sid.strip():
                    errors.append(f"Subtask {tid}.subtasks[{s_idx}] is missing string 'id'")
                else:
                    if sid in seen_ids:
                        errors.append(f"Duplicate ID across plan: {sid}")
                    seen_ids.add(sid)
                if not isinstance(stitle, str) or not stitle.strip():
                    errors.append(f"Subtask {sid or s_idx} under {tid} is missing 'title'")

    # Check MUST requirements coverage.
    if parsed_spec is not None:
        for req_id, req_rec in parsed_spec.reqs.items():
            if req_rec["priority"] == "MUST" and req_id not in covered_reqs:
                errors.append(f"[MUST] requirement {req_id} is not covered by any task")
            elif req_rec["priority"] == "SHOULD" and req_id not in covered_reqs:
                warnings.append(f"[SHOULD] requirement {req_id} is not covered by any task")

    # Validate deps refer to known tasks and contain no self-dependencies.
    for tid, deps in deps_map.items():
        for dep in deps:
            if dep == tid:
                errors.append(f"Task {tid} cannot depend on itself")
            elif dep not in tasks_by_id:
                errors.append(f"Task {tid} depends on unknown task '{dep}'")

    # Cycle detection.
    cycles = _detect_cycles(task_order, deps_map)
    for cycle in cycles:
        errors.append(f"Dependency cycle detected: {' -> '.join(cycle)}")

    # Parallel owns overlap check (only meaningful if DAG edges are well-formed; still safe with cycles).
    reachable = _compute_transitive_reachability(task_order, deps_map)
    for i in range(len(task_order)):
        t1 = task_order[i]
        owns1 = tasks_by_id[t1].get("owns")
        if not isinstance(owns1, list):
            continue
        for j in range(i + 1, len(task_order)):
            t2 = task_order[j]
            owns2 = tasks_by_id[t2].get("owns")
            if not isinstance(owns2, list):
                continue
            # Ordered tasks have a dependency path between them, so they cannot run concurrently.
            if t2 in reachable[t1] or t1 in reachable[t2]:
                continue
            for p1 in owns1:
                for p2 in owns2:
                    if isinstance(p1, str) and isinstance(p2, str) and globs_overlap(p1, p2):
                        errors.append(
                            f"Parallel owns overlap between independent tasks {t1} ('{p1}') and {t2} ('{p2}')"
                        )

    stats = {
        "epics_count": len(data["epics"]),
        "tasks_count": len(tasks_by_id),
        "subtasks_count": subtask_count,
        "covered_reqs": sorted(covered_reqs),
    }
    return LintResult(ok=len(errors) == 0, errors=errors, warnings=warnings, stats=stats)
