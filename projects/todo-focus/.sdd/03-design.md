# Design: Todo Focus MVP v1.0

- **Project:** todo-focus
- **Spec Version:** v2.0
- **Architect:** `claude`
- **Date:** 2026-12-08

---

## 1. Tech Stack

- **Runtime / Language:** Python `3.11+` (`3.11.15` in environment), **100% Python standard library** in runtime (`sqlite3`, `http.server.ThreadingHTTPServer`, `json`, `re`, `datetime`, `urllib.parse`, `pathlib`, `argparse`, `dataclasses`, `typing`). Zero third-party runtime web frameworks or ORMs (`NFR-002`). Explicit `encoding="utf-8"` on every file read/write, JSON serialization (`ensure_ascii=False`), and HTTP response header.
- **Framework / UI:** Vanilla HTML5 + CSS3 + native ES Modules (`src/todo_focus/static/index.html`, `styles.css`, `app.js`), zero JS/CSS frameworks, zero frontend bundlers, zero external CDN requests, total static payload `<= 100 KB` (`REQ-005`, `NFR-001`, `NFR-002`).
- **Database / Storage:** Local SQLite (`sqlite3` built-in, SQLite `3.53.1`) configured per connection with `PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `PRAGMA synchronous = NORMAL`, `PRAGMA busy_timeout = 5000`, `isolation_level = None` (explicit `BEGIN IMMEDIATE` write transactions), `100%` parameterized `?` SQL bindings (`NFR-002`).
- **Testing / E2E:** `pytest` + `pytest-cov` executed via `uv run pytest --junitxml=reports/junit.xml --cov=todo_focus` with `>= 85%` coverage target (`NFR-003`) and full suite duration `<= 60 sec`. Covers pure domain unit tests, SQLite schema/concurrency/2,000-task `< 50 ms` p95 benchmark, API + OpenAPI 3.1 parity & Markdown export tests, static UI/XSS & bundle-size guards, and live `ThreadingHTTPServer` E2E tests.
- **Packaging / Local Run:** `projects/todo-focus/pyproject.toml` (`pythonpath = ["src"]`, `testpaths = ["tests"]`, zero runtime dependencies) + `uv run python -m todo_focus` (`src/todo_focus/__main__.py`).

---

## 2. Architecture

Todo Focus follows a clean layered modular monolith designed for fast single-process local execution on Windows/macOS/Linux with zero third-party runtime dependencies and strict file ownership boundaries across 4 parallelizable worktree tasks (`T-101`..`T-104`):

1. **Presentation Layer (`src/todo_focus/static/`):**
   - Responsive single-page application (`360 px` mobile to `1440 px` desktop, zero horizontal overflow) served from `/`, `/styles.css`, and `/app.js`.
   - Parses comma-separated tags in the task form into JSON `list[str]`, leaves `<input type="date">` without `min=today` (sending empty date as `deadline: null`), renders all user-entered text (`title`, `tags`, Markdown preview) via `textContent` / `createTextNode` (`AC-005.2`), manages a single `25`-minute (`1500 sec`) Pomodoro timer persisted in `localStorage` with UUID `client_session_id` and automatic reset on `Reset`/`done`/delete/`404`/`409`, and preserves filter state while rendering API errors in a notification banner.
2. **HTTP Transport & Export Layer (`src/todo_focus/api.py`, `src/todo_focus/exporter.py`, `src/todo_focus/__main__.py`):**
   - `ThreadingHTTPServer` + `BaseHTTPRequestHandler` routes static assets and JSON/Markdown REST endpoints (`/api/health`, `/api/tasks`, `/api/tasks/{id}`, `/api/tasks/{id}/focus-sessions`, `/api/export/markdown`).
   - Enforces uniform JSON error envelope `{"error": {"code": ..., "message": ..., "fieldErrors": {...}}}`, explicit UTF-8 headers (`charset=utf-8`), and single-pass Markdown/HTML metacharacter escaping in `exporter.py`.
3. **Domain Layer (`src/todo_focus/domain.py`):**
   - Pure, deterministic validation, normalization, date parsing (`^\d{4}-\d{2}-\d{2}$` + Gregorian calendar check), tag canonicalization (`trim`, space-collapse, control-char rejection, `casefold`, order-preserving deduplication, `<= 20` tags of `1..50` chars), UTC `is_overdue` computation, filter matching (`status`, exact `casefold` `tag`, substring `casefold` `q`), and deterministic sorting.
4. **Persistence Layer (`src/todo_focus/db.py`):**
   - Thread-safe per-operation/per-request SQLite WAL connections with `PRAGMA foreign_keys = ON`, parameterized SQL queries (`?`), and `BEGIN IMMEDIATE` transactions ensuring atomic `focus_sessions` history inserts + `tasks.focus_sessions` counter increments and `client_session_id` idempotency.

```mermaid
flowchart LR
    Browser["Vanilla ESM UI (src/todo_focus/static/, localStorage timer)"] -->|"HTTP JSON / Markdown / Static"| HTTP["HTTP Handler (src/todo_focus/api.py on ThreadingHTTPServer)"]
    HTTP -->|"Markdown Render"| Exporter["Markdown Exporter (src/todo_focus/exporter.py)"]
    HTTP -->|"Validate & Normalize"| Domain["Pure Domain Rules (src/todo_focus/domain.py)"]
    Domain --> DB["SQLite Repository (src/todo_focus/db.py)"]
    Exporter --> DB
    DB -->|"WAL, FK=ON, BEGIN IMMEDIATE"| SQLite[("SQLite DB (tasks + focus_sessions)")]
