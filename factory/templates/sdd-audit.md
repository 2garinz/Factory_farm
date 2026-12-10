# SDD Audit Report: {{PROJECT_TITLE}}

- **Project:** {{PROJECT_NAME}}
- **Auditor Agent:** `{{AUDITOR_VENDOR}}`
- **Spec Version:** v{{SPEC_VERSION}}
- **Commit:** {{COMMIT_SHA}}
- **Date:** {{DATE}}

Verdict: compliant | gaps_found

## 1. Traceability Matrix (from `uv run factory trace`)
| REQ | Priority | AC | Tasks | Tests | Status |
|---|---|---|---|---|---|
| REQ-001 | MUST | AC-001.1, AC-001.2 | T-001, T-002 | {{TEST_SUMMARY}} | ✅ / ⚠️ gap |

## 2. Semantic Verification Findings
| REQ / AC | Implementation Ref | Test Ref | Semantic Check | Notes |
|---|---|---|---|---|
| AC-001.1 | `{{SRC_REF}}` | `{{TEST_REF}}` | ✅ genuine / ❌ superficial | {{SEMANTIC_NOTE}} |

## 3. Gap & Drift Cards (Route -> `implement`)
| Card ID | Type | REQ / AC | Observed Drift or Missing Coverage | Action Required |
|---|---|---|---|---|
| GAP-001 | gap | {{REQ_AC}} | {{DRIFT_DESCRIPTION}} | {{ACTION_REQUIRED}} |

## 4. Scope Creep & Spec-Change Cards (Route -> Human / `Analyst`)
| Card ID | Type | Files / Symbols | Description | Proposed Resolution |
|---|---|---|---|---|
| SC-001 | spec-change | `{{FILES_OR_SYMBOLS}}` | {{SCOPE_CREEP_DESC}} | `add_to_spec` / `remove_code` |

## 5. QA Checklist Functional Audit
| Check | Expected | Observed | Finding |
|---|---|---|---|
| `qa-checklist.md` exists + `Status: executed` | yes | {{CHK_STATUS}} | {{CHK_NOTE}} |
| Every `[MUST]` AC has `CHK-AC-*` with Result ≠ pending | yes | {{MUST_ROWS}} | {{MUST_NOTE}} |
| MUST methods are functional (`manual-ui` / `e2e` / `feature`) | no unit-only MUST rows | {{METHOD_AUDIT}} | {{METHOD_NOTE}} |
| Smoke + 2–3 P0 negatives have UI/e2e / `manual-ui` evidence | yes | {{SMOKE_NEG}} | {{SMOKE_NOTE}} |
| `test-report.md` links checklist IDs | yes | {{REPORT_LINKS}} | {{REPORT_NOTE}} |

## 6. NFR & Governance Hygiene
- **NFRs Verified or Accounted:** {{NFR_AUDIT_STATUS}}
- **Cross-vendor Reviews Verified (`author != reviewer`):** {{CROSS_REVIEW_AUDIT_STATUS}}
- **Git Commit Trailers (`REQ-xxx`, `Task: T-xxx`):** {{COMMIT_TRAILER_AUDIT_STATUS}}
