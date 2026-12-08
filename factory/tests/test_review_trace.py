"""Regression tests for scoped test evidence and multiple reporter formats."""

import json
from pathlib import Path

import pytest

from factory.cli.traceability import build_traceability, strict_trace_failures


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / ".sdd").mkdir()
    (tmp_path / "reports").mkdir()
    (tmp_path / ".sdd" / "01-spec.md").write_text(
        """## 3. Functional Requirements
### REQ-001 Select location [MUST]
- AC-001.1 Given a location When selected Then persist it
### REQ-009 Authenticate [MUST]
- AC-009.1 Given no cookie When requested Then return HTTP 401
""",
        encoding="utf-8",
    )
    return tmp_path


def _trace(project: Path) -> dict:
    return build_traceability(project, strict=True, write_output=False)


def _vitest(file: str, *titles: str) -> dict:
    return {
        "name": file,
        "assertionResults": [
            {
                "ancestorTitles": ["REQ-001 / REQ-009"],
                "title": title,
                "fullName": f"REQ-001 / REQ-009 {title}",
                "status": "passed",
            }
            for title in titles
        ],
    }


def test_REQ_009_AC_009_1_no_suite_class_or_unknown_criterion_credit(project: Path) -> None:
    reports = project / "reports"
    (reports / "vitest.json").write_text(
        json.dumps({"testResults": [_vitest("a.ts", "AC-009.1 rejects", "no tags")]}),
        encoding="utf-8",
    )
    (reports / "junit.xml").write_text(
        """<testsuite name="REQ-001">
          <testcase classname="REQ-001" name="REQ-001 / REQ-009 &gt; AC-009.1 validates"/>
          <testcase classname="REQ-001" name="REQ-001 › no tags"/>
          <testcase classname="REQ-001" name="test_AC_001_99_typo"/>
        </testsuite>""",
        encoding="utf-8",
    )
    matrix = _trace(project)
    assert matrix["acs"]["AC-009.1"]["tests_passed"] == 2
    assert matrix["requirements"][0]["test_cases"] == []
    assert len(strict_trace_failures(matrix)) == 1
    assert "REQ-001" in strict_trace_failures(matrix)[0]


def test_REQ_009_dual_format_dedupe_ignores_suite_req(project: Path) -> None:
    """Same logical test in Vitest JSON + JUnit XML counts once; suite REQ-001 is ignored."""
    reports = project / "reports"
    title = "REQ-009 AC-009.1 rejects unauthorized"
    (reports / "vitest.json").write_text(
        json.dumps(
            {
                "testResults": [
                    {
                        "name": str(project / "auth.test.ts").replace("\\", "/"),
                        "assertionResults": [
                            {
                                "ancestorTitles": ["REQ-001 suite"],
                                "title": title,
                                "fullName": f"REQ-001 suite {title}",
                                "status": "passed",
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    # Playwright-style › separator must still pair with Vitest's " > " name.
    (reports / "junit.xml").write_text(
        f"""<testsuite name="auth">
          <testcase classname="auth.test.ts" name="REQ-001 suite › {title}"/>
        </testsuite>""",
        encoding="utf-8",
    )
    matrix = _trace(project)
    by_id = {r["id"]: r for r in matrix["requirements"]}
    assert by_id["REQ-001"]["status"] == "missing"
    assert by_id["REQ-001"]["tests_passed"] == 0
    assert (by_id["REQ-009"]["status"], by_id["REQ-009"]["tests_passed"]) == ("passed", 1)
    assert matrix["acs"]["AC-009.1"]["tests_passed"] == 1
    assert len(strict_trace_failures(matrix)) == 1
    assert "REQ-001" in strict_trace_failures(matrix)[0]


def test_REQ_001_AC_001_1_pair_exports_by_file_and_occurrence(project: Path) -> None:
    reports = project / "reports"
    title = "AC-001.1 size > 500"
    native = [_vitest(str(project / "a.ts"), title, title), _vitest("b.ts", title)]
    (reports / "vitest.json").write_text(json.dumps({"testResults": native}), encoding="utf-8")
    (reports / "junit.xml").write_text(
        """<testsuite hostname="buildmachine">
           <testcase classname="a.ts" name="REQ-001 / REQ-009 &gt; AC-001.1 size &gt; 500"/>
           <testcase classname="a.ts" name="REQ-001 / REQ-009 &gt; AC-001.1 size &gt; 500">
             <failure/>
           </testcase>
           <testcase classname="c.ts" name="REQ-001 / REQ-009 &gt; AC-001.1 size &gt; 500"/>
        </testsuite>""",
        encoding="utf-8",
    )
    matrix = _trace(project)
    req = matrix["requirements"][0]
    assert (req["tests_passed"], req["tests_failed"], req["status"]) == (3, 1, "failed")
    assert matrix["acs"]["AC-001.1"]["tests_failed"] == 1
    assert matrix["requirements"][1]["status"] == "missing"


def test_REQ_001_AC_001_1_playwright_projects_and_nested_suites(project: Path) -> None:
    reports = project / "reports"
    spec = {
        "title": "AC-001.1 selects",
        "file": "pick.spec.ts",
        "tests": [
            {"projectName": "chrome", "status": "expected", "results": [{"status": "passed"}]},
            {"projectName": "firefox", "status": "expected", "results": [{"status": "passed"}]},
        ],
    }
    suites = [{"title": "pick.spec.ts", "suites": [{"title": "REQ-009", "specs": [spec]}]}]
    (reports / "pw.json").write_text(json.dumps({"suites": suites}), encoding="utf-8")
    (reports / "pw.xml").write_text(
        """<testsuites><testsuite hostname="chrome">
        <testcase classname="pick.spec.ts" name="[chrome] REQ-009 › AC-001.1 selects"/>
        </testsuite></testsuites>""",
        encoding="utf-8",
    )
    matrix = _trace(project)
    assert matrix["acs"]["AC-001.1"]["tests_passed"] == 2
    assert matrix["requirements"][1]["status"] == "missing"


@pytest.mark.parametrize(
    ("outcome", "attempts", "expected"),
    [
        ("skipped", ["skipped"], "missing"),
        ("expected", [], "missing"),
        ("unexpected", ["passed"], "failed"),
        ("flaky", ["timedOut", "passed"], "failed"),
        ("unexpected", ["interrupted"], "failed"),
        ("expected", ["failed"], "failed"),
    ],
)
def test_REQ_009_AC_009_1_playwright_no_false_pass(
    project: Path, outcome: str, attempts: list[str], expected: str
) -> None:
    test = {"status": outcome, "results": [{"status": s} for s in attempts]}
    suites = [{"specs": [{"title": "AC-009.1", "tests": [test]}]}]
    (project / "reports" / "pw.json").write_text(json.dumps({"suites": suites}), encoding="utf-8")
    matrix = _trace(project)
    assert matrix["acs"]["AC-009.1"]["status"] == expected
    assert matrix["summary"]["must_reqs_passed"] == 0
