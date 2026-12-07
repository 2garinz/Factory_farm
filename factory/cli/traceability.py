"""Requirements traceability matrix builder (Spec -> Tasks -> Code -> Tests -> Reports)."""

from __future__ import annotations

import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import yaml

from factory.cli.linters import ParsedSpec, parse_spec_file
from factory.cli.models import ValidationError, utc_now_iso
from factory.cli.state import atomic_write_json, load_state, state_file_path


REQ_MENTION_RE = re.compile(r"(?<![A-Za-z0-9])REQ[-_](\d+)(?![A-Za-z0-9])", re.IGNORECASE)
AC_MENTION_RE = re.compile(
    r"(?<![A-Za-z0-9])AC[-_](\d+)[._](\d+)(?![A-Za-z0-9])", re.IGNORECASE
)

SCANNABLE_EXTENSIONS: frozenset[str] = frozenset(
    {".ts", ".tsx", ".js", ".jsx", ".py", ".md", ".sql", ".html"}
)


def _is_test_filename(path: Path) -> bool:
    name = path.name.lower()
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or ".test." in name
        or ".spec." in name
    )


def _extract_mentions(
    text: str,
    num_to_req: dict[str, str],
    ac_to_req: dict[str, str],
) -> tuple[set[str], set[str]]:
    """Extract canonical REQ and AC IDs mentioned in text, inferring parent REQs from ACs."""
    found_reqs: set[str] = set()
    found_acs: set[str] = set()

    for match in REQ_MENTION_RE.finditer(text):
        num = str(int(match.group(1)))
        canonical = num_to_req.get(num, f"REQ-{match.group(1)}")
        found_reqs.add(canonical)

    for match in AC_MENTION_RE.finditer(text):
        ac_num_raw = match.group(1)
        ac_sub_raw = match.group(2)
        ac_suffix = f"{ac_num_raw}.{ac_sub_raw}"
        ac_num_prefix = str(int(ac_num_raw))
        candidate = f"AC-{ac_suffix}"
        if candidate in ac_to_req:
            found_acs.add(candidate)
            found_reqs.add(ac_to_req[candidate])
        else:
            # Normalize leading zeros if spec defines e.g. AC-001.1 while text uses AC-1.1.
            matched_ac = next(
                (
                    k
                    for k in ac_to_req
                    if str(int(k.split("-")[1].split(".")[0])) == ac_num_prefix
                    and k.split(".")[1] == ac_sub_raw
                ),
                candidate,
            )
            found_acs.add(matched_ac)
            if matched_ac in ac_to_req:
                found_reqs.add(ac_to_req[matched_ac])
            elif ac_num_prefix in num_to_req:
                found_reqs.add(num_to_req[ac_num_prefix])

    return found_reqs, found_acs


def _scan_project_files(
    project_dir: Path,
    num_to_req: dict[str, str],
    ac_to_req: dict[str, str],
) -> tuple[dict[str, set[str]], dict[str, set[str]], dict[str, set[str]]]:
    """Scan src/ and tests/ for REQ and AC mentions."""
    code_by_req: dict[str, set[str]] = {}
    tests_by_req: dict[str, set[str]] = {}
    tests_by_ac: dict[str, set[str]] = {}

    for root_name in ("src", "tests"):
        root_dir = project_dir / root_name
        if not root_dir.is_dir():
            continue
        for file_path in sorted(root_dir.rglob("*")):
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() not in SCANNABLE_EXTENSIONS:
                continue
            rel = file_path.relative_to(project_dir).as_posix()
            content = file_path.read_text(encoding="utf-8", errors="replace")
            reqs_found, acs_found = _extract_mentions(content, num_to_req, ac_to_req)
            if not reqs_found and not acs_found:
                continue
            is_test = root_name == "tests" or _is_test_filename(file_path)
            target_map = tests_by_req if is_test else code_by_req
            for req_id in reqs_found:
                target_map.setdefault(req_id, set()).add(rel)
            if is_test:
                for ac_id in acs_found:
                    tests_by_ac.setdefault(ac_id, set()).add(rel)

    return code_by_req, tests_by_req, tests_by_ac


