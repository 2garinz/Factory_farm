"""Cross-vendor reviewer selection and self-contained worker spec rendering."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from factory.cli.models import (
    DEFAULT_VENDOR_ROTATION,
    PACKAGE_ROOT,
    VALID_VENDORS,
    StateError,
    ValidationError,
    utc_now_iso,
)
from factory.cli.state import (
    append_event,
    atomic_write_text,
    load_pipeline_config,
    load_state,
    project_path,
    save_state,
)


DEFAULT_ORCA_WINDOWS_PATH = Path(
    r"C:\Users\2gari\AppData\Local\Programs\orca\resources\bin\orca.exe"
)

ROLE_MUST_DIFFER_FROM: dict[str, tuple[str, ...]] = {
    "interrogator": ("analyst",),
    "design_reviewer": ("architect", "analyst"),
    "auditor": ("analyst", "architect", "reporter"),
    "ui_reviewer": ("ui_designer",),
}

HUB_COMMUNICATION_RULE = (
    "- **Hub communication only:** Communicate ONLY with the Coordinator via "
    "`orca orchestration ask` / `worker_done`. NEVER ask the human to message this "
    "worker chat directly; Coordinator handles all human replies and gates."
)

DEFAULT_ROLE_HINTS: dict[str, str] = {
    "coordinator": "Manage SDD stage progression, Orca DAG orchestration, gates, and state.json sync.",
    "analyst": "Author and refine .sdd/01-spec.md with REQ-xxx [MUST|SHOULD|COULD|WONT] and Given/When/Then ACs.",
    "interrogator": "Challenge .sdd/01-spec.md for ambiguities, edge cases, and missing constraints; write .sdd/02-questions.md.",
    "architect": "Produce .sdd/03-design.md mapping components, contracts, ADRs, and test strategy to REQs.",
    "design_reviewer": "Verify every MUST REQ is covered in .sdd/03-design.md without overengineering.",
    "planner": "Decompose design into .sdd/04-tasks.yaml (Epics -> Tasks -> Subtasks) with disjoint parallel file ownership.",
    "developer": "Follow TDD: write tests referencing REQ/AC IDs first, then implement within owned files.",
    "reviewer": "Perform cross-vendor code review against ACs, design, tests, and security; write .sdd/reviews/<task>-r<N>.md.",
    "qa": "Execute integration and e2e tests covering ACs; log bugs and write .sdd/reports/test-report.md.",
    "auditor": "Verify traceability REQ->AC->Tasks->Tests, detect drift or scope creep; write .sdd/reports/sdd-audit.md.",
    "reporter": "Compile final delivery summary and metrics in .sdd/reports/final-report.md.",
}


def verify_review_approval(
    project_dir: Path,
    task_id: str,
    card: dict[str, Any],
    *,
    branch: str,
    commit_sha: str,
) -> Path:
    """Require the latest review artifact to approve the exact task branch tip."""
    directory = project_dir / ".sdd" / "reviews"
    pattern = re.compile(rf"{re.escape(task_id)}-r([1-9]\d*)\.md")
    reviews: dict[int, Path] = {}
    if directory.is_dir():
        for path in directory.iterdir():
            match = pattern.fullmatch(path.name)
            if match and path.is_file():
                reviews[int(match[1])] = path
    if not reviews:
        raise StateError(f"Cannot merge '{task_id}': missing a code review report in {directory}.")
    round_no = max(reviews)
    report = reviews[round_no]
    author = card.get("author_vendor")
    reviewer = card.get("reviewer_vendor")
    if card.get("review_round") not in (None, 0, round_no):
        raise StateError(f"Cannot merge '{task_id}': missing a report for the current review round.")

    text = report.read_text(encoding="utf-8-sig")
    current_header = f"# Review {task_id} round {round_no} - reviewer: {reviewer}, author: {author}"
    pilot_header = rf"# Code Review {re.escape(task_id)}\s*[—-]\s*round {round_no} \(reviewer: {re.escape(str(reviewer))}, author: {re.escape(str(author))}\)"
    first_line = text.strip().split("\n", 1)[0].strip()
    if first_line != current_header and not re.fullmatch(pilot_header, first_line):
        raise StateError(f"Cannot merge '{task_id}': task, round, or vendors do not match {report.name}.")

    verdicts = re.findall(r"^Verdict:\s*([^\r\n]+)$", text, re.MULTILINE)
    branches = re.findall(r"^- \*\*Branch:\*\*\s*([^\r\n]+)$", text, re.MULTILINE)
    commits = re.findall(r"^- \*\*Commit:\*\*\s*([^\r\n]+)$", text, re.MULTILINE)
    expected_commit = rf"`?{commit_sha}`?(?:\s+\(`?{commit_sha[:7]}`?\))?"
    if len(verdicts) != 1 or verdicts[0].strip() != "approve":
        raise StateError(f"Cannot merge '{task_id}': latest report {report.name} does not approve.")
    if len(branches) != 1 or branches[0].strip().strip('`') != branch:
        raise StateError(f"Cannot merge '{task_id}': review in {report.name} is for another branch.")
    if len(commits) != 1 or not re.fullmatch(expected_commit, commits[0].strip()):
        raise StateError(f"Cannot merge '{task_id}': review in {report.name} is for another commit SHA.")

    dispatch = card.get("review_dispatch")
    if dispatch is not None and (
        not isinstance(dispatch, dict)
        or dispatch.get("round") != round_no
        or dispatch.get("sha") != commit_sha
        or dispatch.get("author_vendor") != author
        or dispatch.get("reviewer_vendor") != reviewer
        or not dispatch.get("task_id")
        or not dispatch.get("dispatch_id")
    ):
        raise StateError(f"Cannot merge '{task_id}': report does not match the recorded review dispatch.")
    return report


def _normalize_vendor_set(vendors: Iterable[str]) -> set[str]:
    return {
        v.strip().lower()
        for v in vendors
        if isinstance(v, str) and v.strip()
    }


def _find_orca_binary_for_probe(orca_bin: str | None = None) -> str | None:
    if orca_bin and orca_bin.strip():
        return orca_bin.strip()
    env_cmd = os.environ.get("ORCA_CLI_COMMAND", "").strip()
    if env_cmd:
        return env_cmd
    which_cmd = shutil.which("orca")
    if which_cmd:
        return which_cmd
    if DEFAULT_ORCA_WINDOWS_PATH.is_file():
        return str(DEFAULT_ORCA_WINDOWS_PATH)
    return None


def _extract_used_percent(entry: dict[str, Any]) -> float | None:
    percents: list[float] = []
    for key in ("session", "weekly", "monthly"):
        window = entry.get(key)
        if isinstance(window, dict):
            val = window.get("usedPercent")
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                percents.append(float(val))
    return max(percents) if percents else None


def _parse_json_lenient(stdout: str) -> Any:
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        for line in reversed(stdout.splitlines()):
            line = line.strip()
            if line.startswith(("{", "[")):
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    continue
        raise


def probe_orca_vendors(
    orca_bin: str | None = None,
    *,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Probe live Orca account status via `orca account list --json`. Never raises."""
    binary = _find_orca_binary_for_probe(orca_bin)
    if not binary:
        return {
            "probe_ok": False,
            "error": "Orca CLI binary not found",
            "vendors": {},
        }

    try:
        proc = subprocess.run(
            [binary, "account", "list", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "probe_ok": False,
            "error": f"Failed to run Orca account probe: {exc}",
            "vendors": {},
        }

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        detail = stderr or stdout or f"exit code {proc.returncode}"
        return {
            "probe_ok": False,
            "error": f"orca account list failed: {detail}",
            "vendors": {},
        }
    if not stdout:
        return {
            "probe_ok": False,
            "error": "Empty output from orca account list",
            "vendors": {},
        }

    try:
        payload = _parse_json_lenient(stdout)
    except json.JSONDecodeError as exc:
        return {
            "probe_ok": False,
            "error": f"Invalid JSON from orca account list: {exc}",
            "vendors": {},
        }

    if not isinstance(payload, dict):
        return {
            "probe_ok": False,
            "error": f"Expected JSON object from orca account list, got {type(payload).__name__}",
            "vendors": {},
        }
    if payload.get("ok") is False:
        return {
            "probe_ok": False,
            "error": str(payload.get("error") or "orca account list returned ok=false"),
            "vendors": {},
        }

    result = payload.get("result")
    if not isinstance(result, dict):
        return {
            "probe_ok": False,
            "error": "Missing result object in orca account list payload",
            "vendors": {},
        }
    rate_limits = result.get("rateLimits")
    if not isinstance(rate_limits, dict):
        return {
            "probe_ok": False,
            "error": "Missing rateLimits in orca account list payload",
            "vendors": {},
        }

    ordered_vendors = tuple(
        dict.fromkeys([*DEFAULT_VENDOR_ROTATION, *sorted(VALID_VENDORS)])
    )
    vendors: dict[str, dict[str, Any]] = {}
    agy_info = result.get("antigravity")

    for vendor in ordered_vendors:
        entry = rate_limits.get(vendor)
        used_percent = _extract_used_percent(entry) if isinstance(entry, dict) else None

        if (
            vendor == "antigravity"
            and isinstance(agy_info, dict)
            and agy_info.get("chatAgySignedOut") is True
        ):
            vendors[vendor] = {
                "available": False,
                "status": "signed_out",
                "reason": "Antigravity is signed out",
                "used_percent": used_percent,
            }
            continue

        if vendor == "cursor" and rate_limits.get("cursorAuthConfigured") is False:
            vendors[vendor] = {
                "available": False,
                "status": "signed_out",
                "reason": "Cursor auth not configured",
                "used_percent": used_percent,
            }
            continue

        if not isinstance(entry, dict):
            vendors[vendor] = {
                "available": False,
                "status": "unknown",
                "reason": "No account status returned by Orca",
                "used_percent": None,
            }
            continue

        status = str(entry.get("status") or "").strip().lower()
        if status != "ok":
            meta = (
                entry.get("usageMetadata")
                if isinstance(entry.get("usageMetadata"), dict)
                else {}
            )
            reason = (
                entry.get("error")
                or meta.get("failureKind")
                or f"status={status or 'unknown'}"
            )
            normalized_status = (
                status
                if status in {"unavailable", "signed_out", "quota_exhausted"}
                else "unavailable"
            )
            vendors[vendor] = {
                "available": False,
                "status": normalized_status,
                "reason": str(reason),
                "used_percent": used_percent,
            }
        elif used_percent is not None and used_percent >= 100:
            vendors[vendor] = {
                "available": False,
                "status": "quota_exhausted",
                "reason": f"quota exhausted ({used_percent:.0f}%)",
                "used_percent": used_percent,
            }
        else:
            vendors[vendor] = {
                "available": True,
                "status": "ok",
                "reason": None,
                "used_percent": used_percent,
            }

    return {
        "probe_ok": True,
        "error": None,
        "vendors": vendors,
    }


def _resolve_probe_result(
    probe: bool,
    probe_result: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if probe_result is not None:
        return probe_result
    if probe:
        return probe_orca_vendors()
    return None


def _dedupe_vendors(vendors: list[str]) -> tuple[str, ...]:
    """Keep first occurrence of each VALID vendor name (order = priority)."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in vendors:
        if not isinstance(raw, str):
            continue
        name = raw.strip().lower()
        if name not in VALID_VENDORS or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return tuple(out)


def _ring_review_map(vendors: tuple[str, ...]) -> dict[str, str]:
    """Build author→next-vendor map for a priority-ordered available pool."""
    if len(vendors) < 2:
        cfg = load_pipeline_config()
        cfg_policy = cfg.get("review_policy") if isinstance(cfg.get("review_policy"), dict) else {}
        pool_lt = cfg_policy.get("allow_same_vendor_when_pool_lt", 2)
        try:
            threshold = int(pool_lt) if pool_lt is not None else 2
        except (TypeError, ValueError):
            threshold = 2
        # Empty map: callers such as pick_reviewer apply the same-vendor waiver.
        if vendors and len(vendors) < threshold:
            return {}
        raise ValidationError(
            "Cross-vendor review needs at least 2 entries in available_vendors "
            f"(got {list(vendors)}). Check `orca account list` or edit factory/pipeline.yaml."
        )
    return {vendors[i]: vendors[(i + 1) % len(vendors)] for i in range(len(vendors))}


def _get_yaml_available_vendors() -> tuple[str, ...]:
    """Return raw priority-ordered Orca agents from pipeline.yaml (before probe/exclusions)."""
    cfg = load_pipeline_config()
    raw = cfg.get("available_vendors")
    if isinstance(raw, list):
        return _dedupe_vendors(raw)

    collected: list[str] = []
    rotation = cfg.get("developer_rotation")
    if isinstance(rotation, list):
        collected.extend(str(v) for v in rotation)
    agents = cfg.get("agents")
    if isinstance(agents, dict):
        for role_cfg in agents.values():
            if not isinstance(role_cfg, dict):
                continue
            agent = role_cfg.get("agent")
            if isinstance(agent, str):
                collected.append(agent)
            rot = role_cfg.get("rotation")
            if isinstance(rot, list):
                collected.extend(str(v) for v in rot)
    vendors = _dedupe_vendors(collected)
    return vendors if vendors else tuple(DEFAULT_VENDOR_ROTATION)


def get_available_vendors(
    *,
    probe: bool = False,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> tuple[str, ...]:
    """Return priority-ordered Orca agents that may be dispatched (pipeline SSOT + optional live probe)."""
    vendors = _get_yaml_available_vendors()
    resolved_probe = _resolve_probe_result(probe, probe_result)
    if resolved_probe is not None:
        if not resolved_probe.get("probe_ok"):
            return ()
        probed_vendors = resolved_probe.get("vendors") or {}
        vendors = tuple(
            v for v in vendors
            if probed_vendors.get(v, {}).get("available") is True
            and probed_vendors[v].get("status", "ok") == "ok"
        )
    excluded_set = _normalize_vendor_set(excluded)
    if excluded_set:
        vendors = tuple(v for v in vendors if v not in excluded_set)
    return vendors


def get_developer_rotation(
    *,
    probe: bool = False,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> tuple[str, ...]:
    """Developer round-robin order: YAML rotation ∩ available, else available."""
    resolved_probe = _resolve_probe_result(probe, probe_result)
    available = get_available_vendors(
        probe=False, excluded=excluded, probe_result=resolved_probe
    )
    available_set = set(available)
    cfg = load_pipeline_config()
    raw = cfg.get("developer_rotation")
    if not isinstance(raw, list):
        agents = cfg.get("agents")
        if isinstance(agents, dict):
            role_cfg = agents.get("developer")
            if isinstance(role_cfg, dict):
                raw = role_cfg.get("rotation")
    if isinstance(raw, list):
        filtered = _dedupe_vendors([v for v in raw if str(v).strip().lower() in available_set])
        if filtered:
            return filtered
    return available


def assert_vendor_available(
    vendor: str,
    *,
    what: str = "vendor",
    probe: bool = False,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> str:
    """Normalize and require vendor ∈ available_vendors."""
    normalized = vendor.strip().lower()
    resolved_probe = _resolve_probe_result(probe, probe_result)
    available = get_available_vendors(
        probe=False, excluded=excluded, probe_result=resolved_probe
    )
    if normalized not in available:
        extra_parts: list[str] = []
        excluded_list = sorted(_normalize_vendor_set(excluded))
        if excluded_list:
            extra_parts.append(f"excluded={excluded_list}")
        if resolved_probe and resolved_probe.get("probe_ok"):
            info = (resolved_probe.get("vendors") or {}).get(normalized)
            if isinstance(info, dict) and not info.get("available", True):
                reason = info.get("reason") or info.get("status")
                extra_parts.append(f"probe={info.get('status')} ({reason})")
        extra = f" [{'; '.join(extra_parts)}]" if extra_parts else ""
        if not available:
            raise ValidationError(
                f"Unavailable {what} '{vendor}': no available Orca vendors remain{extra}. "
                "Check `orca account list` or edit factory/pipeline.yaml -> available_vendors."
            )
        raise ValidationError(
            f"Unavailable {what} '{vendor}'{extra}. Launch only: {', '.join(available)}. "
            "Edit factory/pipeline.yaml -> available_vendors."
        )
    return normalized


def resolve_role_agent(
    role: str,
    *,
    probe: bool = False,
    excluded: Iterable[str] = (),
    avoid_vendors: Iterable[str] = (),
    stage_vendors: dict[str, str] | None = None,
    probe_result: dict[str, Any] | None = None,
) -> str:
    """Pick an available agent for a stage role, enforcing independence constraints."""
    clean_role = role.strip().lower()
    resolved_probe = _resolve_probe_result(probe, probe_result)
    available = get_available_vendors(
        probe=False, excluded=excluded, probe_result=resolved_probe
    )
    if not available:
        excluded_list = sorted(_normalize_vendor_set(excluded))
        raise ValidationError(
            f"No available Orca vendors remain for role '{clean_role}' "
            f"(excluded={excluded_list}). Check `orca account list` or edit factory/pipeline.yaml."
        )

    if clean_role == "developer":
        rotation = get_developer_rotation(
            probe=False, excluded=excluded, probe_result=resolved_probe
        )
        forbidden_set = _normalize_vendor_set(avoid_vendors)
        if forbidden_set:
            for candidate in rotation:
                if candidate not in forbidden_set:
                    return candidate
            raise ValidationError(
                f"Role 'developer' needs an available vendor distinct from "
                f"{sorted(forbidden_set)} (available={list(available)})."
            )
        return rotation[0]

    forbidden_order: list[str] = []
    forbidden_set: set[str] = set()
    for raw_v in avoid_vendors:
        if isinstance(raw_v, str) and raw_v.strip():
            norm = raw_v.strip().lower()
            if norm not in forbidden_set:
                forbidden_set.add(norm)
                forbidden_order.append(norm)
    for dep_role in ROLE_MUST_DIFFER_FROM.get(clean_role, ()):
        dep_vendor = (stage_vendors or {}).get(dep_role) or resolve_role_agent(
            dep_role,
            probe=False,
            excluded=excluded,
            probe_result=resolved_probe,
        )
        if dep_vendor not in forbidden_set:
            forbidden_set.add(dep_vendor)
            forbidden_order.append(dep_vendor)

    cfg = load_pipeline_config()
    agents = cfg.get("agents")
    preferred: str | None = None
    if isinstance(agents, dict):
        role_cfg = agents.get(clean_role)
        if isinstance(role_cfg, dict):
            raw_agent = role_cfg.get("agent")
            if isinstance(raw_agent, str) and raw_agent.strip():
                preferred = raw_agent.strip().lower()

    if preferred and preferred in available and preferred not in forbidden_set:
        return preferred

    if forbidden_set:
        if len(available) >= 2:
            review_map = get_cross_review_map(
                probe=False, excluded=excluded, probe_result=resolved_probe
            )
            mapped = review_map.get(forbidden_order[0])
            if mapped and mapped in available and mapped not in forbidden_set:
                return mapped
        for candidate in available:
            if candidate not in forbidden_set:
                return candidate
        cfg_policy = cfg.get("review_policy") if isinstance(cfg.get("review_policy"), dict) else {}
        pool_lt = cfg_policy.get("allow_same_vendor_when_pool_lt", 2)
        try:
            threshold = int(pool_lt) if pool_lt is not None else 2
        except (TypeError, ValueError):
            threshold = 2
        if len(available) < threshold:
            return available[0]
        raise ValidationError(
            f"Independent role '{clean_role}' needs an available vendor distinct from "
            f"{sorted(forbidden_set)} (available={list(available)}). "
            "Check `orca account list` or edit factory/pipeline.yaml -> available_vendors."
        )

    return available[0]


def summarize_vendor_pool(
    *,
    probe: bool = False,
    excluded: Iterable[str] = (),
    stage_vendors: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Snapshot used by `factory vendors` and Coordinator preflight."""
    probe_result = probe_orca_vendors() if probe else None
    seen_excl: set[str] = set()
    excluded_ordered: list[str] = []
    for raw_v in excluded:
        if isinstance(raw_v, str) and raw_v.strip():
            norm = raw_v.strip().lower()
            if norm not in seen_excl:
                seen_excl.add(norm)
                excluded_ordered.append(norm)

    available = list(
        get_available_vendors(
            probe=False, excluded=excluded_ordered, probe_result=probe_result
        )
    )
    rotation = list(
        get_developer_rotation(
            probe=False, excluded=excluded_ordered, probe_result=probe_result
        )
    )
    warnings: list[str] = []
    try:
        cross_review_map = get_cross_review_map(
            probe=False, excluded=excluded_ordered, probe_result=probe_result
        )
    except ValidationError as exc:
        cross_review_map = {}
        warnings.append(str(exc))

    cfg = load_pipeline_config()
    agents_cfg = cfg.get("agents") if isinstance(cfg.get("agents"), dict) else {}
    roles: dict[str, str] = {}
    if isinstance(agents_cfg, dict):
        for role_name in agents_cfg:
            if isinstance(role_name, str):
                try:
                    roles[role_name] = resolve_role_agent(
                        role_name,
                        stage_vendors=stage_vendors,
                        probe=False,
                        excluded=excluded_ordered,
                        probe_result=probe_result,
                    )
                except ValidationError as exc:
                    roles[role_name] = "unavailable"
                    warnings.append(str(exc))

    summary: dict[str, Any] = {
        "probed": bool(probe_result and probe_result.get("probe_ok")),
        "probe_error": probe_result.get("error") if probe_result else None,
        "excluded_vendors": excluded_ordered,
        "available_vendors": available,
        "developer_rotation": rotation,
        "cross_review_map": cross_review_map,
        "roles": roles,
    }
    if probe:
        summary["probe_vendors"] = (
            dict(probe_result.get("vendors") or {}) if probe_result else {}
        )
    if warnings:
        summary["warnings"] = warnings
    return summary


def get_cross_review_map(
    *,
    probe: bool = False,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Cross-vendor map restricted to available_vendors (YAML preference, then ring)."""
    resolved_probe = _resolve_probe_result(probe, probe_result)
    available = get_available_vendors(
        probe=False, excluded=excluded, probe_result=resolved_probe
    )
    ring = _ring_review_map(available)
    available_set = set(available)

    cfg = load_pipeline_config()
    raw = cfg.get("cross_review_map")
    if not isinstance(raw, dict):
        policy = cfg.get("review_policy")
        raw = policy.get("cross_review_map") if isinstance(policy, dict) else None
    if not isinstance(raw, dict):
        reviewer_cfg = None
        agents = cfg.get("agents")
        if isinstance(agents, dict):
            reviewer_cfg = agents.get("reviewer")
        if isinstance(reviewer_cfg, dict):
            raw = reviewer_cfg.get("cross_review_map")

    preferred: dict[str, str] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if not isinstance(key, str) or not isinstance(value, str):
                continue
            author = key.strip().lower()
            reviewer = value.strip().lower()
            if (
                author in available_set
                and reviewer in available_set
                and author != reviewer
            ):
                preferred[author] = reviewer

    result = dict(ring)
    result.update(preferred)
    # Drop any edge that somehow left the available pool.
    return {
        author: reviewer
        for author, reviewer in result.items()
        if author in available_set and reviewer in available_set and author != reviewer
    }


def pick_reviewer(
    author_vendor: str,
    *,
    probe: bool = False,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> str:
    """Return a distinct available reviewer vendor for a given author."""
    resolved_probe = _resolve_probe_result(probe, probe_result)
    normalized = author_vendor.strip().lower()
    if normalized not in VALID_VENDORS:
        raise ValidationError(f"Unknown author vendor '{author_vendor}'.")
    available = get_available_vendors(
        probe=False, excluded=excluded, probe_result=resolved_probe
    )
    if normalized not in available and available:
        return available[0]  # The author need not still have a live account.
    review_map = get_cross_review_map(
        probe=False, excluded=excluded, probe_result=resolved_probe
    )
    reviewer = review_map.get(normalized)
    if reviewer and reviewer != normalized and reviewer in available:
        return reviewer
    distinct = [v for v in available if v != normalized]
    if distinct:
        return distinct[0]
    cfg = load_pipeline_config()
    cfg_policy = cfg.get("review_policy") if isinstance(cfg.get("review_policy"), dict) else {}
    pool_lt = cfg_policy.get("allow_same_vendor_when_pool_lt", 2)
    try:
        threshold = int(pool_lt) if pool_lt is not None else 2
    except (TypeError, ValueError):
        threshold = 2
    if available and len(available) < threshold:
        return available[0]
    raise ValidationError(
        f"No available cross-vendor reviewer for '{author_vendor}'. "
        f"Map={review_map}; available={list(available)}."
    )


def _find_task_in_yaml(project_dir: Path, task_id: str) -> dict[str, Any] | None:
    """Locate an epic, task, or subtask entry in .sdd/04-tasks.yaml by ID."""
    tasks_path = project_dir / ".sdd" / "04-tasks.yaml"
    if not tasks_path.is_file():
        return None
    data = yaml.safe_load(tasks_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return None
    for epic in data.get("epics") or []:
        if not isinstance(epic, dict):
            continue
        if epic.get("id") == task_id:
            return {"_type": "epic", **epic}
        for task in epic.get("tasks") or []:
            if not isinstance(task, dict):
                continue
            if task.get("id") == task_id:
                return {"_type": "task", "parent": epic.get("id"), **task}
            for sub in task.get("subtasks") or []:
                if isinstance(sub, dict) and sub.get("id") == task_id:
                    return {
                        "_type": "subtask",
                        "parent": task.get("id"),
                        "reqs": task.get("reqs", []),
                        "acs": task.get("acs", []),
                        "owns": task.get("owns", []),
                        "dod": task.get("dod", []),
                        **sub,
                    }
    return None


def pick_reviewer_for_task(
    project_dir: Path,
    task_id: str | None = None,
    author_vendor: str | None = None,
    *,
    probe: bool = False,
) -> str:
    """Pick and persist a cross-vendor reviewer for a task card in state.json."""
    if task_id is None:
        if not author_vendor:
            raise ValidationError("Provide either --author <vendor> or --task <task_id>.")
        return pick_reviewer(author_vendor, probe=probe)

    state = load_state(project_dir)
    cards = state.setdefault("cards", {})
    card = cards.get(task_id)

    if (
        author_vendor
        and isinstance(card, dict)
        and card.get("commit_sha")
        and author_vendor.strip().lower() != card.get("author_vendor")
    ):
        raise StateError(f"Author vendor cannot change after task '{task_id}' has a recorded commit.")

    resolved_author = author_vendor
    if not resolved_author and isinstance(card, dict):
        resolved_author = card.get("author_vendor")
    if not resolved_author:
        yaml_item = _find_task_in_yaml(project_dir, task_id)
        if yaml_item:
            resolved_author = yaml_item.get("author_vendor")

    if not resolved_author:
        raise StateError(
            f"Cannot determine author_vendor for task '{task_id}'. "
            "Pass --author <vendor> or run `plan-to-orca` first."
        )

    review_dispatch = card.get("review_dispatch") if isinstance(card, dict) else None
    snapshot = probe_orca_vendors() if probe else None
    excluded = state.get("degraded_vendors") or []
    reviewer = pick_reviewer(resolved_author, probe_result=snapshot, excluded=excluded)
    available = set(get_available_vendors(probe_result=snapshot, excluded=excluded))
    if (
        isinstance(review_dispatch, dict)
        and review_dispatch.get("author_vendor") == resolved_author
        and review_dispatch.get("reviewer_vendor") in available
        and review_dispatch["reviewer_vendor"] != resolved_author
    ):
        reviewer = review_dispatch["reviewer_vendor"]
    if card is not None:
        card["author_vendor"] = resolved_author.strip().lower()
        card["reviewer_vendor"] = reviewer
        card["updated_at"] = utc_now_iso()
        save_state(project_dir, state)
        append_event(
            project_dir,
            action="reviewer_assigned",
            message=f"Assigned cross-vendor reviewer '{reviewer}' (author='{card['author_vendor']}') for {task_id}",
            stage=state.get("current_stage"),
            card_id=task_id,
            role="reviewer",
            vendor=reviewer,
        )
    return reviewer


def render_worker_spec(
    project_dir: Path,
    role: str,
    task_id: str | None = None,
    vendor: str | None = None,
    output_path: Path | None = None,
    *,
    task_card: dict[str, Any] | None = None,
    probe: bool = False,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> Path:
    """Render a self-contained worker spec combining role instructions and task context."""
    clean_role = role.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", clean_role):
        raise ValidationError("Invalid worker role.")

    state = load_state(project_dir)
    project_slug = state.get("project") or project_dir.name
    project_title = state.get("title") or project_slug

    task_info: dict[str, Any] = {}
    if task_id:
        card = task_card if task_card is not None else (state.get("cards") or {}).get(task_id)
        if isinstance(card, dict):
            task_info = dict(card)
        else:
            yaml_item = _find_task_in_yaml(project_dir, task_id)
            if yaml_item:
                task_info = yaml_item
            else:
                raise StateError(
                    f"Task '{task_id}' not found in state.json or .sdd/04-tasks.yaml"
                )

    resolved_probe = _resolve_probe_result(probe, probe_result)
    available = get_available_vendors(
        probe=False, excluded=excluded, probe_result=resolved_probe
    )

    resolved_vendor = vendor
    if clean_role == "reviewer":
        raw_author = task_info.get("author_vendor")
        author_vendor = (
            raw_author.strip().lower()
            if isinstance(raw_author, str) and raw_author.strip()
            else None
        )
        if not resolved_vendor and task_info.get("reviewer_vendor"):
            resolved_vendor = task_info["reviewer_vendor"]
        candidate_ok = False
        if isinstance(resolved_vendor, str) and resolved_vendor.strip():
            norm_cand = resolved_vendor.strip().lower()
            if norm_cand in available and norm_cand != author_vendor:
                resolved_vendor = norm_cand
                candidate_ok = True
        if not candidate_ok:
            if author_vendor and author_vendor in available:
                resolved_vendor = pick_reviewer(
                    author_vendor,
                    probe=False,
                    excluded=excluded,
                    probe_result=resolved_probe,
                )
            else:
                distinct = [v for v in available if v != author_vendor]
                if not distinct:
                    raise ValidationError(
                        f"No available cross-vendor reviewer distinct from author '{author_vendor}' "
                        f"(available={list(available)})."
                    )
                resolved_vendor = distinct[0]
    else:
        if not resolved_vendor and clean_role == "developer" and task_info.get("author_vendor"):
            resolved_vendor = task_info["author_vendor"]
        if not resolved_vendor:
            resolved_vendor = resolve_role_agent(
                clean_role, probe=False, excluded=excluded, probe_result=resolved_probe
            )
        # Clamp explicit overrides to the available pool when possible.
        try:
            resolved_vendor = assert_vendor_available(
                str(resolved_vendor),
                probe=False,
                excluded=excluded,
                probe_result=resolved_probe,
            )
        except ValidationError:
            resolved_vendor = resolve_role_agent(
                clean_role, probe=False, excluded=excluded, probe_result=resolved_probe
            )

    role_prompt_path = PACKAGE_ROOT / "roles" / f"{clean_role}.md"
    if role_prompt_path.is_file():
        role_instructions = role_prompt_path.read_text(encoding="utf-8").strip()
    else:
        role_instructions = DEFAULT_ROLE_HINTS.get(
            clean_role,
            f"Execute SDD role '{clean_role}' strictly from .sdd/ artifacts.",
        )

    product = project_dir.resolve()
    factory = PACKAGE_ROOT.parent.as_posix()
    quoted_factory = re.sub(r"['\u2018-\u201b]", lambda m: "'" + m[0], factory)
    replacements = {
        "factory/templates/": f"{factory}/factory/templates/",
        "uv run factory ": f"uv run --project '{quoted_factory}' factory ",
    }
    role_instructions = re.sub(
        r"(?<![\w/\\.-])(?:factory/templates/|uv run factory )",
        lambda match: replacements[match[0]],
        role_instructions,
    )
    sdd_root = project_dir / ".sdd"
    read_refs: list[str] = []
    for doc_name in (
        "00-brief.md",
        "01-spec.md",
        "02-questions.md",
        "03-design.md",
        "04-tasks.yaml",
    ):
        if (sdd_root / doc_name).is_file():
            read_refs.append(f".sdd/{doc_name}")
    if not read_refs:
        read_refs = [".sdd/01-spec.md", ".sdd/03-design.md"]
    if clean_role in {"architect", "design_reviewer", "planner", "developer", "reviewer", "qa", "auditor"}:
        from factory.cli.ui_approval import approved_ui_refs

        for ref in approved_ui_refs(project_dir, state):
            read_refs.append(f".sdd/{ref['decision']} (approved UI for {ref['group']})")

    reqs = task_info.get("reqs") or []
    acs = task_info.get("acs") or []
    owns = task_info.get("owns") or []
    dod = task_info.get("dod") or []
    parent = task_info.get("parent")
    task_title = task_info.get("title") or task_id

    lines: list[str] = [
        f"# Worker Spec: {clean_role.upper()}" + (f" — {task_id}" if task_id else ""),
        "",
        f"- **ROLE:** {clean_role}",
        f"- **VENDOR:** {resolved_vendor}",
        f"- **PROJECT:** {project_slug} ({project_title})",
        f"- **PRODUCT ROOT:** {product.as_posix()} (all project paths start here)",
        f"- **FACTORY ROOT:** {factory} (read-only tooling and templates)",
        "- Keep task documents, handoffs and reports under PRODUCT ROOT/.sdd/. "
        "Use .sdd/messages/ for replies and .factory/tmp/ for scratch files in PRODUCT ROOT.",
        "- Set FACTORY_PROJECT_DIR to PRODUCT ROOT for Factory CLI calls. "
        "Keep source edits in the assigned worktree. Never create project files in FACTORY ROOT.",
    ]
    if clean_role == "developer" and task_id:
        # The task spec is exported to Orca before the worktree exists.
        from factory.cli.git_ops import task_worktree_identity, task_worktree_path

        branch, basename = task_worktree_identity(project_slug, task_id)
        worktree = task_worktree_path(project_dir, basename, task_info)
        lines.append(f"- **WORKTREE:** {worktree.as_posix()} (resolve OWN FILES here)")
        lines.append(f"- **BRANCH:** {task_info.get('branch') or branch}")
    if task_id:
        lines.append(
            f"- **TASK:** {task_id} — {task_title}"
            + (f" (parent: {parent})" if parent else "")
        )
        lines.append(f"- **REQS:** {', '.join(reqs) if reqs else 'none'}")
        lines.append(f"- **ACS:** {', '.join(acs) if acs else 'none'}")
        lines.append(f"- **OWN FILES:** {', '.join(owns) if owns else 'follow task scope'}")
        lines.append(f"- **DONE WHEN:** {'; '.join(dod) if dod else 'tests green, lint ok'}")
    lines.append(f"- **READ:** {', '.join(read_refs)}")
    lines.extend(
        [
            "",
            "## Execution Rules",
            "",
            HUB_COMMUNICATION_RULE,
            "",
            "---",
            "",
            f"## Role Instructions (`{clean_role}`)",
            "",
            role_instructions,
            "",
        ]
    )

    if output_path is None and task_id:
        safe_id = task_id.replace("/", "_").replace("\\", "_")
        output_path = Path(".sdd/specs") / f"{safe_id}-{clean_role}.md"
    elif output_path is None:
        output_path = Path(".sdd/specs") / f"{clean_role}.md"

    target_path = project_path(project_dir, output_path)
    atomic_write_text(target_path, "\n".join(lines))
    return target_path
