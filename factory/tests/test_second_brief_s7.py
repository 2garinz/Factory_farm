"""Criterion S7 end-to-end automated Factory run on a distinct second brief in tmp_path."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from factory.cli.main import app
from factory.cli.state import load_state, save_state


runner = CliRunner()


def test_second_brief_smart_bookmark_vault_e2e(tmp_path: Path) -> None:
    slug = "smart-bookmark-vault"
    projects_dir = tmp_path / "projects"

    def run_cli(*args: str) -> str:
        res = runner.invoke(app, [*args, "--projects-dir", str(projects_dir)])
        assert res.exit_code == 0, (
            f"Command `factory {' '.join(args)}` failed ({res.exit_code}):\n"
            f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
        return res.stdout

    # Stage 0: Intake
    run_cli("init", slug, "--title", "Smart Bookmark Vault", "--autonomy", "autonomous")
    proj_dir = projects_dir / slug
    sdd_dir = proj_dir / ".sdd"
    (sdd_dir / "00-brief.md").write_text(
        "# Brief: Smart Bookmark Vault\n\nSave, tag, and full-text search web bookmarks offline.\n",
        encoding="utf-8",
    )
    run_cli("stage", slug, "intake", "--start")
    run_cli("card", "add", slug, "E-01", "--type", "epic")
    run_cli("stage", slug, "intake", "--done", "--artifact", "00-brief.md")

    # Stage 1: Spec + lint spec
    run_cli("stage", slug, "spec", "--start")
    (sdd_dir / "01-spec.md").write_text(
        """# Spec: Smart Bookmark Vault v1.0

## 1. Контекст и цели
Personal offline-ready bookmark manager with instant full-text search and tag filters.

## 2. Персоны
- Knowledge Worker

## 3. Функциональные требования
### REQ-001 Save Bookmark with URL and Tags [MUST]
User can save a bookmark with validated URL, title, and normalized tags.
- AC-001.1 Given a valid https URL and tags When user saves bookmark Then bookmark persists in vault
- AC-001.2 Given an invalid URL without scheme When user submits Then validation error is returned

### REQ-002 Full-Text & Tag Search [MUST]
User can search saved bookmarks by keyword or tag filter.
- AC-002.1 Given saved bookmarks When searching by keyword or tag Then matching entries return sorted by recency

### REQ-003 Export Vault Markdown [SHOULD]
User can export bookmarks to a portable Markdown file.
- AC-003.1 Given existing bookmarks When triggering export Then valid Markdown is generated

## 4. Нефункциональные требования
### NFR-001 Search Latency — search queries complete within 50 ms on 5000 bookmarks
### NFR-002 Data Integrity — 100% UTF-8 preservation across titles and tags

## 5. Вне рамок
Browser extension sync in v1.

## 6. Допущения
Local filesystem storage.

## 7. Глоссарий
Vault — local bookmark store.

## 8. Changelog
- v1.0 initial spec.
""",
        encoding="utf-8",
    )
    run_cli("lint", "spec", slug)
    run_cli("stage", slug, "spec", "--done", "--artifact", "01-spec.md")

    # Stage 2: Grill-me + Gate G1
    run_cli("stage", slug, "grill_me", "--start")
    (sdd_dir / "02-questions.md").write_text(
        "# Grill-me: Smart Bookmark Vault\n\n- **Open `blocker` questions:** 0\n",
        encoding="utf-8",
    )
    run_cli("gate", slug, "G1", "--approve", "--note", "Spec approved for MVP")
    run_cli("stage", slug, "grill_me", "--done", "--artifact", "02-questions.md")
    run_cli("ui", "skip", slug, "--reason", "CLI vault MVP has no separate UI gate artifacts")

    # Stage 3 & 3a: Design + Design Review + Gate G2
    run_cli("stage", slug, "design", "--start")
    (sdd_dir / "03-design.md").write_text(
        "# Design: Smart Bookmark Vault\n\n- `src/vault/store.py` (REQ-001)\n"
        "- `src/vault/search.py` (REQ-002)\n\n## ADR-001 Local filesystem\n",
        encoding="utf-8",
    )
    run_cli("stage", slug, "design", "--done", "--artifact", "03-design.md")
    run_cli("stage", slug, "design_review", "--start")
    (sdd_dir / "reviews" / "design-r1.md").write_text(
        "# Design Review R1 — reviewer: antigravity, author: claude\nVerdict: approve\n",
        encoding="utf-8",
    )
    run_cli("gate", slug, "G2", "--approve", "--note", "Design approved")
    run_cli("stage", slug, "design_review", "--done", "--artifact", "reviews/design-r1.md")

    # Stage 4: Decompose + lint tasks + plan-to-orca --dry-run
    run_cli("stage", slug, "decompose", "--start")
    (sdd_dir / "04-tasks.yaml").write_text(
        """epics:
  - id: E-01
    title: Bookmark Vault Core
    reqs: [REQ-001, REQ-002, REQ-003]
    tasks:
      - id: T-001
        title: Bookmark Storage & URL Validation
        reqs: [REQ-001]
        acs: [AC-001.1, AC-001.2]
        size: L
        deps: []
        owns: ["src/vault/store.py", "tests/test_store.py"]
        dod: ["AC-001.1 and AC-001.2 tests pass"]
        subtasks:
          - { id: T-001.1, title: "URL validator" }
          - { id: T-001.2, title: "JSON UTF-8 vault persistence" }
      - id: T-002
        title: Keyword & Tag Search Index
        reqs: [REQ-002]
        acs: [AC-002.1]
        size: M
        deps: [T-001]
        owns: ["src/vault/search.py", "tests/test_search.py"]
        dod: ["AC-002.1 tests pass"]
        subtasks: []
      - id: T-003
        title: Markdown Export Command
        reqs: [REQ-003]
        acs: [AC-003.1]
        size: S
        deps: [T-001]
        owns: ["src/vault/export.py", "tests/test_export.py"]
        dod: ["AC-003.1 tests pass"]
        subtasks: []
