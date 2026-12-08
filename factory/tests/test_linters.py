"""Tests for deterministic spec and task-plan linters."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from factory.cli.linters import globs_overlap, lint_spec, lint_tasks, matches_glob
from factory.cli.main import app
from factory.cli.state import init_project


runner = CliRunner()

VALID_SPEC_RU = """# Spec: Smart Notes v1

## 1. Контекст и цели
Быстрая система для заметок команды.

## 2. Персоны
- Пользователь

## 3. Функциональные требования
### REQ-001 Создание заметки  [MUST]
Пользователь может создать заметку с заголовком и текстом.
- AC-001.1 Дано пользователь авторизован Когда он отправляет форму создания Тогда заметка сохраняется в БД
- AC-001.2 Given empty title When submitting Then validation error is returned

### REQ-002 Тегирование заметок  [should]
Пользователь может добавить теги.
- AC-002.1 Given an existing note
  When user adds tag "work"
  Then tag "work" appears on the note

## 4. Нефункциональные требования
### NFR-001 Скорость отклика — API работает быстро, p95 < 150 ms
Ответ сервера не превышает 150 ms на 100 RPS.

### NFR-002 Безопасность — система работает безопасно, 0 critical OWASP findings
Все токены шифруются.

## 5. Вне рамок
Мобильное приложение.

## 6. Допущения
Используется SQLite.

## 7. Глоссарий
Заметка — текстовая запись.
"""


def _write_spec(proj_dir: Path, content: str) -> None:
    (proj_dir / ".sdd" / "01-spec.md").write_text(content, encoding="utf-8")


def _write_tasks(proj_dir: Path, content: str) -> None:
    (proj_dir / ".sdd" / "04-tasks.yaml").write_text(content, encoding="utf-8")


def test_lint_spec_valid_bilingual(tmp_path: Path) -> None:
    proj_dir = init_project("spec-ok", projects_dir=tmp_path)
    _write_spec(proj_dir, VALID_SPEC_RU)

    res = lint_spec(proj_dir)
    assert res.ok is True
    assert res.errors == []
    assert res.stats["reqs_count"] == 2
    assert res.stats["must_count"] == 1
    assert res.stats["should_count"] == 1
    assert res.stats["acs_count"] == 3
    assert res.stats["nfrs_count"] == 2

    cli_res = runner.invoke(app, ["lint", "spec", "spec-ok", "--projects-dir", str(tmp_path)])
    assert cli_res.exit_code == 0


def test_lint_spec_missing_file_and_empty_sections(tmp_path: Path) -> None:
    proj_dir = init_project("spec-missing", projects_dir=tmp_path)
    res_missing = lint_spec(proj_dir)
    assert res_missing.ok is False
    assert any("Missing specification file" in e for e in res_missing.errors)

    _write_spec(
        proj_dir,
        "# Spec: Empty\n\n## 1. Context & Goals\n\n## 3. Functional Requirements\n"
        "### REQ-001 Only one [MUST]\n- AC-001.1 Given x When y Then z\n",
    )
    res_empty = lint_spec(proj_dir)
    assert res_empty.ok is False
    assert any("empty" in e.lower() for e in res_empty.errors)
    assert any("Non-Functional Requirements" in e for e in res_empty.errors)


def test_lint_spec_duplicate_ids_and_missing_priority(tmp_path: Path) -> None:
    proj_dir = init_project("spec-dups", projects_dir=tmp_path)
    _write_spec(
        proj_dir,
        """# Spec: Dups
## 1. Context & Goals
Goal text.
## 3. Functional Requirements
### REQ-001 First [MUST]
- AC-001.1 Given a When b Then c
### REQ-001 Duplicate [MUST]
- AC-001.1 Given d When e Then f
### REQ-002 Missing Tag
- AC-002.1 Given g When h Then i
## 4. Non-Functional Requirements
### NFR-001 Latency — p95 < 100 ms
""",
    )
    res = lint_spec(proj_dir)
    assert res.ok is False
    assert any("Duplicate requirement ID: REQ-001" in e for e in res.errors)
    assert any("Duplicate acceptance criterion ID: AC-001.1" in e for e in res.errors)
    assert any("REQ-002" in e and "priority" in e.lower() for e in res.errors)


def test_lint_spec_missing_ac_and_bad_gwt(tmp_path: Path) -> None:
    proj_dir = init_project("spec-ac", projects_dir=tmp_path)
    _write_spec(
        proj_dir,
        """# Spec: AC checks