```

---

## 3. Component -> REQ Mapping

| Component | Module Path | Covered REQs | Covered NFRs | Responsibilities |
|---|---|---|---|---|
| **Domain Core** | `src/todo_focus/domain.py` | REQ-001, REQ-002, REQ-003, REQ-004 | NFR-001, NFR-002, NFR-003 | Title/priority/status validation, `tags: list[str]` normalization & limits (`<= 20`, `1..50`, printable chars allowed, control chars rejected), strict `^\d{4}-\d{2}-\d{2}$` + Gregorian date validation, read-only field filtering, UTC `is_overdue`, exact `tag` vs substring `q` matching, deterministic sort key, `duration_sec` (`1..7200`, default `1500`) & `client_session_id` validation, typed `DomainError` |
| **SQLite Persistence** | `src/todo_focus/db.py` | REQ-001, REQ-002, REQ-003, REQ-004 | NFR-001, NFR-002, NFR-003 | Schema DDL (`tasks`, `focus_sessions`, indexes), `WAL` + `PRAGMA foreign_keys = ON`, `100%` parameterized SQL (`?`), `BEGIN IMMEDIATE` atomic CRUD, status lifecycle (`active -> done` sets `completed_at`; edits on `done` preserve `completed_at`; `done -> active` clears `completed_at` & preserves `focus_sessions` + history), idempotent `client_session_id` focus session recording, export queries |
| **Markdown Exporter** | `src/todo_focus/exporter.py` | REQ-004, REQ-005 | NFR-001, NFR-002, NFR-003 | Single-pass `\r`/`\n` -> space normalization and `\`-escaping of `\`, `` ` ``, `*`, `_`, `[`, `]`, `<`, `>`, `#`, `|`; deterministic bullet-list formatting (`completed_at DESC, id DESC`); filter header line; `HTTP 200` empty state (`Выполненные задачи не найдены.`, `Итого: 0 задач, 0 фокус-сессий`) |
| **HTTP REST & Static Server** | `src/todo_focus/api.py`, `src/todo_focus/__main__.py` | REQ-001, REQ-002, REQ-003, REQ-004, REQ-005 | NFR-001, NFR-002, NFR-003 | `ThreadingHTTPServer` bootstrap, CLI flags/env (`--host`, `--port`, `--db`), route dispatch for `/api/health`, `/api/tasks*`, `/api/export/markdown`, static `/`, `/styles.css`, `/app.js`, UTF-8 headers, `Content-Disposition` for `download=1`, uniform `{"error": {"code", "message", "fieldErrors"}}` envelope |
| **Responsive Vanilla ESM UI** | `src/todo_focus/static/index.html`, `src/todo_focus/static/styles.css`, `src/todo_focus/static/app.js` | REQ-001, REQ-002, REQ-003, REQ-004, REQ-005 | NFR-001, NFR-002 | Zero-framework/zero-CDN UI `<= 100 KB`, responsive `360 px`–`1440 px` without overflow, CSV tag split to `list[str]`, `<input type="date">` without `min=today` (`""` -> `null`), filters + reset, single `1500 sec` timer in `localStorage` with `client_session_id` & auto-reset on `done`/delete/`404`/`409`, safe `textContent`/`createTextNode` DOM rendering, Markdown preview/copy/download, API error banner |

---

## 4. Data Model

All timestamps are stored as fixed-width UTC ISO-8601 strings (`YYYY-MM-DDTHH:MM:SS.ffffffZ`, generated via `datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")`), ensuring both exact `YYYY-MM-DD` extraction (`completed_at[:10]`) in UTC and strict chronological string ordering in SQL `ORDER BY`. Calendar deadlines (`tasks.deadline`) are stored as `YYYY-MM-DD` strings or `NULL`.

