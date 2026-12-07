# Design Review round {{ROUND}} — reviewer: {{REVIEWER_VENDOR}}, author: {{AUTHOR_VENDOR}}

- **Project:** {{PROJECT_NAME}}
- **Spec Version:** v{{SPEC_VERSION}}
- **Design Version:** v{{DESIGN_VERSION}}
- **Date:** {{DATE}}

Verdict: approve | changes_requested

## Requirement & NFR Coverage
| ID | Priority | Mapped Component | Status | Notes |
|---|---|---|---|---|
| REQ-001 | MUST | {{COMPONENT_NAME}} | ✅ / ❌ | {{COVERAGE_NOTE}} |
| NFR-001 | NFR | {{COMPONENT_NAME}} | ✅ / ❌ | {{NFR_NOTE}} |

## Findings
- [blocking] {{BLOCKING_FINDING}}
- [nit] {{NIT_FINDING}}

## Consistency & Scope Check
- **Data Model <-> API Contracts consistency:** {{CONTRACT_CONSISTENCY}}
- **Over-engineering / YAGNI check:** {{YAGNI_CHECK}}
- **Parallel `owns` boundary readiness:** {{PARALLEL_BOUNDARY_CHECK}}
- **Test Strategy & `factory trace` readiness:** {{TEST_STRATEGY_CHECK}}