## 1. Context & Goals
Goal text.
## 3. Functional Requirements
### REQ-001 No AC [MUST]
Just prose without acceptance criteria.
### REQ-002 Incomplete GWT [MUST]
- AC-002.1 Given user clicks button it works
## 4. Non-Functional Requirements
### NFR-001 Throughput — 200 RPS
""",
    )
    res = lint_spec(proj_dir)
    assert res.ok is False
    assert any("REQ-001 has no acceptance criteria" in e for e in res.errors)
    assert any("AC-002.1" in e and "Given/When/Then" in e for e in res.errors)

    cli_res = runner.invoke(app, ["lint", "spec", "spec-ac", "--projects-dir", str(tmp_path)])
    assert cli_res.exit_code == 1


@pytest.mark.parametrize(
    ("nfr_line", "should_pass"),
    [
        ("### NFR-001 Производительность — система работает быстро и удобно", False),
        ("### NFR-002 Reliability — service must be reliable and scalable", False),
        ("### NFR-003 Security — data is safe, система работает безопасно", False),
        ("### NFR-004 Latency — fast UI response under 200 ms", True),
        ("### NFR-005 Uptime — reliable 99.9% SLA across 3 regions", True),
        ("### NFR-006 Throughput — scalable to 500 RPS", True),
    ],
)
def test_lint_spec_vague_nfr_detection(
    tmp_path: Path, nfr_line: str, should_pass: bool
) -> None:
    proj_dir = init_project("nfr-check", projects_dir=tmp_path)
    _write_spec(
        proj_dir,
        f"""# Spec: NFR
## 1. Context & Goals
Goal text.
## 3. Functional Requirements
### REQ-001 Core [MUST]
- AC-001.1 Given a When b Then c
## 4. Non-Functional Requirements
{nfr_line}
""",
    )
    res = lint_spec(proj_dir)
    assert res.ok is should_pass, f"errors={res.errors}"


def test_lint_tasks_valid_dag_and_subtasks(tmp_path: Path) -> None:
    proj_dir = init_project("tasks-ok", projects_dir=tmp_path)
    _write_spec(proj_dir, VALID_SPEC_RU)
    _write_tasks(
        proj_dir,
        """epics:
  - id: E-01
    title: Notes Core
    reqs: [REQ-001, REQ-002]
    tasks:
      - id: T-001
        title: Create note backend
        reqs: [REQ-001]
        acs: [AC-001.1, AC-001.2]
        size: L
        deps: []
        owns: ["src/notes/**", "tests/notes/**"]
        dod: ["AC tests green", "lint ok"]
        subtasks:
          - { id: T-001.1, title: "DB schema" }
          - { id: T-001.2, title: "POST /notes API" }
      - id: T-002
        title: Note tagging UI
        reqs: [REQ-002]
        acs: [AC-002.1]
        size: S
        deps: [T-001]
        owns: ["src/notes/tags.ts", "tests/tags/**"]
        dod: ["AC tests green"]
        subtasks: []
""",
    )
    res = lint_tasks(proj_dir)
    assert res.ok is True, res.errors
    assert res.stats["tasks_count"] == 2
    assert res.stats["subtasks_count"] == 2

    cli_res = runner.invoke(app, ["lint", "tasks", "tasks-ok", "--projects-dir", str(tmp_path)])
    assert cli_res.exit_code == 0


@pytest.mark.parametrize(
    ("acs", "expected_error"),
    [
        ("[]", "Task T-001 must reference at least one acceptance criterion"),
        ("[AC-002.1]", "Task T-001 acceptance criterion 'AC-002.1' belongs to REQ-002"),
        ("[[AC-001.1]]", "Task T-001 acceptance criterion IDs must be non-empty strings"),
    ],
)
def test_lint_tasks_requires_criteria_for_declared_reqs(
    tmp_path: Path, acs: str, expected_error: str
) -> None:
    proj_dir = init_project("tasks-acs", projects_dir=tmp_path)
    _write_spec(proj_dir, VALID_SPEC_RU)
    _write_tasks(
        proj_dir,
        f"""epics:
  - id: E-01
    title: Notes
    reqs: [REQ-001, REQ-002]
    tasks:
      - id: T-001
        title: Create a note
        reqs: [REQ-001]
        acs: {acs}
        size: S
        deps: []
        owns: ["src/notes/**"]
        dod: ["AC tests green"]