### Entity: `tasks` (REQ-001, REQ-002, REQ-003, REQ-004)
Stores personal and client tasks with normalized JSON tags and cached `focus_sessions` counter maintained atomically alongside `focus_sessions` rows.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY` | Auto-assigned SQLite rowid (`>= 1`); read-only in API |
| `title` | `TEXT` | `NOT NULL` | Trimmed non-empty string (`1..200` chars); printable special chars & `\r`/`\n` permitted (sanitized on export), `\0` rejected |
| `priority` | `TEXT` | `NOT NULL CHECK(priority IN ('high','medium','low'))` | Defaults to `'medium'` on `POST` if omitted |
| `tags_json` | `TEXT` | `NOT NULL` | JSON array of normalized unique `casefold` strings (`<= 20` items, each `1..50` chars, no `\r`/`\n`/`\t`/`\0`) |
| `deadline` | `TEXT` | `NULLABLE` | Optional `^\d{4}-\d{2}-\d{2}$` Gregorian date or `NULL`; past dates permitted |
| `status` | `TEXT` | `NOT NULL DEFAULT 'active' CHECK(status IN ('active','done'))` | `POST` creates `'active'` only |
| `focus_sessions` | `INTEGER` | `NOT NULL DEFAULT 0` | Atomically incremented inside `BEGIN IMMEDIATE` with `focus_sessions` insert; preserved on `done -> active`; read-only in API |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 timestamp (`...Z`); read-only in API |
| `updated_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 timestamp (`...Z`); updated on `POST`, `PATCH`, and new focus session completion; read-only in API |
| `completed_at` | `TEXT` | `NULLABLE` | UTC ISO-8601 timestamp (`...Z`); set on `active -> done`, preserved on `done` edits, cleared to `NULL` on `done -> active`; read-only in API |

- **Indexes:**
  - `CREATE INDEX IF NOT EXISTS idx_tasks_status_deadline ON tasks(status, deadline, created_at DESC, id DESC);`
  - `CREATE INDEX IF NOT EXISTS idx_tasks_completed_sort ON tasks(status, completed_at DESC, id DESC);`

### Entity: `focus_sessions` (REQ-003, NFR-002)
Append-only audit history of completed Pomodoro focus sessions, cascaded on task deletion and deduplicated by optional `client_session_id`.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PRIMARY KEY` | Session record ID |
| `task_id` | `INTEGER` | `NOT NULL REFERENCES tasks(id) ON DELETE CASCADE` | Cascade-deleted when parent task is deleted via `DELETE /api/tasks/{id}` |
| `duration_sec` | `INTEGER` | `NOT NULL` | Duration in seconds (`1 <= duration_sec <= 7200`; default `1500` in API, fixed `1500` in UI) |
| `client_session_id` | `TEXT` | `UNIQUE` (`NULLABLE`) | Optional client UUID (`1..128` chars, no control chars); SQLite `UNIQUE` allows multiple `NULL` rows for external API clients omitting it while guaranteeing single completion per UUID |
| `completed_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 timestamp (`...Z`) |

- **Indexes:**
  - `CREATE INDEX IF NOT EXISTS idx_focus_sessions_task_id ON focus_sessions(task_id, completed_at DESC, id DESC);`
  - Implicit unique index on `focus_sessions(client_session_id)`.

---

## 5. API Contracts

The canonical machine-readable contract is maintained in [`projects/todo-focus/.sdd/openapi.yaml`](./openapi.yaml) (**OpenAPI 3.1.0**) and verified against live routes in `tests/test_api_export.py`.

