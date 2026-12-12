"""Requirements traceability matrix builder (Spec -> Tasks -> Code -> Tests -> Reports)."""

from __future__ import annotations

import json
import re
import subprocess
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from factory.cli.linters import ParsedSpec, parse_spec_file
from factory.cli.models import ValidationError, utc_now_iso
from factory.cli.state import atomic_write_json, load_state, project_path, state_file_path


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


@dataclass
class _Case:
    file: str
    name: str  # Fully qualified name as rendered by the corresponding JUnit reporter.
    title: str  # Only the test's own title supplies requirement and criterion IDs.
    status: str
    source: str
    project: str = ""


def _test_file(name: str, project_dir: Path) -> str:
    """Vitest JSON uses absolute paths, JUnit uses project-relative paths."""
    name = name.replace("\\", "/").removeprefix("./")
    if name.startswith("/") or re.match(r"^[A-Za-z]:/", name):
        # The report may have been produced on another checkout or OS.
        name = name.rsplit(f"/{project_dir.name}/", 1)[-1]
    return name


def _junit_cases(root: ET.Element, source: str, project_dir: Path) -> Iterator[_Case]:
    for suite in root.iter():
        if suite.tag == "testcase" and suite is root:
            cases = [root]
        elif suite.tag in {"testsuite", "testsuites"}:
            cases = suite.findall("testcase")
        else:
            continue
        for tc in cases:
            name = tc.get("name", "")
            # Playwright stores the project name in hostname. Vitest stores the host.
            host = suite.get("hostname", "")
            if host:
                name = name.removeprefix(f"[{host}] ")
            file = tc.get("classname") or tc.get("file") or suite.get("name", "")
            if tc.find("failure") is not None or tc.find("error") is not None:
                status = "failed"
            elif tc.find("skipped") is not None:
                status = "skipped"
            else:
                status = "passed"
            # Vitest and Playwright flatten describe blocks into the testcase name.
            # Do not mistake a numeric comparison like "size > 500" for a suite.
            title = re.split(r" › | > (?!\d)|::", name)[-1]
            yield _Case(_test_file(file, project_dir), name, title, status, source, host)


def _vitest_cases(payload: dict, source: str, project_dir: Path) -> Iterator[_Case]:
    for suite in payload["testResults"]:
        if not isinstance(suite, dict):
            continue
        file = _test_file(suite.get("name") or "", project_dir)
        for assertion in suite.get("assertionResults") or []:
            if not isinstance(assertion, dict):
                continue
            ancestors = assertion.get("ancestorTitles") or []
            title = assertion.get("title") or ""
            if not title:
                full = assertion.get("fullName") or ""
                title = full.removeprefix(" ".join(ancestors)).strip().split(" > ")[-1]
            name = " > ".join([*ancestors, title])
            raw = str(assertion.get("status", "")).lower()
            status = "failed" if raw in {"failed", "timedout", "interrupted"} else (
                "passed" if raw == "passed" else "skipped"
            )
            yield _Case(file, name, title, status, source)


def _playwright_cases(
    suites: list, source: str, project_dir: Path, parents: tuple[str, ...] = ()
) -> Iterator[_Case]:
    for suite in suites:
        if not isinstance(suite, dict):
            continue
        # The outer suite is the filename; JUnit only prints nested describe titles.
        path = (*parents, suite.get("title") or "")
        yield from _playwright_cases(suite.get("suites") or [], source, project_dir, path)
        for spec in suite.get("specs") or []:
            if not isinstance(spec, dict):
                continue
            title = spec.get("title") or ""
            name = " › ".join([*path[1:], title])
            file = _test_file(spec.get("file") or suite.get("file") or path[0], project_dir)
            for test in spec.get("tests") or []:
                if not isinstance(test, dict):
                    continue
                attempts = [r.get("status") for r in test.get("results") or [] if isinstance(r, dict)]
                # A retry is one test. Flaky or unexpected outcomes are not clean passes.
                if test.get("status") in {"unexpected", "flaky"} or any(
                    s in {"failed", "timedOut", "interrupted"} for s in attempts
                ):
                    status = "failed"
                elif attempts and attempts[-1] == "passed" and test.get("status") != "skipped":
                    status = "passed"
                else:
                    status = "skipped"
                yield _Case(file, name, title, status, source, test.get("projectName") or "")