""",
    )
    result = lint_tasks(proj_dir)
    assert not result.ok
    assert any(expected_error in error for error in result.errors)


def test_lint_tasks_uncovered_must_and_bad_l_size(tmp_path: Path) -> None:
    proj_dir = init_project("tasks-cov", projects_dir=tmp_path)
    _write_spec(proj_dir, VALID_SPEC_RU)
    _write_tasks(
        proj_dir,
        """epics:
  - id: E-01
    title: Incomplete
    reqs: [REQ-002]
    tasks:
      - id: T-001
        title: Only SHOULD covered, L without subtasks
        reqs: [REQ-002, REQ-999]
        acs: [AC-002.1, AC-999.1]
        size: L
        deps: []
        owns: ["src/tags/**"]
        dod: ["done"]
        subtasks:
          - { id: T-001.1, title: "Single subtask only" }
""",
    )
    res = lint_tasks(proj_dir)
    assert res.ok is False
    assert any("[MUST] requirement REQ-001 is not covered" in e for e in res.errors)
    assert any("unknown requirement 'REQ-999'" in e for e in res.errors)
    assert any("unknown acceptance criterion 'AC-999.1'" in e for e in res.errors)
    assert any("size 'L'" in e for e in res.errors)


def test_lint_tasks_cycles_and_duplicate_ids(tmp_path: Path) -> None:
    proj_dir = init_project("tasks-cycle", projects_dir=tmp_path)
    _write_spec(proj_dir, VALID_SPEC_RU)
    _write_tasks(
        proj_dir,
        """epics:
  - id: E-01
    title: Cycle Epic
    reqs: [REQ-001]
    tasks:
      - id: T-001
        title: Task A
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: S
        deps: [T-002]
        owns: ["src/a/**"]
        dod: ["ok"]
      - id: T-002
        title: Task B
        reqs: [REQ-001]
        acs: [AC-001.2]
        size: S
        deps: [T-001]
        owns: ["src/b/**"]
        dod: ["ok"]
      - id: T-002
        title: Duplicate ID
        reqs: [REQ-002]
        acs: [AC-002.1]
        size: S
        deps: [T-999]
        owns: ["src/c/**"]
        dod: ["ok"]
""",
    )
    res = lint_tasks(proj_dir)
    assert res.ok is False
    assert any("Dependency cycle detected" in e for e in res.errors)
    assert any("Duplicate ID across plan: T-002" in e for e in res.errors)
    assert any("unknown task 'T-999'" in e for e in res.errors)


@pytest.mark.parametrize(
    ("g1", "g2", "expected"),
    [
        ("src/**", "src/recipes/**", True),
        ("src/recipes/**", "src/recipes/api.ts", True),
        ("src/app.py", "src/app.py", True),
        ("src/recipes", "src/recipes/api.ts", True),
        ("src/recipes/*.ts", "src/recipes/index.ts", True),
        ("src/recipes/*.ts", "src/recipes/*.py", False),
        ("src/recipes/**", "src/auth/**", False),
        ("src/recipe", "src/recipes/api.ts", False),
        ("src/recipes/*", "src/recipes/nested/api.ts", False),
    ],
)
def test_globs_overlap_matrix(g1: str, g2: str, expected: bool) -> None:
    assert globs_overlap(g1, g2) is expected


def test_lint_tasks_parallel_owns_overlap_vs_transitive_deps(tmp_path: Path) -> None:
    proj_dir = init_project("tasks-owns", projects_dir=tmp_path)
    _write_spec(proj_dir, VALID_SPEC_RU)

    # Parallel independent tasks overlapping owns -> ERROR
    _write_tasks(
        proj_dir,
        """epics:
  - id: E-01
    title: Parallel Conflict
    reqs: [REQ-001]
    tasks:
      - id: T-001
        title: Core
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: M
        deps: []
        owns: ["src/**"]
        dod: ["ok"]
      - id: T-002
        title: Recipes
        reqs: [REQ-001]
        acs: [AC-001.2]
        size: M
        deps: []
        owns: ["src/recipes/**"]
        dod: ["ok"]