### Standard Error Envelope (All `4xx` / `5xx` JSON Responses)
Every API error returns `Content-Type: application/json; charset=utf-8` with the following JSON schema:
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Human-readable error summary",
    "fieldErrors": {
      "deadline": "Must match YYYY-MM-DD and be a valid Gregorian date"
    }
  }
}
```
Standard error codes: `VALIDATION_ERROR` (`400`), `INVALID_JSON` (`400`), `TASK_NOT_FOUND` (`404`), `NOT_FOUND` (`404`), `METHOD_NOT_ALLOWED` (`405`), `TASK_NOT_ACTIVE` (`409`), `CLIENT_SESSION_CONFLICT` (`409`), `INTERNAL_ERROR` (`500`).

### Canonical `Task` DTO
```json
{
  "id": 1,
  "title": "Подготовить отчёт клиенту",
  "priority": "high",
  "tags": ["client", "report"],
  "deadline": "2026-12-10",
  "status": "active",
  "is_overdue": false,
  "focus_sessions": 2,
  "created_at": "2026-12-08T10:00:00.123456Z",
  "updated_at": "2026-12-08T10:25:00.123456Z",
  "completed_at": null
}
```
`is_overdue` is computed dynamically against current UTC `YYYY-MM-DD`: `status == "active" and deadline is not None and deadline < utc_today_iso`.

---

### `GET /api/health`
- **REQ / AC:** Operational health probe (`NFR-001`, `NFR-002`)
- **Auth / Role:** None (single-user local workspace)
- **Responses:**
  - `200 OK`: `{"ok": true, "db": "connected", "tasks_count": 0}`

### `GET /api/tasks?status=all|active|done|overdue&tag=...&q=...`
- **REQ / AC:** REQ-002 (`AC-002.1`, `AC-002.2`, `AC-002.3`), NFR-001
- **Auth / Role:** None
- **Query Parameters:**
  - `status` (optional, default `"all"`): `"all"` | `"active"` | `"done"` | `"overdue"`. Any other value (including explicit empty `status=`) -> `400 VALIDATION_ERROR`.
  - `tag` (optional): exact `casefold` match against any normalized element in `task.tags` after trimming/collapsing whitespace (`?tag=work` does **not** match `"homework"`). Empty/whitespace-only ignored.
  - `q` (optional): `casefold` substring match in `task.title` or any element of `task.tags` (supporting both Cyrillic and Latin). Empty/whitespace-only ignored.
  - Combined via logical `AND`.
- **Sorting:** Deterministic order: `status ASC` (`active` before `done`), priority rank (`high` -> `medium` -> `low`), `deadline ASC NULLS LAST`, `created_at DESC`, `id DESC`.
- **Responses:**
  - `200 OK`: `{"items": [Task, ...], "total": N}` (empty list `{"items": [], "total": 0}` when 0 matches)
  - `400 Bad Request`: `{"error": {"code": "VALIDATION_ERROR", "message": "...", "fieldErrors": {"status": "..."}}}`

### `POST /api/tasks`
- **REQ / AC:** REQ-001 (`AC-001.1`, `AC-001.3`, `AC-001.4`)
- **Auth / Role:** None
- **Request Body:**
  ```json
  {
    "title": "Сверстать лендинг",
    "priority": "high",
    "tags": ["Work", "Frontend"],
    "deadline": "2026-12-12"
  }
  ```
  - `title`: required string, trimmed `1..200` chars (`\0` rejected).
  - `priority`: optional, defaults to `"medium"`, must be `"high" | "medium" | "low"`.
  - `tags`: optional, defaults to `[]`, strictly JSON `list[str]` (CSV string or non-string items -> `400`). No `\r`, `\n`, `\t`, `\0` (`400`). Each item trimmed, internal spaces collapsed, empty discarded, `casefold`-ed, deduplicated preserving first-seen order; each `1..50` chars, max `20` unique tags (`400` if exceeded). Printable special chars (`< > = ' "`) allowed.
  - `deadline`: optional (`null` or `^\d{4}-\d{2}-\d{2}$` valid Gregorian date; past dates allowed; `""` -> `400`).
  - `status`: optional; if provided MUST equal `"active"` (otherwise `400`).
  - Read-only fields (`id`, `focus_sessions`, `created_at`, `updated_at`, `completed_at`) if supplied are silently ignored.
- **Responses:**
  - `201 Created`: `{"task": Task}`
  - `400 Bad Request`: `{"error": {"code": "VALIDATION_ERROR", "message": "...", "fieldErrors": {...}}}`

### `GET /api/tasks/{id}`
- **REQ / AC:** REQ-001 (`AC-001.1`, `AC-001.3`)
- **Auth / Role:** None
- **Responses:**
  - `200 OK`: `{"task": Task}`
  - `404 Not Found`: `{"error": {"code": "TASK_NOT_FOUND", "message": "Task not found", "fieldErrors": {}}}`

### `PATCH /api/tasks/{id}`
- **REQ / AC:** REQ-001 (`AC-001.2`, `AC-001.3`, `AC-001.4`)
- **Auth / Role:** None
- **Request Body:** Partial JSON object containing any subset of `title`, `priority`, `tags`, `deadline`, `status` (read-only fields `id`, `focus_sessions`, `created_at`, `updated_at`, `completed_at` are ignored).
  - `active -> done`: sets `completed_at` to current UTC timestamp.
  - `done -> done` (or editing `title`/`priority`/`tags`/`deadline` while `status == "done"`): preserves original `completed_at` unchanged.
  - `done -> active`: clears `completed_at` to `null` while leaving `tasks.focus_sessions` and `focus_sessions` history rows untouched.
- **Responses:**
  - `200 OK`: `{"task": Task}`
  - `400 Bad Request`: `ErrorEnvelope` (`VALIDATION_ERROR` / `INVALID_JSON`)
  - `404 Not Found`: `ErrorEnvelope` (`TASK_NOT_FOUND`)

### `DELETE /api/tasks/{id}`
- **REQ / AC:** REQ-001 (`AC-001.3`), REQ-003 (`ON DELETE CASCADE`)
- **Auth / Role:** None
- **Responses:**
  - `204 No Content` (empty body; cascades deletion to `focus_sessions`)
  - `404 Not Found`: `ErrorEnvelope` (`TASK_NOT_FOUND`)

