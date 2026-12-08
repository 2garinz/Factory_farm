# Todo Focus MVP

Lightweight local task manager, fixed `25`-minute (`1500 sec`) Pomodoro focus session tracker, and injection-safe Markdown client report exporter built under Spec-Driven Development (`REQ-001`..`REQ-005`, `NFR-001`..`NFR-003`).

## Overview & SDD Traceability

- **REQ-001 — Task CRUD & Status Lifecycle:** Manage tasks (`title` `1..200` chars, `priority` `high`/`medium`/`low`, normalized `tags: list[str]` up to `20` unique items of `1..50` chars, optional Gregorian `YYYY-MM-DD` `deadline` including past dates, `status` `active`/`done`). `POST /api/tasks` creates `active` tasks only; read-only fields (`id`, `focus_sessions`, `created_at`, `updated_at`, `completed_at`) are ignored; edits while `done` preserve `completed_at`; `done -> active` clears `completed_at` while keeping `focus_sessions` and session history; `DELETE` cascades to `focus_sessions`.
- **REQ-002 — Filtering & Search:** Combine `status` (`all`, `active`, `done`, `overdue` relative to current UTC date), exact `casefold` `tag` matching, and `casefold` substring search `q` (Cyrillic & Latin across `title` and `tags`) with logical `AND` and deterministic sorting (`status ASC`, priority `high -> medium -> low`, `deadline ASC NULLS LAST`, `created_at DESC`, `id DESC`).
- **REQ-003 — 25-Minute Pomodoro Timer & Atomic Focus Sessions:** Single active `1500 sec` timer persisted in `localStorage` with UUID `client_session_id` and auto-reset on reset, completion, `done` transition, deletion, or `404`/`409`. Server records completed sessions (`1..7200 sec`, default `1500`) inside SQLite `BEGIN IMMEDIATE` transactions with `client_session_id` idempotency (`201` created, `200` same-task replay, `409` conflict on other task or `done` task).
- **REQ-004 — Client Markdown Report Export:** `GET /api/export/markdown` exports `done` tasks ordered by `completed_at DESC, id DESC` as a bullet list (`text/markdown; charset=utf-8`), supports `tag`/`from`/`to` UTC filters and `download=0|1` (`Content-Disposition: attachment; filename="todo-focus-report.md"`), always returns `HTTP 200` on valid queries with `0` matches (`Выполненные задачи не найдены.` / `Итого: 0 задач, 0 фокус-сессий`), replaces `\r`/`\n` with spaces, and backslash-escapes `\`, `` ` ``, `*`, `_`, `[`, `]`, `<`, `>`, `#`, `|`.
- **REQ-005 — Zero-Framework Responsive UI & XSS Defense:** Responsive `360 px`–`1440 px` single-page UI (`textContent`/`createTextNode` DOM rendering, comma-split tags to `list[str]`, `<input type="date">` without `min=`, API error banner preserving filter state).

### Architecture & Non-Functional Guarantees

- **Zero Third-Party Runtime Dependencies (`NFR-002`):** Backend uses Python `3.11+` standard library only (`http.server.ThreadingHTTPServer`, `sqlite3`, `json`, `re`, `datetime`, `urllib.parse`, `pathlib`, `argparse`).
- **SQLite Persistence (`NFR-002`):** Configured per connection with `PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `PRAGMA synchronous = NORMAL`, `PRAGMA busy_timeout = 5000`, `100%` parameterized SQL (`?`), and `BEGIN IMMEDIATE` write transactions.
- **Static Bundle Budget (`NFR-001`, `NFR-002`):** Vanilla HTML5 + CSS3 + native ES Modules (`src/todo_focus/static/index.html`, `styles.css`, `app.js`) with `0` external CDN requests and total asset size `<= 100 KB`.
- **Performance & Test Quality (`NFR-001`, `NFR-003`):** `< 50 ms` p95 latency on `2,000` tasks (up to `20` tags each) and `>= 85%` pytest coverage in `<= 60 sec`.

## Quickstart

Run from `projects/todo-focus/`:

```powershell
uv run python -m todo_focus --host 127.0.0.1 --port 8000 --db todo_focus.db
```

If running directly against the `src/` layout without installing the package into the active environment, include `src` on `PYTHONPATH`:

```powershell
$env:PYTHONPATH = "src"
uv run python -m todo_focus --host 127.0.0.1 --port 8000 --db todo_focus.db
```

Open `http://127.0.0.1:8000/` in your browser.

