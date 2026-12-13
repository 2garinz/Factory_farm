# QA Checklist: {{PROJECT_TITLE}}

- **Project:** {{PROJECT_NAME}}
- **QA Agent:** `{{QA_VENDOR}}` (from `available_vendors` / `agents.qa`)
- **Source Spec:** `.sdd/01-spec.md`
- **Design Test Strategy:** `.sdd/03-design.md`
- **Date drafted:** {{DATE}}
- **Status:** draft | ready_for_execution | executed

> Draft **before** execution. Rows verify **functionality** (UI journeys / feature behavior), not individual functions.
> Unit/function coverage is **Developer** responsibility — QA only records observed unit-suite totals, does not add unit tests.
> Methods allowed: `manual-ui` | `e2e` | `feature` | `measure` | `n/a`.
> Pick **one** concrete method per row (do not write `e2e + manual-ui` or `manual-ui / e2e / feature`).

## 1. Scope
- **Build under test:** `main` @ {{COMMIT_SHA}}
- **In scope (features / journeys):** {{SCOPE_IN}}
- **Out of scope:** {{SCOPE_OUT}}
- **Developer unit suite (observed, not authored by QA):** `{{UNIT_CMD}}` → {{UNIT_PASS}}/{{UNIT_TOTAL}}

## 2. AC Checklist (functional behavior)

| ID | Check ID | REQ | Priority | Given / When / Then (short) | Method | Planned UI path / feature scenario | Result | Evidence |
|---|---|---|---|---|---|---|---|---|
| CHK-AC-001 | AC-001.1 | REQ-001 | MUST | {{AC_SUMMARY}} | e2e | {{PLANNED_JOURNEY}} | pending / pass / fail / blocked | {{EVIDENCE}} |

## 3. NFR Checklist

| ID | Check ID | Metric / target | Method | Planned check | Result | Evidence |
|---|---|---|---|---|---|---|
| CHK-NFR-001 | NFR-001 | {{NFR_TARGET}} | measure / n/a | `{{PLANNED_CMD}}` | pending / pass / fail / n/a | {{EVIDENCE}} |

## 4. Negative scenarios (functionality)

Mark **2–3 highest-risk** as `e2e` or `manual-ui` P0. Others may be `feature` / `manual-ui`. Do **not** use unit methods here.

| ID | Scenario | Related AC | Method | E2E priority | Planned journey | Result | Evidence |
|---|---|---|---|---|---|---|---|
| CHK-NEG-001 | {{NEG_SCENARIO}} | AC-xxx.y | e2e | P0 | {{PLANNED_JOURNEY}} | pending / pass / fail / blocked | {{EVIDENCE}} |
| CHK-NEG-002 | {{NEG_SCENARIO}} | AC-xxx.y | manual-ui | P0 | {{PLANNED_JOURNEY}} | pending / pass / fail / blocked | {{EVIDENCE}} |
| CHK-NEG-003 | {{NEG_SCENARIO}} | AC-xxx.y | feature | — | {{PLANNED_JOURNEY}} | pending / pass / fail / blocked | {{EVIDENCE}} |

## 5. Smoke / primary journeys

| ID | Check | UI / launch steps | Expected | Method | Result | Evidence |
|---|---|---|---|---|---|---|
| CHK-SMOKE-001 | App starts healthy | `{{SMOKE_CMD}}` | {{SMOKE_EXPECTED}} | e2e / manual-ui | pending / pass / fail | {{EVIDENCE}} |
| CHK-SMOKE-002 | Primary happy path | {{PRIMARY_FLOW}} | {{FLOW_EXPECTED}} | e2e / manual-ui | pending / pass / fail | {{EVIDENCE}} |

## 5.1. Usability on the integrated build

For each approved UI group, repeat the primary task at the smallest and largest supported widths in the decision's manifest. Include a recovery run after an error. When no widths are declared, use the actual target device width. Omit this section for projects without UI.

| ID | Group | Scenario | Width (px) | Method | Observed path, friction and outcome | Result | Screenshot relative to .sdd |
|---|---|---|---|---|---|---|---|
| CHK-UX-001 | {{GROUP}} | primary | {{WIDTH}} | e2e | {{ACTIONS_AND_VISIBLE_CONFIRMATION}} | pending | reports/ux/primary-small.png |
| CHK-UX-002 | {{GROUP}} | primary | {{WIDTH}} | e2e | {{ACTIONS_AND_VISIBLE_CONFIRMATION}} | pending | reports/ux/primary-large.png |
| CHK-UX-003 | {{GROUP}} | recovery | {{WIDTH}} | manual-ui | {{ERROR_CORRECTION_AND_RETAINED_DATA}} | pending | reports/ux/recovery.png |

Use unique IDs and one distinct PNG or JPEG per check with synthetic data. Use `manual-ui` or `e2e`. Report unresolved findings with a bug ID and mark the row fail or blocked.

## 6. Coverage gates

| Gate | Target | Notes |
|---|---|---|
| All `[MUST]` AC rows | Result ≠ pending; method ≠ unit | Functional proof required |
| E2E / manual-ui minimum | All `CHK-SMOKE-*` + 2–3 P0 `CHK-NEG-*` | Lean browser/UI coverage |
| No QA unit authorship | QA did not add per-function unit tests | Gaps → bug to Implement |
| Checklist ↔ report | Every CHK-* in `test-report.md` | Auditor verifies |

## 7. Execution log
- **Started:** {{EXEC_STARTED}}
- **Finished:** {{EXEC_FINISHED}}
- **Linked report:** `.sdd/reports/test-report.md`
- **Bugs opened:** {{BUG_IDS}}