### `POST /api/tasks/{id}/focus-sessions`
- **REQ / AC:** REQ-003 (`AC-003.1`, `AC-003.3`, `AC-003.4`), NFR-001, NFR-002
- **Auth / Role:** None
- **Request Body:** Optional/empty JSON object `{}`:
  ```json
  {
    "duration_sec": 1500,
    "client_session_id": "550e8400-e29b-41d4-a716-446655440000"
  }
  ```
  - `duration_sec`: optional (defaults to `1500` when omitted); must be `int` and NOT `bool`, with `1 <= duration_sec <= 7200` (explicit `null`, `bool`, `float`, `<= 0`, `> 7200` -> `400`).
  - `client_session_id`: optional (`null` or non-empty string `1..128` chars after trim, no ASCII control chars `ord < 32` or `127`, else `400`).
- **Atomic `BEGIN IMMEDIATE` Resolution Order:**
  1. Look up `task` by `id`: if missing -> `404 TASK_NOT_FOUND`.
  2. If `client_session_id` provided, look up `focus_sessions` by `client_session_id`:
     - If found with `row.task_id == id` -> return `200 OK` `{"session": Session, "task": Task}` idempotently without incrementing or inserting.
     - If found with `row.task_id != id` -> return `409 Conflict` (`CLIENT_SESSION_CONFLICT`).
  3. If `task.status != "active"` -> return `409 Conflict` (`TASK_NOT_ACTIVE`).
  4. Insert into `focus_sessions`, increment `tasks.focus_sessions = focus_sessions + 1`, update `tasks.updated_at`, commit, and return `201 Created` `{"session": Session, "task": Task}`.
- **Responses:**
  - `201 Created`: `{"session": {"id", "task_id", "duration_sec", "client_session_id", "completed_at"}, "task": Task}`
  - `200 OK`: Idempotent replay with `{"session": ..., "task": Task}`
  - `400 Bad Request`: `ErrorEnvelope` (`VALIDATION_ERROR` / `INVALID_JSON`)
  - `404 Not Found`: `ErrorEnvelope` (`TASK_NOT_FOUND`)
  - `409 Conflict`: `ErrorEnvelope` (`TASK_NOT_ACTIVE` or `CLIENT_SESSION_CONFLICT`)

### `GET /api/export/markdown?tag=...&from=...&to=...&download=0|1`
- **REQ / AC:** REQ-004 (`AC-004.1`, `AC-004.2`, `AC-004.3`), REQ-005 (`AC-005.2`), NFR-002
- **Auth / Role:** None
- **Query Parameters:**
  - `tag` (optional): exact `casefold` match against normalized task tags (empty/whitespace ignored).
  - `from`, `to` (optional): strict `^\d{4}-\d{2}-\d{2}$` Gregorian date filter (`from <= completed_at[:10] <= to` in UTC). Empty string `""`, malformed date, or `from > to` -> `400 VALIDATION_ERROR`.
  - `download` (optional, default `"0"`): strictly `"0"` (inline) or `"1"` (`Content-Disposition: attachment; filename="todo-focus-report.md"`). Any other value -> `400 VALIDATION_ERROR`.
- **Markdown Body Format (Always `HTTP 200` for valid query, including `0` matches and `download=1`):**
  - Header: `# Отчёт по выполненным задачам`
  - Optional filter line (escaped) if `tag`/`from`/`to` supplied, e.g. `Фильтры: tag=work, с=2026-12-01, по=2026-12-08`
  - Sorted by `completed_at DESC, id DESC`, bullet list (`- ...`) for `>= 1` tasks:
    `- <escaped_title> | приоритет: <priority> | теги: <escaped_tags_or_dash> | фокус-сессии: <focus_sessions> | завершено: <YYYY-MM-DD>`
  - Empty state when `0` matches: `Выполненные задачи не найдены.`
  - Footer summary line: `Итого: <N> задач, <M> фокус-сессий` (`Итого: 0 задач, 0 фокус-сессий` when empty).
  - Escaping (`exporter.escape_markdown`): replace `\r\n`, `\r`, `\n` with `" "`, then backslash-escape `\`, `` ` ``, `*`, `_`, `[`, `]`, `<`, `>`, `#`, `|` in a single pass.
- **Responses:**
  - `200 OK`: `Content-Type: text/markdown; charset=utf-8` (+ `Content-Disposition: attachment; filename="todo-focus-report.md"` if `download=1`)
  - `400 Bad Request`: `Content-Type: application/json; charset=utf-8` (`ErrorEnvelope`)

