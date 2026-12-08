# Factory Farm — Spec-Driven Multi-Agent Software Factory

> **EN:** **Factory Farm** is an autonomous **Spec-Driven Development (SDD)** multi-agent software factory orchestrated via **Orca**. Three competing model families (**Claude**, **GPT/Codex**, and **Google Gemini**) collaborate across a deterministic **10-stage pipeline** (`Intake -> Spec -> Grill-me -> Design -> Design Review -> Decompose -> Implement -> Code Review -> QA -> SDD Audit -> Report`), with isolated git worktrees, code-enforced `owns` globs, non-human agent commits (`S2`), cross-vendor code review (`author_vendor != reviewer_vendor`), OpenAPI 3.1 contracts, real headless Playwright E2E, live + replayable Kanban observability, and two full live products (`coffee-memory` in TypeScript/Hono + `todo-focus` in zero-dependency Python 3.11 stdlib) built with **0 modifications to `factory/`** between runs (`S7`).
>
> **RU:** **Factory Farm** — автономная мультиагентная фабрика разработки ПО по методологии **Spec-Driven Development (SDD)** на базе оркестратора **Orca**. Три семейства моделей (**Claude**, **GPT/Codex**, **Google Gemini**) работают по детерминированному 10-стадийному пайплайну в изолированных git worktree с проверкой владения файлами (`owns`), нечеловеческими коммитами агентов (`S2`), обязательным кросс-вендорным ревью (`author != reviewer`), контрактами OpenAPI 3.1, реальным headless Chromium Playwright E2E, live-Канбан доской с режимом **▶ Replay Run** и двумя полноценными live-продуктами (**Coffee Memory MVP** и **Todo Focus MVP** без единой правки кода `factory/`, критерий `S7`).

---

## Pilot Results and Evidence

The [implementation review](docs/factory-review.md) records the evidence for S1–S7 at revision `6ad94bf`. The two pilots demonstrate reuse of the factory (S7). Todo Focus has agent-attributed Git history (S2). For Coffee Memory, the available Git history leaves S2 unverified. The repository includes saved Kanban snapshots, replay, and a recording script for S6.

### Product #1 — `Coffee Memory MVP` (`v0.1.0`) — Node 24 + TypeScript + Hono + `node:sqlite` + Playwright
Built end-to-end across **Stages 0–9** under live Orca Run **`run_7394c0c6281d`** (`35/35` Orca tasks `completed`) — see [Case Study](docs/CASE_STUDY.md), [OpenAPI 3.1 Contract](projects/coffee-memory/.sdd/openapi.yaml), and [Final Report](projects/coffee-memory/.sdd/reports/final-report.md):

| Metric | Verified Result | Source |
|---|---|---|
| **Requirements & ACs** | **`10/10` REQs** (`8/8 MUST`, `2/2 SHOULD`), **`36/36` ACs**, **`4/4` NFRs** | [`traceability.json`](projects/coffee-memory/.sdd/reports/traceability.json) |
| **Test Suite & Coverage** | **`73/73` Vitest** (`15` files, `94.54%` stmts / `94.46%` lines) + **`3/3` Chromium Playwright E2E** | [`test-report.md`](projects/coffee-memory/.sdd/reports/test-report.md) |
| **Performance (`NFR-001`)** | **`0.663 ms` p95 search** (`5,000` guests / `25,000` recipes+orders, target `< 150 ms`) | [`sdd-audit.md`](projects/coffee-memory/.sdd/reports/sdd-audit.md) |
| **Pre-Code Ambiguities & Reviews** | **`8` Grill-me questions** at `G1`; **`3` tasks rejected & fixed in R2 (`T-003`, `T-005`, `T-006`)** | [`02-questions.md`](projects/coffee-memory/.sdd/02-questions.md) |
| **SDD Compliance & Release** | **`Verdict: compliant`** (`0` gaps, `0` creep), annotated git tag **`v0.1.0`** | [`final-report.md`](projects/coffee-memory/.sdd/reports/final-report.md) |

### Product #2 — `Todo Focus MVP` (`todo-focus-v0.1.0`) — Python 3.11 Stdlib + SQLite WAL + Vanilla ESM (Live `S7` Proof)
Built end-to-end across **Stages 0–9** under live Orca Run **`run_fa5f8152412f`** (`14/14` Orca tasks `completed`) with **zero modifications to `factory/` during the pilot** (`git diff 17b076a..6ad94bf -- factory/`) and agent-attributed worktree commits (`S2`):

