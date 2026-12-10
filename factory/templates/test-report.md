# Test Report: {{PROJECT_TITLE}}

- **Project:** {{PROJECT_NAME}}
- **QA Agent:** `{{QA_VENDOR}}`
- **Branch / Commit:** {{BRANCH}} @ {{COMMIT_SHA}}
- **Date:** {{DATE}}
- **Checklist:** `.sdd/reports/qa-checklist.md` (must be `Status: executed`)

Overall Status: pass | fail

## 1. Summary
- **Checklist MUST rows:** {{CHK_MUST_PASS}} pass / {{CHK_MUST_FAIL}} fail / {{CHK_MUST_PENDING}} pending
- **QA methods used:** manual-ui {{N_MANUAL}} / e2e {{N_E2E}} / feature {{N_FEATURE}}
- **Developer unit suite (observed only):** {{UNIT_PASS}}/{{UNIT_TOTAL}} via `{{UNIT_CMD}}`
- **QA functional tests run:** {{TOTAL_TESTS}} (pass {{PASSED_TESTS}} / fail {{FAILED_TESTS}} / skip {{SKIPPED_TESTS}})
- **Domain Logic Coverage (Developer):** {{COVERAGE_PERCENT}}%
- **Smoke Launch:** {{SMOKE_STATUS}}

## 2. Suites
| Suite | Owner | Command | Passed | Failed | Skipped | Duration | Artifact |
|---|---|---|---|---|---|---|---|
| Unit / component | Developer | `{{UNIT_CMD}}` | {{UNIT_PASS}} | {{UNIT_FAIL}} | {{UNIT_SKIP}} | {{UNIT_DURATION}} | `{{UNIT_REPORT_PATH}}` |
| Feature / API scenario | QA (optional) | `{{FEATURE_CMD}}` | {{FEATURE_PASS}} | {{FEATURE_FAIL}} | {{FEATURE_SKIP}} | {{FEATURE_DURATION}} | `{{FEATURE_REPORT_PATH}}` |
| E2E (Playwright / UI) | QA | `{{E2E_CMD}}` | {{E2E_PASS}} | {{E2E_FAIL}} | {{E2E_SKIP}} | {{E2E_DURATION}} | `{{E2E_REPORT_PATH}}` |
| Manual UI walks | QA | (checklist steps) | — | — | — | — | screenshots / notes |

## 3. AC Verification Matrix (from checklist — functional)
| Checklist ID | AC ID | REQ ID | Method | Journey / scenario | Result | Evidence |
|---|---|---|---|---|---|---|
| CHK-AC-001 | AC-001.1 | REQ-001 | manual-ui / e2e / feature | `{{TEST_CASE_REF}}` | ✅ / ❌ | {{EVIDENCE}} |

## 4. NFR Verification (from checklist)
| Checklist ID | NFR ID | Target Metric | Measured Result | Status | Notes |
|---|---|---|---|---|---|
| CHK-NFR-001 | NFR-001 | {{NFR_TARGET}} | {{NFR_MEASURED}} | ✅ / ❌ / N/A | {{NFR_NOTES}} |

## 5. Bug Cards (Route -> `implement`)
| Bug ID | Severity | REQ / AC | Title | Expected | Actual | Suggested `owns` |
|---|---|---|---|---|---|---|
| BUG-001 | high | REQ-001 / AC-001.1 | {{BUG_TITLE}} | {{EXPECTED}} | {{ACTUAL}} | `{{SUGGESTED_OWNS}}` |