### Static Routes (`GET /`, `GET /styles.css`, `GET /app.js`)
- **REQ / AC:** REQ-005 (`AC-005.1`, `AC-005.2`), NFR-001, NFR-002
- **Responses:**
  - `GET /` -> `200 OK` (`text/html; charset=utf-8`)
  - `GET /styles.css` -> `200 OK` (`text/css; charset=utf-8`)
  - `GET /app.js` -> `200 OK` (`application/javascript; charset=utf-8`)

---

## 6. Folder Structure

Module layout places product code under `projects/todo-focus/src/todo_focus/` and tests under `projects/todo-focus/tests/`, ensuring `uv run factory trace todo-focus --strict` scans `src/**` and `tests/**` cleanly while enabling parallel isolated git worktrees with non-overlapping `owns` globs.

```text
projects/todo-focus/
├── .sdd/
│   ├── 00-brief.md
│   ├── 01-spec.md
│   ├── 02-questions.md
│   ├── 03-design.md
│   ├── 04-tasks.yaml
│   └── openapi.yaml
├── pyproject.toml                 # T-101: pythonpath = ["src"], testpaths = ["tests"]
├── README.md                      # T-104: setup, run, API, pytest instructions
├── src/
│   └── todo_focus/
│       ├── __init__.py            # T-101: package metadata & exports
│       ├── domain.py              # T-101: pure validation, normalization, sorting, UTC helpers
│       ├── db.py                  # T-101: SQLite WAL + FK + BEGIN IMMEDIATE repository
│       ├── exporter.py            # T-102: Markdown report generator & backslash escaper
│       ├── api.py                 # T-102: HTTP router, handlers, error envelope, static serving
│       ├── __main__.py            # T-104: ThreadingHTTPServer CLI entrypoint
│       └── static/                # T-103: <= 100 KB total, zero CDN/framework
│           ├── index.html
│           ├── styles.css
│           └── app.js
└── tests/
    ├── conftest.py                # T-101: ensures src/ is on sys.path from repo root or project dir
    ├── test_domain_db.py          # T-101: REQ-001..004 domain + SQLite + 2k benchmark
    ├── test_api_export.py         # T-102: REST API + OpenAPI parity + Markdown export tests
    ├── test_ui_static.py          # T-103: static size <= 100 KB, zero CDN, XSS & timer checks
    └── test_e2e_http.py           # T-104: live ThreadingHTTPServer HTTP & E2E verification
```

### Parallel Worktree `owns` Assignment (`04-tasks.yaml` Blueprint)

| Task | Author | `deps` | `owns` (Strictly Disjoint) |
|---|---|---|---|
| `T-101` | `claude` | `[]` | `pyproject.toml`, `tests/conftest.py`, `src/todo_focus/__init__.py`, `src/todo_focus/domain.py`, `src/todo_focus/db.py`, `tests/test_domain_db.py` |
| `T-102` | `codex` | `[T-101]` | `src/todo_focus/api.py`, `src/todo_focus/exporter.py`, `tests/test_api_export.py` |
| `T-103` | `antigravity` | `[T-101]` | `src/todo_focus/static/**`, `tests/test_ui_static.py` |
| `T-104` | `claude` | `[T-102, T-103]` | `src/todo_focus/__main__.py`, `README.md`, `tests/test_e2e_http.py` |

---

## 7. Architecture Decision Records (ADRs)

### ADR-001: 100% Python `3.11+` Stdlib Backend (`http.server` + `sqlite3`) with Zero Third-Party Runtime Dependencies
- **Context:** `00-brief.md` and `NFR-002` mandate instant local setup and `0` third-party web frameworks or ORMs while achieving `< 50 ms` p95 response latency on `2,000` tasks (`NFR-001`).
- **Decision:** Implement the entire runtime server using Python `3.11+` standard library modules (`http.server.ThreadingHTTPServer`, `sqlite3`, `json`, `re`, `datetime`, `urllib.parse`, `pathlib`). Keep `pytest` and `pytest-cov` strictly as development/test tools via root `uv`.
- **Alternatives Considered:** FastAPI + Uvicorn + SQLAlchemy (violates `NFR-002` zero-framework rule and increases startup/packaging footprint), Node.js `http` server (brief prefers Python `3.11` stdlib).
- **Consequences:** Zero external runtime packages, instant cold start, predictable cross-platform behavior on Windows PowerShell and POSIX, and simple single-file HTTP routing (`api.py`).