| Metric | Verified Result | Source |
|---|---|---|
| **Requirements & ACs** | **`5/5` REQs** (`4/4 MUST`, `1/1 SHOULD`), **`17/17` ACs**, **`3/3` NFRs** | [`traceability.json`](projects/todo-focus/.sdd/reports/traceability.json) |
| **Parallel Worktrees & Attribution (`S2`)** | **`4/4` isolated `task/todo-focus-T-10x` branches** (`T-102` + `T-103` parallel), `Factory Developer (<vendor>)` + `--no-ff` `Factory Integrator` merges | [`git log`](projects/todo-focus/.sdd/reports/sdd-audit.md) |
| **Test Suite & Coverage** | **`33/33` pytest passed** in `~12s` (`98.16%` coverage vs `>= 85%` target), `0` non-stdlib runtime imports | [`test-report.md`](projects/todo-focus/.sdd/reports/test-report.md) |
| **Performance & Bundle (`NFR-001`)** | `2,000`-task SQLite **`19.61–20.67 ms` p95** & HTTP **`28.75–31.85 ms` p95** (`< 50 ms`); static UI **`56,064 B` (`54.75 KB` <= `100 KB`)** | [`03-design.md`](projects/todo-focus/.sdd/03-design.md) |
| **Factory Core & Freeze (`S7`)** | **`71/71` Factory pytest** (`89%` coverage), **0 lines changed under `factory/`** during the entire second product run, tag **`todo-focus-v0.1.0`** | [`final-report.md`](projects/todo-focus/.sdd/reports/final-report.md) |

---

## 10-Stage SDD Pipeline

Every requirement in `01-spec.md` is linted (`REQ-xxx [MUST|SHOULD|COULD|WONT]`, testable `AC-xxx.y` Given/When/Then, measurable numeric `NFR-xxx`), challenged before coding in `Grill-me`, designed with explicit ADRs & OpenAPI 3.1.0 contracts, decomposed into non-overlapping `owns` globs, implemented in parallel git worktrees (`factory worktree create/commit`), cross-reviewed by a different vendor (`factory pick-reviewer` + review-gated `factory merge --no-ff`), tested end-to-end, and audited for drift.

```mermaid
flowchart LR
    B["0. Intake (00-brief.md)"] --> S["1. Spec (01-spec.md + lint spec)"]
    S --> G["2. Grill-me (02-questions.md)"]
    G -->|"Blockers open (max 3 loops)"| S
    G --> G1{{"Gate G1: Spec Approved"}}
    G1 --> D["3. Design (03-design.md + openapi.yaml)"]
    D --> DR["3a. Design Review (design-r1.md)"]
    DR -->|"Blocking findings (max 2 loops)"| D
    DR --> G2{{"Gate G2: Design Approved"}}
    G2 --> P["4. Decompose (04-tasks.yaml + lint tasks)"]
    P --> I["5. Implement (Parallel Worktrees + owns Enforcement)"]
    I --> R["6. Code Review (Cross-Vendor != Author + factory merge --no-ff)"]
    R -->|"changes_requested (max 3 loops)"| I
    R --> Q["7. QA (Integration + TCP E2E + Playwright -> testing)"]
    Q -->|"Bug cards (max 5 loops)"| I
    Q --> A["8. SDD Audit (trace --strict -> sdd_check -> done)"]
    A -->|"Gaps / Drift"| I
    A --> F["9. Report (final-report.md + HTML)"]
    F --> G3{{"Gate G3: Acceptance & Release Tag"}}
```

---

## Orca Multi-Agent Orchestration & Observability

`factory/pipeline.yaml` separates deterministic governance (`uv run factory ...`) from LLM reasoning (`factory/roles/*.md`), while **Orca** manages worker lifecycles (enforcing `max_parallel_workers: 4`, `--retry-of`, and logged `factory orca send|ask|reply|worker-read` messaging), reactive wakeups (`worker_done` / `ask` / gates — zero busy-loop polling), isolated worktree commits/merges (`factory worktree`, `factory merge`), automatic Kanban column tracking (`spec`, `testing`, `sdd_check`, `done`), live watch syncing (`factory board sync --watch`), and an interactive **▶ Replay Run** scrub timeline on the Kanban UI + [Demo Recording Script](docs/DEMO_VIDEO_SCRIPT.md) (**S6**).

