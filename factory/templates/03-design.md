# Design: {{PROJECT_TITLE}} v{{DESIGN_VERSION}}

- **Project:** {{PROJECT_NAME}}
- **Spec Version:** v{{SPEC_VERSION}}
- **Architect:** `claude`
- **Date:** {{DATE}}

## 1. Tech Stack
- **Runtime / Language:** {{RUNTIME_LANGUAGE}}
- **Framework / UI:** {{FRAMEWORK_UI}}
- **Database / Storage:** {{DATABASE_STORAGE}}
- **Testing / E2E:** {{TESTING_STACK}}
- **Packaging / Local Run:** {{PACKAGING_RUN}}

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
- **Unit Tests:** TDD per `AC-xxx.y` tagged with `REQ-xxx` and `AC-xxx.y`.
- **Integration Tests:** API + Database contract checks.
- **E2E Tests:** Playwright lean suite — smoke / primary happy paths plus 2–3 highest-risk negative checks; remaining AC coverage via unit/integration.
- **Coverage & Outputs:** `>= 80%` domain logic coverage; emit JUnit XML / Playwright JSON for `factory trace`.