### ADR-002: SQLite `WAL` + `PRAGMA foreign_keys = ON` + `BEGIN IMMEDIATE` Atomic Focus Sessions
- **Context:** `REQ-003` and `NFR-002` require persistent local storage, cascade cleanup of session history on task deletion, and race-free idempotent `POST /api/tasks/{id}/focus-sessions` handling (preventing double-increments from double-clicks or duplicate browser tabs sharing `localStorage`).
- **Decision:** Configure every SQLite connection with `PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`, and `isolation_level = None`. Wrap all multi-step mutations—especially focus session insertion + `tasks.focus_sessions` counter increment—in explicit `BEGIN IMMEDIATE ... COMMIT / ROLLBACK`, backed by `focus_sessions.client_session_id TEXT UNIQUE` and `ON DELETE CASCADE`.
- **Alternatives Considered:** Storing only an integer counter on `tasks` without `focus_sessions` history (cannot guarantee idempotency across retries/tabs per `AC-003.4`), default `DEFERRED` SQLite transactions (risks write lock upgrade deadlocks under concurrent requests).
- **Consequences:** Concurrent reads remain non-blocking under `WAL`, duplicate `client_session_id` replays deterministically return `200 OK` for the same task and `409 Conflict` for a different task, and deleting a task cascades cleanly.

### ADR-003: Strict `^\d{4}-\d{2}-\d{2}$` + Gregorian Calendar Date Validation and Explicit Tag Normalization
- **Context:** Python `3.11+` `datetime.date.fromisoformat()` accepts non-dashed basic ISO formats (`"20260228"`) and week dates (`"2026-W09-6"`), which `REQ-001` and `REQ-004` (`AC-001.3`, `AC-004.3`) require rejecting with `400`. Meanwhile, SQLite's built-in `LOWER()`/`LIKE` does not case-fold Cyrillic, and `REQ-002` requires exact `tag` matching (`?tag=work` excluding `"homework"`) alongside Cyrillic/Latin substring search (`?q=`).
- **Decision:** Validate every `deadline`, `from`, and `to` with BOTH regex `^\d{4}-\d{2}-\d{2}$` AND `datetime.strptime(val, "%Y-%m-%d").date()`. Normalize `tags` on write (`trim`, collapse internal spaces, reject `\r`/`\n`/`\t`/`\0`, drop empties, `.casefold()`, order-preserving deduplication, `<= 20` tags of `1..50` chars, allowing printable special chars `< > = ' "`). Filter `tag` and Cyrillic/Latin `q` in Python over indexed/ordered SQLite rows using `.casefold()`.
- **Alternatives Considered:** `date.fromisoformat()` alone (accepts `"20260228"`), SQL `LIKE '%work%'` (cannot distinguish `"work"` from `"homework"` and fails Cyrillic case folding).
- **Consequences:** Exact compliance with `AC-001.3`, `AC-001.4`, `AC-002.2`, and `AC-004.3`; filtering and sorting `2,000` rows in Python takes `< 10 ms`, leaving wide margin under the `50 ms` p95 budget (`NFR-001`).

### ADR-004: Zero-Framework Vanilla ESM UI (`<= 100 KB`) with `textContent` XSS Defense & Single `localStorage` Timer
- **Context:** `REQ-005` (`AC-005.1`, `AC-005.2`, `AC-005.3`) and `NFR-001`/`NFR-002` require a responsive (`360 px`–`1440 px`) UI under `100 KB` with zero external CDN requests, strict XSS immunity against `<script>`/`<img>` payloads in task titles/tags/Markdown preview, and single-timer persistence across `F5`.
- **Decision:** Ship three compact static files (`index.html`, `styles.css`, `app.js`) with zero build tools. Render all user-supplied strings (`title`, `tags`, Markdown preview text) exclusively via `document.createTextNode` / `element.textContent`. Persist active Pomodoro state (`task_id`, `client_session_id`, `status`, `remaining_sec`, `updated_at_ms`) in `localStorage` under a single key, automatically clearing it on `Reset`, task deletion, `done` transition, starting another task's timer, or `404`/`409` server responses.
- **Alternatives Considered:** `innerHTML` templating with ad-hoc regex sanitization (error-prone XSS surface), SPA framework + bundler (violates `NFR-002` and `<= 100 KB` budget).
- **Consequences:** Static footprint stays well below `100 KB` (typically `~20–35 KB`), zero third-party network calls, guaranteed immunity to HTML/DOM XSS payloads (`window.__xss === undefined`), and clean single-timer lifecycle.

### ADR-005: `src/` Package Layout for Traceability & Parallel Worktree Isolation
- **Context:** `factory/cli/traceability.py` scans `src/` and `tests/` when linking implementation files (`code_files`) and test files (`test_files`) to `REQ-xxx`/`AC-xxx.y`, while `T-102` and `T-103` must run concurrently in isolated git worktrees without touching shared files.
- **Decision:** Place the `todo_focus` package under `projects/todo-focus/src/todo_focus/`, configure `pythonpath = ["src"]` in `pyproject.toml` plus a fallback path setup in `tests/conftest.py`, and partition `T-101`..`T-104` across strictly disjoint file sets.
- **Alternatives Considered:** Placing `todo_focus/` directly at project root (would leave `src/` empty and omit `code_files` from `factory trace`).
- **Consequences:** Both `uv run pytest` (from project root or monorepo root) and `uv run factory trace todo-focus --strict` work seamlessly, and `T-102`/`T-103` execute in parallel with zero merge conflicts.