```mermaid
flowchart TB
    Human(["Human / Client"]) <-->|"Brief, Gate G1/G2/G3"| Coord
    subgraph Orca["Orca Local Orchestration (run_7394c0c6281d & run_fa5f8152412f)"]
        Coord["Coordinator (claude, long-lived session)"]
        Coord -->|"worker-start --worktree current"| StageWorkers["Single-Worktree Roles (Analyst, Interrogator, Architect, Design Reviewer, Planner, QA, Auditor, Reporter)"]
        Coord -->|"factory worktree create (max_parallel_workers: 4)"| DevPool["Parallel Developers (claude / codex / antigravity)"]
        Coord -->|"pick-reviewer -> factory merge --no-ff"| RevPool["Cross-Vendor Reviewers (codex / antigravity / claude)"]
        StageWorkers & DevPool & RevPool -->|"worker_done, ask, reply"| Coord
    end
    Coord <-->|"Deterministic checks, lint, worktree/merge & transitions"| CLI["factory CLI (Python / Typer)"]
    CLI --> State[("projects/<slug>/.sdd/ (state.json, events.jsonl, artifacts)")]
    CLI -->|"sync --watch / export / serve SSE + Replay"| Board["Kanban Board UI (http://127.0.0.1:8765/)"]
```

---

## Cross-Vendor Role & Review Matrix

`factory/pipeline.yaml` enforces circular cross-vendor verification (`claude -> codex -> antigravity -> claude`) so no model reviews its own design or code:

| Stage / Role | Default Vendor (`Orca`) | Review / Verification Pairing | Primary Artifact |
|---|---|---|---|
| **0. Coordinator** | `claude` (Anthropic) | Orchestrates state machine, Orca DAG, `factory merge --no-ff` | `00-brief.md`, `state.json`, `events.jsonl` |
| **1. Analyst** | `claude` (Anthropic) | Challenged by `codex` Interrogator (Stage 2) | `01-spec.md` |
| **2. Interrogator (Grill-me)** | `codex` (OpenAI) | Blocks weak ACs pre-code (`Gate G1`) | `02-questions.md` |
| **3. Architect** | `claude` (Anthropic) | Reviewed by `antigravity` Design Reviewer (`3a`) | `03-design.md`, `openapi.yaml` |
| **3a. Design Reviewer** | `antigravity` (Google Gemini) | Validates NFRs, security, `owns` isolation (`Gate G2`) | `reviews/design-r1.md` |
| **4. Planner** | `antigravity` (Google Gemini) | Linted by `factory lint tasks` & synced to Orca DAG | `04-tasks.yaml` |
| **5. Developers (Parallel)** | Rotation: `claude` / `codex` / `antigravity` | Strict `owns` globs + child git worktrees + `Factory Developer` commits | `src/**`, `tests/**` |
| **6. Code Reviewers** | `claude -> codex -> antigravity -> claude` | Selected deterministically by `factory pick-reviewer` | `reviews/<task>-r<N>.md` |
| **7. QA Engineer** | `antigravity` (Google Gemini) | Unit, DB, API, TCP E2E & headless Playwright browser + coverage | `reports/test-report.md` |
| **8. SDD Auditor** | `codex` (OpenAI) | Semantic AC verification, `trace --strict`, drift check | `reports/sdd-audit.md` |
| **9. Reporter** | `claude` (Anthropic) | Metrics + Markdown/HTML delivery package (`Gate G3 --tag`) | `reports/final-report.md`, `.html` |

---

## Repository Structure

