# Design: {{PROJECT_TITLE}} v{{DESIGN_VERSION}}

- **Project:** {{PROJECT_NAME}}
- **Spec Version:** v{{SPEC_VERSION}}
- **Architect:** `{{ARCHITECT_VENDOR}}`
- **Date:** {{DATE}}

## 1. Tech Stack
- **Runtime / Language:** {{RUNTIME_LANGUAGE}}
- **Framework / UI:** {{FRAMEWORK_UI}}
- **Database / Storage:** {{DATABASE_STORAGE}}
- **Testing / E2E:** {{TESTING_STACK}}
- **Packaging / Local Run:** {{PACKAGING_RUN}}

## Approved UI Decisions
<!-- Cite each G-UI decision path verbatim when ui_approval.status=approved.
     Use N/A when G-UI was skipped (factory ui skip <project> --reason "..."). -->
- **Status:** {{UI_APPROVAL_STATUS}}  <!-- approved | skipped -->
- **Decisions:**
  - group `{{UI_GROUP_ID}}` → `ui/decisions/{{UI_GATE_ID}}.json`
  - <!-- or: N/A — {{UI_SKIP_REASON}} -->

## 2. Architecture
{{ARCHITECTURE_OVERVIEW}}

```mermaid
flowchart LR
    Client["UI / Client"] --> API["API / Service Layer"]
    API --> Domain["Domain Logic"]
    Domain --> DB[("Database")]
```

## 3. Component -> REQ Mapping
| Component | Module Path | Covered REQs | Covered NFRs | Responsibilities |
|---|---|---|---|---|
| {{COMPONENT_CORE}} | `src/core/` | REQ-001 | NFR-001 | {{COMPONENT_CORE_DESC}} |
| {{COMPONENT_API}} | `src/api/` | REQ-001 | NFR-001 | {{COMPONENT_API_DESC}} |

## 4. Data Model
### Entity: {{ENTITY_1_NAME}}
| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | string / uuid | PK, NOT NULL | Primary identifier |
| `created_at` | datetime | NOT NULL | UTC ISO-8601 |

## 5. API Contracts
### `{{HTTP_METHOD}} {{ENDPOINT_PATH}}`
- **REQ / AC:** REQ-001 (`AC-001.1`)
- **Auth / Role:** {{AUTH_ROLE}}
- **Request Body:**
  ```json
  {}
  ```
- **Responses:**
  - `200 OK` / `201 Created`: `{}`
  - `400 Bad Request` / `404 Not Found` / `409 Conflict`: `{"error": "<message>"}`

## 6. Folder Structure
```text
projects/{{PROJECT_NAME}}/
├── .sdd/
├── src/
│   ├── core/
│   └── api/
└── tests/
    ├── core/
    ├── api/
    └── e2e/
```

## 7. Architecture Decision Records (ADRs)
### ADR-001: {{ADR_001_TITLE}}
- **Context:** {{ADR_001_CONTEXT}}
- **Decision:** {{ADR_001_DECISION}}
- **Alternatives Considered:** {{ADR_001_ALTERNATIVES}}
- **Consequences:** {{ADR_001_CONSEQUENCES}}

## 8. Test Strategy
- **Unit / component (Developer):** TDD per function/module for assigned `AC-xxx.y`; put `REQ-xxx` / `AC-xxx.y` in **test function/case names** (not only docstrings). Developer **emits** machine-readable unit reports (JUnit XML and/or Vitest/coverage JSON).
- **Functional QA (not unit):** checklist-first; verify features via **manual UI** and/or **e2e** journeys; optional black-box **feature** API scenarios — never new per-function unit tests from QA.
- **E2E (lean):** smoke / primary happy paths + 2–3 highest-risk negative UI/API journeys.
- **Coverage & Outputs:** Developer domain coverage `>= 80%` (or NFR). QA **persists** observed Developer unit report paths under `.sdd/reports/` (e.g. `unit-junit.xml` / `unit-results.json`) plus QA’s own e2e/feature reports (Playwright JSON / feature JUnit) for `factory trace --strict`.