---

## 8. Test Strategy

All automated tests tag exact `REQ-xxx` and `AC-xxx.y` IDs in test names and/or docstrings so `uv run factory trace todo-focus --strict` builds complete end-to-end traceability and outputs `reports/junit.xml`.

- **Command & Coverage Target (`NFR-003`):**
  - Run from `projects/todo-focus/`:
    ```powershell
    uv run pytest --junitxml=reports/junit.xml --cov=todo_focus --cov-report=term-missing
    ```
  - Enforce `>= 85%` total coverage across `src/todo_focus/` and total runtime `<= 60 sec`.
- **Unit & Storage Tests (`tests/test_domain_db.py` — `T-101`):**
  - `REQ-001` (`AC-001.1`..`AC-001.4`): title bounds (`1..200`), priority enum, read-only field ignoring, `POST` rejecting `status != "active"`, `active -> done` UTC `completed_at`, preserving `completed_at` on `done` edits, `done -> active` clearing `completed_at` while keeping `focus_sessions` + history, tag normalization (`casefold`, space-collapse, dedup, printable `< > = ' "`, rejecting CSV/non-str/control chars/`> 20`/`> 50`), strict date validation (`"2026-02-30"`, `"2026-02-29"`, `"20260228"`, `"2026-W09-6"`, `"08.12.2026"`, `""`), past deadlines allowed, `ON DELETE CASCADE`.
  - `REQ-002` (`AC-002.1`..`AC-002.3`): UTC `overdue` boundaries (`deadline < today`, `== today`, `null`, `done`), exact `casefold` `tag` vs Cyrillic/Latin substring `q`, deterministic sorting, invalid `status -> 400`.
  - `REQ-003` (`AC-003.1`, `AC-003.3`, `AC-003.4`): `BEGIN IMMEDIATE` atomicity, `duration_sec` (`1..7200`, default `1500`, reject `bool`/non-`int`/`<=0`/`>7200`), `client_session_id` idempotent replay (`200` same task, `409` other task), `409` on `done` task, `404` on missing task.
  - `NFR-001` / `NFR-002`: WAL + `foreign_keys=ON` verification; `2,000`-task seed (up to `20` tags each) benchmark proving `< 50 ms` p95 filter/sort/export query latency.
- **API, OpenAPI Parity & Markdown Export Tests (`tests/test_api_export.py` — `T-102`):**
  - Parses `.sdd/openapi.yaml` (`OpenAPI 3.1.0`) and verifies endpoint/method/status/error-envelope parity against `api.py`.
  - Tests all `/api/*` endpoints including `ErrorEnvelope` (`code`, `message`, `fieldErrors`), malformed JSON (`400`), `204` delete, `201`/`200`/`409`/`404` focus sessions, and `GET /api/export/markdown`: `HTTP 200` empty state (`Выполненные задачи не найдены.`, `Итого: 0 задач, 0 фокус-сессий`, including `download=1`), `completed_at DESC, id DESC` sorting, `tag`/`from`/`to` UTC filtering, `from > to -> 400`, invalid `download -> 400`, `Content-Disposition: attachment`, and backslash escaping of `\`, `` ` ``, `*`, `_`, `[`, `]`, `<`, `>`, `#`, `|` + `\r`/`\n` replacement (`AC-004.1`..`AC-004.3`, `AC-005.2`).
- **Static UI, Bundle Size & XSS/Timer Structure Tests (`tests/test_ui_static.py` — `T-103`):**
  - Verifies total size of `src/todo_focus/static/**` is `<= 100 KB` (`NFR-001`), zero external CDN/HTTP links (`NFR-002`), `<input type="date">` has no `min=` attribute (`AC-005.1`), responsive CSS (`360px`–`1440px`, no horizontal overflow rules), safe `textContent`/`createTextNode` DOM rendering without unsafe `innerHTML` interpolation (`AC-005.2`), comma-split tag conversion, empty date -> `null`, single-timer `localStorage` + `client_session_id` + reset on `done`/delete/`404`/`409` (`AC-003.2`, `AC-005.3`).
- **End-to-End Live HTTP Server Tests (`tests/test_e2e_http.py` — `T-104`):**
  - Boots real `ThreadingHTTPServer` on `127.0.0.1:0` with a temporary SQLite WAL database, serving `/`, `/styles.css`, `/app.js` and executing full end-to-end API flows over real TCP sockets: CRUD lifecycle, `focus-sessions` idempotency, Markdown download + XSS payload escaping, and `2,000`-task HTTP `GET /api/tasks` & `GET /api/export/markdown` `< 50 ms` p95 latency verification (`NFR-001`).