```text
Factory_farm/
├── AGENTS.md                        # Repository rules for Coordinator & multi-vendor workers
├── pyproject.toml                   # Python >= 3.11 package & pytest config for `factory` CLI
├── README.md                        # Portfolio overview (this file)
├── .github/workflows/ci.yml         # CI for factory CLI + coffee-memory (Vitest + Playwright) + todo-focus (pytest + strict trace)
├── docs/
│   ├── CASE_STUDY.md                # Freelance portfolio case study (EN + RU, both live products)
│   ├── DEMO_VIDEO_SCRIPT.md         # 4-minute 5-scene portfolio video recording script (EN + RU)
│   └── plan/                        # 10 architecture & process planning docs (01..10)
├── factory/
│   ├── pipeline.yaml                # Stages, loopbacks, gates (G1/G2/G3), budgets, vendor rotation
│   ├── roles/                       # Role playbooks (coordinator, analyst, interrogator, ... reporter)
│   ├── templates/                   # SDD artifact & worker-spec templates
│   ├── cli/                         # Deterministic Typer CLI (lint, trace, metrics, worktree, merge, orca, board)
│   ├── board/                       # Zero-build Kanban UI + SSE stream + ▶ Replay Run mode
│   └── tests/                       # pytest unit, worktree/merge, Orca wrapper & second-brief S7 tests
└── projects/
    ├── coffee-memory/               # Product #1 (`v0.1.0`): Node 24 + TypeScript + Hono + node:sqlite
    │   ├── .sdd/                    # Complete SDD trail + openapi.yaml (3.1.0) + board-snapshot.html
    │   ├── src/                     # Product code (config, domain, db, repositories, services, routes, public)
    │   ├── tests/                   # 73 Vitest tests + 3 real headless Chromium Playwright browser E2E specs
    │   ├── Dockerfile               # node:24-slim multi-stage build (zero C++ build tools)
    │   └── docker-compose.yml       # Persistent /app/data SQLite volume + /api/health healthcheck
    └── todo-focus/                  # Product #2 (`todo-focus-v0.1.0`): Python 3.11 stdlib + SQLite WAL + Vanilla ESM
        ├── .sdd/                    # Complete SDD trail + openapi.yaml (3.1.0) + board-snapshot.html
        ├── src/todo_focus/          # domain, db, exporter, api, __main__, static/ (<= 100 KB, zero CDN)
        └── tests/                   # 33 pytest tests (domain/DB, API/OpenAPI parity, static UI/Node ESM, live HTTP E2E)
```

---

## Quickstart

### 1. Launch Factory Farm (one command)

```powershell
uv sync --extra dev
uv run factory start
```

Opens http://127.0.0.1:8765/ — pick an existing product or create a new one, then the board loads (**Dev Flow** graph by default, toggle to Columns). Use `--no-remote` to default new projects to local git only, `--live` for Orca board sync, `--no-browser` to skip opening a tab.

### 2. Factory CLI & Tests (`Python >= 3.11` + `uv`)

```powershell
# Run factory unit, worktree/merge, Orca wrapper & S7 tests
uv run pytest factory/tests -v --cov=factory

# Verify SDD linters & strict traceability for both live products
uv run factory lint spec coffee-memory
uv run factory lint tasks coffee-memory
uv run factory trace coffee-memory --strict

uv run factory lint spec todo-focus
uv run factory lint tasks todo-focus
uv run factory trace todo-focus --strict

# Worktree, cross-vendor merge & Orca messaging wrappers
uv run factory worktree list todo-focus
uv run factory board sync todo-focus --watch --interval 2 --max-iterations 3
```

### 3. Board UI (Dev Flow graph), ▶ Replay Run & Standalone Snapshot

The board mirrors [`docs/plan/02-sdd-flow.md`](docs/plan/02-sdd-flow.md): stages, gates (G1 / G-UI / G2 / G3), UI branch, and loopbacks. **Dev Flow** places each card on its SDD stage node; **Columns** keeps the classic 10-column kanban. See [`docs/plan/05-kanban-board.md`](docs/plan/05-kanban-board.md).

```powershell
# Prefer: uv run factory start  (hub → open project)
# Or serve one project directly:
uv run factory board serve coffee-memory
uv run factory board serve todo-focus --port 8766

# Export self-contained single-file HTML snapshots (.sdd/board-snapshot.html)
uv run factory board export coffee-memory
uv run factory board export todo-focus
```

### 4. Product #1: Coffee Memory (`v0.1.0`, `Node.js 24+`)

```powershell
cd projects/coffee-memory
npm ci
npm run typecheck
npm run test:ci           # 73/73 Vitest tests across 15 files + V8 coverage
npm run test:playwright   # 3/3 headless Chromium browser E2E specs
npm run dev               # http://localhost:3000/ (demo PINs: Barista 1234, Admin 9999)
```

### 5. Product #2: Todo Focus (`todo-focus-v0.1.0`, `Python >= 3.11` Stdlib)

```powershell
# Run all 33 pytest tests with coverage >= 85%
uv run pytest -c projects/todo-focus/pyproject.toml projects/todo-focus/tests -v --cov=todo_focus

# Launch Todo Focus local web server (SQLite WAL + 25m Pomodoro + escaped Markdown export)
uv run python -m todo_focus --host 127.0.0.1 --port 8000 --db todo_focus.db
```