### CLI Flags & Environment Variables

| Flag | Environment Variable | Default | Description |
|---|---|---|---|
| `--host` | `TODO_FOCUS_HOST` | `127.0.0.1` | Bind host address |
| `--port` | `TODO_FOCUS_PORT` | `8000` | TCP port (`0..65535`; `0` binds an ephemeral port) |
| `--db` | `TODO_FOCUS_DB` | `todo_focus.db` | SQLite WAL database file path |

## REST API & Static Endpoints

All `4xx`/`5xx` API errors return `application/json; charset=utf-8` with the uniform envelope `{"error": {"code": "...", "message": "...", "fieldErrors": {...}}}`.

| Method & Path | Query / Body | Responses | Purpose |
|---|---|---|---|
| `GET /` | — | `200` (`text/html; charset=utf-8`) | Responsive Vanilla ESM UI (`REQ-005`) |
| `GET /styles.css` | — | `200` (`text/css; charset=utf-8`) | Responsive stylesheet (`REQ-005`) |
| `GET /app.js` | — | `200` (`application/javascript; charset=utf-8`) | Client ES module (`REQ-003`, `REQ-005`) |
| `GET /api/health` | — | `200` (`{"ok": true, "db": "connected", "tasks_count": N}`) | Health & SQLite connectivity probe (`NFR-001`, `NFR-002`) |
| `GET /api/tasks` | `?status=all\|active\|done\|overdue&tag=...&q=...` | `200` (`{"items": [...], "total": N}`), `400` | Filter & deterministically sort tasks (`REQ-002`) |
| `POST /api/tasks` | JSON `{title, priority?, tags?, deadline?, status?}` | `201` (`{"task": ...}`), `400` | Create `active` task (`REQ-001`) |
| `GET /api/tasks/{id}` | — | `200` (`{"task": ...}`), `404` | Fetch single task (`REQ-001`) |
| `PATCH /api/tasks/{id}` | Partial JSON `{title?, priority?, tags?, deadline?, status?}` | `200` (`{"task": ...}`), `400`, `404` | Update fields / toggle `active`/`done` (`REQ-001`) |
| `DELETE /api/tasks/{id}` | — | `204`, `404` | Delete task & cascade `focus_sessions` (`REQ-001`, `REQ-003`) |
| `POST /api/tasks/{id}/focus-sessions` | JSON `{duration_sec?, client_session_id?}` | `201`, `200` (idempotent), `400`, `404`, `409` | Atomically record completed focus session (`REQ-003`) |
| `GET /api/export/markdown` | `?tag=...&from=YYYY-MM-DD&to=YYYY-MM-DD&download=0\|1` | `200` (`text/markdown; charset=utf-8`), `400` | Escaped Markdown report of `done` tasks (`REQ-004`, `AC-005.2`) |

## Testing & Coverage

Run the full test suite with coverage from `projects/todo-focus/` (`NFR-003`):

```powershell
uv run pytest -c pyproject.toml tests -v --cov=todo_focus
```

Or run from the repository root pointing at the project configuration:

```powershell
uv run pytest -c projects/todo-focus/pyproject.toml projects/todo-focus/tests -v --cov=todo_focus --cov-report=term-missing
```

## Project Layout & SDD Artifacts

- **Spec:** [`.sdd/01-spec.md`](.sdd/01-spec.md)
- **Design:** [`.sdd/03-design.md`](.sdd/03-design.md)
- **OpenAPI 3.1 Contract:** [`.sdd/openapi.yaml`](.sdd/openapi.yaml)
- **Task Plan:** [`.sdd/04-tasks.yaml`](.sdd/04-tasks.yaml)

```text
projects/todo-focus/
├── pyproject.toml
├── README.md
├── src/todo_focus/
│   ├── __init__.py
│   ├── __main__.py
│   ├── api.py
│   ├── db.py
│   ├── domain.py
│   ├── exporter.py
│   └── static/
│       ├── index.html
│       ├── styles.css
│       └── app.js
└── tests/
    ├── conftest.py
    ├── test_domain_db.py
    ├── test_api_export.py
    ├── test_ui_static.py
    └── test_e2e_http.py
```