def _scan_git_commits(
    project_dir: Path,
    num_to_req: dict[str, str],
    ac_to_req: dict[str, str],
) -> dict[str, list[str]]:
    """Safely inspect git commit messages touching project_dir for REQ mentions."""
    commits_by_req: dict[str, list[str]] = {}
    try:
        top_proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return commits_by_req

    if top_proc.returncode != 0 or not top_proc.stdout.strip():
        return commits_by_req

    git_root = Path(top_proc.stdout.strip()).resolve()
    proj_resolved = project_dir.resolve()
    if not proj_resolved.is_relative_to(git_root):
        return commits_by_req

    rel_proj = proj_resolved.relative_to(git_root).as_posix()
    pathspec = rel_proj if rel_proj != "." else "."
    try:
        log_proc = subprocess.run(
            ["git", "log", "-n", "200", "--format=%H%x1f%s%x1f%b%x1e", "--", pathspec],
            cwd=str(git_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return commits_by_req

    if log_proc.returncode != 0 or not log_proc.stdout:
        return commits_by_req

    for entry in log_proc.stdout.split("\x1e"):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split("\x1f", 2)
        sha = parts[0][:7]
        subject = parts[1].strip() if len(parts) > 1 else ""
        body = parts[2].strip() if len(parts) > 2 else ""
        reqs_found, _ = _extract_mentions(f"{subject}\n{body}", num_to_req, ac_to_req)
        label = f"{sha} {subject}".strip()
        for req_id in reqs_found:
            commits_by_req.setdefault(req_id, []).append(label)

    return commits_by_req


def _parse_test_reports(
    project_dir: Path,
    num_to_req: dict[str, str],
    ac_to_req: dict[str, str],
) -> tuple[bool, dict[str, list[dict[str, str]]], dict[str, list[dict[str, str]]]]:
    """Parse Vitest JSON and JUnit XML reports under <project>/reports/ (and .sdd/reports/)."""
    req_cases: dict[str, list[dict[str, str]]] = {}
    ac_cases: dict[str, list[dict[str, str]]] = {}
    has_reports = False

    candidate_dirs = [project_dir / "reports", project_dir / ".sdd" / "reports"]
    seen_files: set[Path] = set()

    for rdir in candidate_dirs:
        if not rdir.is_dir():
            continue
        for file_path in sorted(rdir.rglob("*")):
            if not file_path.is_file():
                continue
            resolved = file_path.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            suffix = file_path.suffix.lower()

            if suffix == ".json" and file_path.name != "traceability.json":
                try:
                    payload = json.loads(file_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                if isinstance(payload, dict) and isinstance(payload.get("testResults"), list):
                    has_reports = True
                    for suite in payload["testResults"]:
                        if not isinstance(suite, dict):
                            continue
                        for assertion in suite.get("assertionResults") or []:
                            if not isinstance(assertion, dict):
                                continue
                            ancestors = " ".join(assertion.get("ancestorTitles") or [])
                            full_name = assertion.get("fullName") or ""
                            title = assertion.get("title") or ""
                            text = f"{ancestors} {full_name} {title}".strip()
                            raw_status = str(assertion.get("status", "")).lower()
                            if raw_status == "passed":
                                status = "passed"
                            elif raw_status in {"failed", "timedout"}:
                                status = "failed"
                            else:
                                status = "skipped"
                            reqs_found, acs_found = _extract_mentions(text, num_to_req, ac_to_req)
                            case_rec = {
                                "name": full_name or title or "unnamed",
                                "status": status,
                                "source": file_path.name,
                            }
                            for r in reqs_found:
                                req_cases.setdefault(r, []).append(case_rec)
                            for a in acs_found:
                                ac_cases.setdefault(a, []).append(case_rec)

            elif suffix == ".xml":
                try:
                    tree = ET.parse(str(file_path))
                except (ET.ParseError, OSError):
                    continue
                root = tree.getroot()
                if root.tag not in {"testsuite", "testsuites", "testcase"}:
                    continue
                testcases = [root] if root.tag == "testcase" else root.findall(".//testcase")
                has_reports = True
                for tc in testcases:
                    name = tc.attrib.get("name", "")
                    classname = tc.attrib.get("classname", "")
                    text = f"{classname} {name}".strip()
                    if tc.find("failure") is not None or tc.find("error") is not None:
                        status = "failed"
                    elif tc.find("skipped") is not None:
                        status = "skipped"
                    else:
                        status = "passed"
                    reqs_found, acs_found = _extract_mentions(text, num_to_req, ac_to_req)
                    case_rec = {
                        "name": name or classname or "unnamed",
                        "status": status,
                        "source": file_path.name,
                    }
                    for r in reqs_found:
                        req_cases.setdefault(r, []).append(case_rec)
                    for a in acs_found:
                        ac_cases.setdefault(a, []).append(case_rec)

    return has_reports, req_cases, ac_cases


def _collect_task_links(project_dir: Path) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Collect REQ -> tasks and AC -> tasks from 04-tasks.yaml and state.json cards."""
    tasks_by_req: dict[str, list[str]] = {}
    tasks_by_ac: dict[str, list[str]] = {}

    tasks_path = project_dir / ".sdd" / "04-tasks.yaml"
    if tasks_path.is_file():
        plan = yaml.safe_load(tasks_path.read_text(encoding="utf-8"))
        if isinstance(plan, dict):
            for epic in plan.get("epics") or []:
                if not isinstance(epic, dict):
                    continue
                for task in epic.get("tasks") or []:
                    if not isinstance(task, dict) or not task.get("id"):
                        continue
                    tid = task["id"]
                    for req_id in task.get("reqs") or []:
                        tasks_by_req.setdefault(req_id, [])
                        if tid not in tasks_by_req[req_id]:
                            tasks_by_req[req_id].append(tid)
                    for ac_id in task.get("acs") or []:
                        tasks_by_ac.setdefault(ac_id, [])
                        if tid not in tasks_by_ac[ac_id]:
                            tasks_by_ac[ac_id].append(tid)

    if state_file_path(project_dir).is_file():
        state = load_state(project_dir)
        for cid, card in (state.get("cards") or {}).items():
            if not isinstance(card, dict):
                continue
            if card.get("type") == "epic":
                continue
            for req_id in card.get("reqs") or []:
                tasks_by_req.setdefault(req_id, [])
                if cid not in tasks_by_req[req_id]:
                    tasks_by_req[req_id].append(cid)
            for ac_id in card.get("acs") or []:
                tasks_by_ac.setdefault(ac_id, [])
                if cid not in tasks_by_ac[ac_id]:
                    tasks_by_ac[ac_id].append(cid)

    return tasks_by_req, tasks_by_ac


def _compute_status(
    *,
    tests_passed: int,
    tests_failed: int,
    has_test_files: bool,
    has_reports: bool,
    strict: bool,
) -> str:
    """Compute traceability status for a requirement or AC."""
    if tests_failed > 0:
        return "failed"
    if tests_passed >= 1:
        return "passed"
    if not has_reports and has_test_files:
        return "missing" if strict else "linked"
    return "missing"


def build_traceability(
    project_dir: Path,
    *,
    strict: bool = False,
    write_output: bool = True,
) -> dict[str, Any]:
    """Build full traceability matrix and optionally write .sdd/reports/traceability.json."""
    spec_path = project_dir / ".sdd" / "01-spec.md"
    if not spec_path.is_file():
        raise ValidationError(f"Missing specification file for traceability: {spec_path}")

    parsed: ParsedSpec = parse_spec_file(spec_path)
    num_to_req = {rec["num"]: req_id for req_id, rec in parsed.reqs.items()}
    ac_to_req: dict[str, str] = {}
    for req_id, req_rec in parsed.reqs.items():
        for ac_id in req_rec["acs"]:
            ac_to_req[ac_id] = req_id

    tasks_by_req, tasks_by_ac = _collect_task_links(project_dir)
    code_by_req, tests_by_req, tests_by_ac = _scan_project_files(
        project_dir, num_to_req, ac_to_req
    )
    commits_by_req = _scan_git_commits(project_dir, num_to_req, ac_to_req)
    has_reports, req_cases, ac_cases = _parse_test_reports(
        project_dir, num_to_req, ac_to_req
    )

    requirements_list: list[dict[str, Any]] = []
    acs_map: dict[str, dict[str, Any]] = {}

    passed_count = 0
    failed_count = 0
    linked_count = 0
    missing_count = 0
    must_total = 0
    must_passed = 0

    for req_id, req_rec in parsed.reqs.items():
        cases = req_cases.get(req_id, [])
        t_passed = sum(1 for c in cases if c["status"] == "passed")
        t_failed = sum(1 for c in cases if c["status"] == "failed")
        t_files = sorted(tests_by_req.get(req_id, set()))
        c_files = sorted(code_by_req.get(req_id, set()))
        commits = commits_by_req.get(req_id, [])
        status = _compute_status(
            tests_passed=t_passed,
            tests_failed=t_failed,
            has_test_files=len(t_files) > 0,
            has_reports=has_reports,
            strict=strict,
        )

        if status == "passed":
            passed_count += 1
        elif status == "failed":
            failed_count += 1
        elif status == "linked":
            linked_count += 1
        else:
            missing_count += 1

        if req_rec["priority"] == "MUST":
            must_total += 1
            if status == "passed":
                must_passed += 1

        requirements_list.append(
            {
                "id": req_id,
                "title": req_rec["title"],
                "priority": req_rec["priority"],
                "description": req_rec.get("description", ""),
                "acs": list(req_rec["acs"]),
                "ac_details": [
                    {"id": ac_id, "text": parsed.acs[ac_id]["text"]}
                    for ac_id in req_rec["acs"]
                    if ac_id in parsed.acs
                ],
                "tasks": tasks_by_req.get(req_id, []),
                "code_files": c_files,
                "test_files": t_files,
                "commits": commits,
                "tests_passed": t_passed,
                "tests_failed": t_failed,
                "test_cases": cases,
                "status": status,
            }
        )

        for ac_id in req_rec["acs"]:
            a_cases = ac_cases.get(ac_id, [])
            a_passed = sum(1 for c in a_cases if c["status"] == "passed")
            a_failed = sum(1 for c in a_cases if c["status"] == "failed")
            a_files = sorted(tests_by_ac.get(ac_id, set()))
            a_status = _compute_status(
                tests_passed=a_passed,
                tests_failed=a_failed,
                has_test_files=len(a_files) > 0,
                has_reports=has_reports,
                strict=strict,
            )
            acs_map[ac_id] = {
                "req_id": req_id,
                "tasks": tasks_by_ac.get(ac_id, []),
                "test_files": a_files,
                "tests_passed": a_passed,
                "tests_failed": a_failed,
                "status": a_status,
            }

    project_slug = project_dir.name
    if state_file_path(project_dir).is_file():
        project_slug = load_state(project_dir).get("project") or project_slug

    matrix: dict[str, Any] = {
        "project": project_slug,
        "generated_at": utc_now_iso(),
        "has_test_reports": has_reports,
        "strict": strict,
        "summary": {
            "total_reqs": len(requirements_list),
            "must_reqs_total": must_total,
            "must_reqs_passed": must_passed,
            "all_reqs_passed": passed_count,
            "passed": passed_count,
            "failed": failed_count,
            "linked": linked_count,
            "missing": missing_count,
        },
        "requirements": requirements_list,
        "acs": acs_map,
    }

    if write_output:
        out_path = project_dir / ".sdd" / "reports" / "traceability.json"
        atomic_write_json(out_path, matrix)

    return matrix


def strict_trace_failures(matrix: dict[str, Any]) -> list[str]:
    """Return error messages for any [MUST] requirements that are not 'passed'."""
    failures: list[str] = []
    for req in matrix.get("requirements") or []:
        if req.get("priority") == "MUST" and req.get("status") != "passed":
            failures.append(
                f"[MUST] {req['id']} status is '{req.get('status')}' "
                f"(passed={req.get('tests_passed', 0)}, failed={req.get('tests_failed', 0)})"
            )
    return failures