""",
        encoding="utf-8",
    )
    run_cli("lint", "tasks", slug)
    run_cli("plan-to-orca", slug, "--dry-run")
    run_cli("stage", slug, "decompose", "--done", "--artifact", "04-tasks.yaml")

    # Stage 5: Implement + dry-run dispatch + production code & tests
    run_cli("stage", slug, "implement", "--start")
    for tid in ("T-001", "T-002", "T-003"):
        run_cli("dispatch", slug, "--task", tid, "--dry-run")

    (proj_dir / "src" / "vault").mkdir(parents=True, exist_ok=True)
    (proj_dir / "src" / "vault" / "store.py").write_text(
        '"""REQ-001 Bookmark storage."""\ndef save_bookmark(url: str):\n    return url.startswith("https://")\n',
        encoding="utf-8",
    )
    (proj_dir / "src" / "vault" / "search.py").write_text(
        '"""REQ-002 Search engine."""\ndef search(q: str):\n    return []\n',
        encoding="utf-8",
    )
    (proj_dir / "src" / "vault" / "export.py").write_text(
        '"""REQ-003 Markdown exporter."""\ndef export_md():\n    return "# Bookmarks"\n',
        encoding="utf-8",
    )
    (proj_dir / "tests" / "test_store.py").write_text(
        '"""Tests AC-001.1 and AC-001.2 for REQ-001."""\n', encoding="utf-8"
    )
    (proj_dir / "tests" / "test_search.py").write_text(
        '"""Tests AC-002.1 for REQ-002."""\n', encoding="utf-8"
    )
    (proj_dir / "tests" / "test_export.py").write_text(
        '"""Tests AC-003.1 for REQ-003."""\n', encoding="utf-8"
    )

    run_cli(
        "card",
        "update",
        slug,
        "T-001",
        "--subtask",
        "T-001.1=done",
        "--subtask",
        "T-001.2=done",
    )
    # Stand in for commits produced by the simulated dry-run implementation agents.
    state = load_state(proj_dir)
    for tid in ("T-001", "T-002", "T-003"):
        state["cards"][tid]["commit_sha"] = "a" * 40
    save_state(proj_dir, state)
    run_cli("stage", slug, "implement", "--done")

    # Stage 6: Cross-vendor Code Review
    run_cli("stage", slug, "code_review", "--start")
    for tid in ("T-001", "T-002", "T-003"):
        reviewer = run_cli("pick-reviewer", slug, "--task", tid).strip()
        author = load_state(proj_dir)["cards"][tid]["author_vendor"]
        assert reviewer != author
        rev_rel = f"reviews/{tid}-r1.md"
        (sdd_dir / rev_rel).write_text(
            f"# Review {tid} round 1 — reviewer: {reviewer}, author: {author}\nVerdict: approve\n",
            encoding="utf-8",
        )
        run_cli(
            "card",
            "update",
            slug,
            tid,
            "--column",
            "done",
            "--review-round",
            "1",
            "--verdict",
            "approve",
            "--artifact",
            rev_rel,
        )
    # The dry-run walkthrough does not merge git branches.
    state = load_state(proj_dir)
    for tid in ("T-001", "T-002", "T-003"):
        state["cards"][tid]["merged_commit"] = "b" * 40
    save_state(proj_dir, state)
    run_cli("stage", slug, "code_review", "--done")

    # Stage 7: QA + test reports
    run_cli("stage", slug, "qa", "--start")
    reports_dir = proj_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "junit.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuite name="vault" tests="4" failures="0">
  <testcase classname="tests.test_store" name="test_AC-001.1_save_valid" />
  <testcase classname="tests.test_store" name="test_AC-001.2_reject_invalid" />
  <testcase classname="tests.test_search" name="test_REQ-002_AC-002.1_search" />
  <testcase classname="tests.test_export" name="test_REQ-003_AC-003.1_export" />
</testsuite>
""",
        encoding="utf-8",
    )
    (sdd_dir / "reports" / "qa-checklist.md").write_text(
        """# QA Checklist

- **Status:** executed

## 2. AC Checklist (functional behavior)

| ID | Check ID | REQ | Priority | Given / When / Then (short) | Method | Planned UI path / feature scenario | Result | Evidence |
|---|---|---|---|---|---|---|---|---|
| CHK-AC-001 | AC-001.1 | REQ-001 | MUST | valid item saves | feature | create item | pass | junit.xml |
| CHK-AC-002 | AC-001.2 | REQ-001 | MUST | invalid rejected | feature | validation | pass | junit.xml |
| CHK-AC-003 | AC-002.1 | REQ-002 | MUST | search finds item | e2e | search UI | pass | junit.xml |
| CHK-AC-004 | AC-003.1 | REQ-003 | MUST | export succeeds | feature | export flow | pass | junit.xml |
""",
        encoding="utf-8",
    )
    (sdd_dir / "reports" / "test-report.md").write_text(
        "# QA Report\nOverall Status: pass\nChecklist: `.sdd/reports/qa-checklist.md`\n"
        "4 passed, 0 failed.\n",
        encoding="utf-8",
    )
    run_cli("stage", slug, "qa", "--done", "--artifact", "reports/test-report.md")

    # Stage 8: SDD Audit + strict trace
    run_cli("stage", slug, "sdd_audit", "--start")
    run_cli("trace", slug, "--strict")
    (sdd_dir / "reports" / "sdd-audit.md").write_text(
        "# SDD Audit\nVerdict: compliant\n", encoding="utf-8"
    )
    run_cli("stage", slug, "sdd_audit", "--done", "--artifact", "reports/sdd-audit.md")

    # Stage 9: Report + Board Sync + Board Export + Gate G3
    run_cli("stage", slug, "report", "--start")
    run_cli("board", "sync", slug)
    run_cli("board", "export", slug)
    run_cli("report", slug)
    met_out = run_cli("metrics", slug, "--json")
    run_cli("stage", slug, "report", "--done", "--artifact", "reports/final-report.md")
    run_cli("gate", slug, "G3", "--approve", "--note", "Release v0.1.0 accepted")

    # Verify all generated artifacts and metrics
    assert (sdd_dir / "orca-mock.json").is_file()
    assert (sdd_dir / "reports" / "traceability.json").is_file()
    assert (sdd_dir / "board.json").is_file()
    assert (sdd_dir / "board-snapshot.html").is_file()
    assert (sdd_dir / "reports" / "final-report.html").is_file()
    assert (sdd_dir / "reports" / "final-report.md").is_file()

    met = json.loads(met_out)["metrics"]
    assert met["must_reqs_total"] == 2
    assert met["must_reqs_passed"] == 2
    assert met["all_reqs_total"] == 3
    assert met["all_reqs_passed"] == 3
    assert met["done_subtasks"] == 2
    assert met["review_rounds_total"] == 3
    assert len(met["cross_reviews"]) == 3

    snap_html = (sdd_dir / "board-snapshot.html").read_text(encoding="utf-8")
    assert "Smart Bookmark Vault" in snap_html
    assert "window.__FACTORY_SNAPSHOT__" in snap_html
    assert "reviews/T-001-r1.md" in snap_html

    final_html = (sdd_dir / "reports" / "final-report.html").read_text(encoding="utf-8")
    assert "Smart Bookmark Vault" in final_html
    assert "REQ-001" in final_html
    assert "REQ-002" in final_html
    assert "REQ-003" in final_html