def _normalize_case_name(name: str) -> str:
    """Collapse Vitest ` > ` and Playwright ` › ` separators for cross-format identity."""
    return name.replace(" › ", " > ")


def _case_identity_keys(case: _Case) -> list[tuple[str, str, str]]:
    """Identity keys: classname/file + name, then file + leaf title (any project / none)."""
    normalized = _normalize_case_name(case.name)
    keys = [
        (case.file, normalized, case.project),
        (case.file, normalized, ""),
        (case.file, case.title, case.project),
        (case.file, case.title, ""),
    ]
    seen: set[tuple[str, str, str]] = set()
    ordered: list[tuple[str, str, str]] = []
    for key in keys:
        if key not in seen:
            seen.add(key)
            ordered.append(key)
    return ordered


def _merge_exports(native: list[_Case], junit: list[_Case]) -> Iterator[_Case]:
    """Pair native and XML exports one-to-one, preserving parametrizations and projects."""
    pending: dict[tuple[str, str, str], deque[_Case]] = defaultdict(deque)
    owned: dict[int, list[tuple[str, str, str]]] = {}
    for case in native:
        keys = _case_identity_keys(case)
        owned[id(case)] = keys
        for key in keys:
            pending[key].append(case)
    severity = {"passed": 0, "skipped": 1, "failed": 2}
    for case in junit:
        other: _Case | None = None
        for key in _case_identity_keys(case):
            matches = pending.get(key)
            if matches:
                other = matches.popleft()
                break
        if other is None:
            yield case
            continue
        # Drop this native case from every alias queue so it cannot rematch.
        for alias in owned.get(id(other), ()):
            queue = pending.get(alias)
            if not queue:
                continue
            pending[alias] = deque(c for c in queue if c is not other)
        if severity[case.status] > severity[other.status]:
            other.status, other.source = case.status, case.source
    yield from native


def _parse_test_reports(
    project_dir: Path,
    num_to_req: dict[str, str],
    ac_to_req: dict[str, str],
) -> tuple[bool, dict[str, list[dict[str, str]]], dict[str, list[dict[str, str]]]]:
    """Parse Vitest/Playwright JSON and JUnit XML from both report directories."""
    req_cases: dict[str, list[dict[str, str]]] = {}
    ac_cases: dict[str, list[dict[str, str]]] = {}
    has_reports = False
    native: list[_Case] = []
    junit: list[_Case] = []
    seen_files: set[Path] = set()
    for rdir in (project_dir / "reports", project_dir / ".sdd" / "reports"):
        for path in sorted(rdir.rglob("*")):
            if not path.is_file() or path.name == "traceability.json":
                continue
            resolved = path.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            try:
                if path.suffix.lower() == ".xml":
                    root = ET.parse(path).getroot()
                    if root.tag in {"testsuite", "testsuites", "testcase"}:
                        has_reports = True
                        junit.extend(_junit_cases(root, path.name, project_dir))
                elif path.suffix.lower() == ".json":
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    if not isinstance(payload, dict):
                        continue
                    if isinstance(payload.get("testResults"), list):
                        has_reports = True
                        native.extend(_vitest_cases(payload, path.name, project_dir))
                    elif isinstance(payload.get("suites"), list):
                        has_reports = True
                        native.extend(_playwright_cases(payload["suites"], path.name, project_dir))
            except (json.JSONDecodeError, ET.ParseError, OSError, UnicodeError):
                continue

    for case in _merge_exports(native, junit):
        reqs, acs = _extract_mentions(case.title, num_to_req, ac_to_req)
        record = {"name": case.name, "status": case.status, "source": case.source}
        for req_id in reqs:
            req_cases.setdefault(req_id, []).append(record)
        for ac_id in acs:
            ac_cases.setdefault(ac_id, []).append(record)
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
        out_path = project_path(project_dir, ".sdd/reports/traceability.json")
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
