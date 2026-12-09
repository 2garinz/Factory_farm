# Review {{TASK_ID}} round {{ROUND}} - reviewer: {{REVIEWER_VENDOR}}, author: {{AUTHOR_VENDOR}}

- **Project:** {{PROJECT_NAME}}
- **Branch:** {{BRANCH}}
- **Commit:** {{COMMIT_SHA}}
- **Date:** {{DATE}}

Verdict: approve | changes_requested

## Соответствие AC
- AC-001.1: ✅ {{TEST_REF}} — {{VERIFICATION_NOTE}}
- AC-001.2: ❌ {{MISSING_OR_FAILING_DETAIL}}

## Замечания
- [blocking] {{BLOCKING_ISSUE}}
- [nit] {{NIT_SUGGESTION}}

## Checklist Summary
- **Cross-vendor check (`author != reviewer`):** {{AUTHOR_VENDOR}} -> {{REVIEWER_VENDOR}}
- **Design conformance (`03-design.md`):** {{DESIGN_CHECK}}
- **`owns` boundary respected:** {{OWNS_CHECK}}
- **Commit trailers (`REQ-xxx`, `Task: {{TASK_ID}}`):** {{TRAILER_CHECK}}
- **Secrets & security hygiene:** {{SECURITY_CHECK}}