""",
    )
    res_conflict = lint_tasks(proj_dir)
    assert res_conflict.ok is False
    assert any("Parallel owns overlap" in e and "T-001" in e and "T-002" in e for e in res_conflict.errors)

    # Same owns across a transitive chain T-001 -> T-002 -> T-003 -> OK (not parallel)
    _write_tasks(
        proj_dir,
        """epics:
  - id: E-01
    title: Sequential Chain
    reqs: [REQ-001]
    tasks:
      - id: T-001
        title: Step 1
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: S
        deps: []
        owns: ["src/shared/**"]
        dod: ["ok"]
      - id: T-002
        title: Step 2
        reqs: [REQ-001]
        acs: [AC-001.1]
        size: S
        deps: [T-001]
        owns: ["src/other/**"]
        dod: ["ok"]
      - id: T-003
        title: Step 3
        reqs: [REQ-001]
        acs: [AC-001.2]
        size: S
        deps: [T-002]
        owns: ["src/shared/**"]
        dod: ["ok"]
""",
    )
    res_seq = lint_tasks(proj_dir)
    assert res_seq.ok is True, res_seq.errors


def test_lint_spec_vague_req_and_ac_warnings_only(tmp_path: Path) -> None:
    proj_dir = init_project("spec-vague-warn", projects_dir=tmp_path)
    _write_spec(
        proj_dir,
        """# Spec: Vague REQ and AC checks

## 1. Context & Goals
Goal text.

## 2. Personas
- User

## 3. Functional Requirements
### REQ-001 Fast Search [MUST]
System provides fast and easy search for notes.
- AC-001.1 Given saved notes When user searches Then results appear
- AC-001.2 Given invalid filter When user submits Then error handling is user-friendly

### REQ-002 Fast Measured Search [MUST]
System provides fast search across notes.
- AC-002.1 Given 1000 notes When user searches Then response completes within 150 ms
- AC-002.2 Given invalid query When submitting Then HTTP 400 and "INVALID_QUERY" return fast

## 4. Non-Functional Requirements
### NFR-001 Latency — p95 < 150 ms

## 5. Out of Scope
Mobile app.

## 6. Assumptions
Local storage.

## 7. Glossary
Note — text record.
""",
    )
    res = lint_spec(proj_dir)
    assert res.ok is True, f"REQ/AC vague words must be warnings only, got errors={res.errors}"
    assert any("REQ-001" in w and "fast" in w.lower() for w in res.warnings)
    assert any("AC-001.2" in w and "user-friendly" in w.lower() for w in res.warnings)
    assert not any("REQ-002" in w for w in res.warnings)
    assert not any("AC-002.1" in w for w in res.warnings)
    assert not any("AC-002.2" in w for w in res.warnings)


@pytest.mark.parametrize(
    ("file_path", "pattern", "expected"),
    [
        ("src/auth/login.py", "src/auth/**", True),
        ("src/auth/sub/token.py", "src/auth/**", True),
        ("src/billing/pay.py", "src/auth/**", False),
        ("src/auth/login.py", "src/auth/*.py", True),
        ("src/auth/sub/login.py", "src/auth/*.py", False),
        ("src/recipes/api.ts", "src/recipes", True),
        ("src/recipes/api.ts", "src/recipe", False),
        ("./src/app.py", "src/app.py", True),
    ],
)
def test_matches_glob_matrix(file_path: str, pattern: str, expected: bool) -> None:
    assert matches_glob(file_path, pattern) is expected
