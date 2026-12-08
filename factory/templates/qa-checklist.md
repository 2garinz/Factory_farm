# QA Checklist: {{PROJECT_TITLE}}

- **Project:** {{PROJECT_NAME}}
- **QA Agent:** `antigravity`
- **Source Spec:** `.sdd/01-spec.md`
- **Design Test Strategy:** `.sdd/03-design.md`
- **Date drafted:** {{DATE}}
- **Status:** draft | ready_for_execution | executed

> Draft this checklist **before** writing or running new QA suites.
> Every `[MUST]` `AC-xxx.y` and every measurable `NFR-xxx` MUST appear as a row.
> During execution, fill **Result** / **Evidence** only from observed runs (never invent).

## 1. Scope
- **Build under test:** `main` @ {{COMMIT_SHA}}
- **In scope:** {{SCOPE_IN}}
- **Out of scope / deferred:** {{SCOPE_OUT}}

## 2. AC Checklist (functional)

| ID | Check ID | REQ | Priority | Given / When / Then (short) | Method | Planned test / command | Result | Evidence |
|---|---|---|---|---|---|---|---|---|
| CHK-AC-001 | AC-001.1 | REQ-001 | MUST | {{AC_SUMMARY}} | unit / integration / e2e / manual | `{{PLANNED_TEST}}` | pending / pass / fail / blocked | {{EVIDENCE}} |

## 3. NFR Checklist

| ID | Check ID | Metric / target | Method | Planned command | Result | Evidence |
|---|---|---|---|---|---|---|
| CHK-NFR-001 | NFR-001 | {{NFR_TARGET}} | measure / smoke / N/A | `{{PLANNED_CMD}}` | pending / pass / fail / n/a | {{EVIDENCE}} |

## 4. Negative & Boundary Cases

Mark **2–3 highest-risk** negatives as `Method: e2e` (required e2e coverage). Other negatives → `integration` / `unit` / `manual`.

| ID | Scenario | Related AC | Method | E2E priority | Planned test | Result | Evidence |
|---|---|---|---|---|---|---|---|
| CHK-NEG-001 | {{NEG_SCENARIO}} | AC-xxx.y | e2e | P0 (must e2e) | `{{PLANNED_TEST}}` | pending / pass / fail / blocked | {{EVIDENCE}} |
| CHK-NEG-002 | {{NEG_SCENARIO}} | AC-xxx.y | e2e | P0 (must e2e) | `{{PLANNED_TEST}}` | pending / pass / fail / blocked | {{EVIDENCE}} |
| CHK-NEG-003 | {{NEG_SCENARIO}} | AC-xxx.y | integration | — | `{{PLANNED_TEST}}` | pending / pass / fail / blocked | {{EVIDENCE}} |

## 5. Smoke / Launch (all rows → e2e or launch automation)

| ID | Check | Command / steps | Expected | Method | Result | Evidence |
|---|---|---|---|---|---|---|
| CHK-SMOKE-001 | App starts healthy | `{{SMOKE_CMD}}` | {{SMOKE_EXPECTED}} | e2e / smoke | pending / pass / fail | {{EVIDENCE}} |
| CHK-SMOKE-002 | Primary happy path | {{PRIMARY_FLOW}} | {{FLOW_EXPECTED}} | e2e | pending / pass / fail | {{EVIDENCE}} |

## 6. Coverage gates (pre-declare)

| Gate | Target | Notes |
|---|---|---|
| Domain logic coverage | >= 80% (or spec NFR) | {{COVERAGE_NOTES}} |
| All `[MUST]` AC rows | Result ≠ pending | Blocking for Overall Status: pass |
| E2E minimum | All `CHK-SMOKE-*` + 2–3 P0 `CHK-NEG-*` automated in e2e | Do not balloon e2e beyond this without design note |
| Checklist ↔ report | Every CHK-* referenced in `test-report.md` | Auditor verifies |

## 7. Execution log
- **Started:** {{EXEC_STARTED}}
- **Finished:** {{EXEC_FINISHED}}
- **Linked report:** `.sdd/reports/test-report.md`
- **Bugs opened:** {{BUG_IDS}}
