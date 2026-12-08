# Factory Farm — Spec-Driven Multi-Agent Software Factory

> **EN:** **Factory Farm** is an autonomous **Spec-Driven Development (SDD)** multi-agent software factory orchestrated via **Orca**. Instead of ad-hoc single-LLM vibe-coding, three competing model families (**Claude**, **GPT/Codex**, and **Google Gemini**) collaborate across a deterministic **10-stage pipeline** (`Intake -> Spec -> Grill-me -> Design -> Design Review -> Decompose -> Implement -> Code Review -> QA -> SDD Audit -> Report`), with isolated git worktrees, strict file-ownership globs, cross-vendor code review (`author_vendor != reviewer_vendor`), automated traceability, and a live Kanban observability board.
>
> **RU:** **Factory Farm** — автономная мультиагентная фабрика разработки ПО по методологии **Spec-Driven Development (SDD)** на базе оркестратора **Orca**. Вместо хаотичной генерации кода одним промптом три модели разных вендоров (**Claude**, **GPT/Codex**, **Google Gemini**) работают по детерминированному 10-стадийному пайплайну с изоляцией git worktree, строгим кросс-модельным ревью (`author != reviewer`), проверкой трассируемости `REQ -> AC -> Task -> Test` и live Канбан-доской.

---

## Verified Pilot Results: `Coffee Memory MVP`

Built end-to-end across **Stages 0–9** under live Orca Run **`run_7394c0c6281d`** (`autonomy: autonomous`) — see full [Case Study](docs/CASE_STUDY.md) and [Final Report](projects/coffee-memory/.sdd/reports/final-report.md):

| Metric | Verified Result | Source |
|---|---|---|
| **Requirements & ACs** | **`10/10` REQs** (`8/8 MUST`, `2/2 SHOULD`), **`36/36` ACs**, **`4/4` NFRs** | [`traceability.json`](projects/coffee-memory/.sdd/reports/traceability.json), [`01-spec.md`](projects/coffee-memory/.sdd/01-spec.md) |
| **Kanban Execution** | **`12/12` cards** (`4` epics, `8` tasks), **`23/23` subtasks** done | `uv run factory metrics coffee-memory --json` |
| **Test Suite & Coverage** | **`70/70` tests passed** (`14/14` files, `0` failed); **`94.54%` stmts / `94.46%` lines** | [`test-report.md`](projects/coffee-memory/.sdd/reports/test-report.md) |
| **Performance (`NFR-001`)** | **`0.663 ms` p95 search** (`5,000` guests / `25,000` recipes+orders, target `< 150 ms`) | [`sdd-audit.md`](projects/coffee-memory/.sdd/reports/sdd-audit.md) |
| **Pre-Code Ambiguities Caught** | **`8` Grill-me questions** (`5` blocker, `2` important, `1` nice-to-have) resolved at `G1` | [`02-questions.md`](projects/coffee-memory/.sdd/02-questions.md) |
| **Cross-Vendor Review Catches** | **`3` tasks returned (`T-003`, `T-005`, `T-006`)** with real blocking auth/PII/UI fixes in R2 | `projects/coffee-memory/.sdd/reviews/` |
| **SDD Compliance & Cost** | **`Verdict: compliant`** (`0` gaps, `0` QA bugs, `0` scope creep), **`$0.00`** incremental spend | [`sdd-audit.md`](projects/coffee-memory/.sdd/reports/sdd-audit.md) |
| **Factory Self-Test Suite** | **`54/54` Python tests passed** (incl. second-brief E2E `smart-bookmark-vault`) | [`test_second_brief_s7.py`](factory/tests/test_second_brief_s7.py) |

---

## 10-Stage SDD Pipeline

Every requirement in `01-spec.md` is linted (`REQ-xxx [MUST|SHOULD|COULD|WONT]`, testable `AC-xxx.y` Given/When/Then, measurable numeric `NFR-xxx`), challenged before coding in `Grill-me`, designed with explicit ADRs, decomposed into non-overlapping `owns` globs, implemented in parallel git worktrees, cross-reviewed by a different vendor, tested end-to-end, and audited for drift.

```mermaid
flowchart LR
    B["0. Intake (00-brief.md)"] --> S["1. Spec (01-spec.md + lint spec)"]
    S --> G["2. Grill-me (02-questions.md)"]
    G -->|"Blockers open (max 3 loops)"| S
    G --> G1{{"Gate G1: Spec Approved"}}
    G1 --> D["3. Design (03-design.md)"]
    D --> DR["3a. Design Review (design-r1.md)"]
    DR -->|"Blocking findings (max 2 loops)"| D
    DR --> G2{{"Gate G2: Design Approved"}}
    G2 --> P["4. Decompose (04-tasks.yaml + lint tasks)"]
    P --> I["5. Implement (Parallel Worktrees + TDD)"]
    I --> R["6. Code Review (Cross-Vendor != Author)"]
    R -->|"changes_requested (max 3 loops)"| I
    R --> Q["7. QA (Integration + Real TCP E2E)"]
    Q -->|"Bug cards (max 5 loops)"| I
    Q --> A["8. SDD Audit (trace --strict + Drift Check)"]
    A -->|"Gaps / Drift"| I
    A --> F["9. Report (final-report.md + HTML)"]
    F --> G3{{"Gate G3: Acceptance & Release v0.1.0"}}
```

---

## Orca Multi-Agent Orchestration & Observability

`factory/pipeline.yaml` separates deterministic governance (`uv run factory ...`) from LLM reasoning (`factory/roles/*.md`), while **Orca** manages worker lifecycles, reactive wakeups (`worker_done` / `ask` / gates — zero busy-loop polling), and child git worktrees (`--worktree new-child --name task-<id>`).

```mermaid
flowchart TB
    Human(["Human / Client"]) <-->|"Brief, Gate G1/G2/G3"| Coord
    subgraph Orca["Orca Local Orchestration (run_7394c0c6281d)"]
        Coord["Coordinator (claude, long-lived session)"]
        Coord -->|"worker-start --worktree current"| StageWorkers["Single-Worktree Roles (Analyst, Interrogator, Architect, Design Reviewer, Planner, QA, Auditor, Reporter)"]
        Coord -->|"worker-start --worktree new-child"| DevPool["Parallel Developers (claude / codex / antigravity)"]
        Coord -->|"pick-reviewer (vendor != author)"| RevPool["Cross-Vendor Reviewers (codex / antigravity / claude)"]
        StageWorkers & DevPool & RevPool -->|"worker_done, ask"| Coord
    end
    Coord <-->|"Deterministic checks & transitions"| CLI["factory CLI (Python / Typer)"]
    CLI --> State[("projects/<slug>/.sdd/ (state.json, events.jsonl, artifacts)")]
    CLI -->|"sync / export / serve SSE"| Board["Kanban Board UI (http://127.0.0.1:8765/)"]
```

---

## Cross-Vendor Role & Review Matrix

`factory/pipeline.yaml` enforces circular cross-vendor verification (`claude -> codex -> antigravity -> claude`) so no model reviews its own design or code:

| Stage / Role | Default Vendor (`Orca`) | Review / Verification Pairing | Primary Artifact |
|---|---|---|---|
| **0. Coordinator** | `claude` (Anthropic) | Orchestrates state machine, Orca DAG, merges | `00-brief.md`, `state.json`, `events.jsonl` |
| **1. Analyst** | `claude` (Anthropic) | Challenged by `codex` Interrogator (Stage 2) | `01-spec.md` |
| **2. Interrogator (Grill-me)** | `codex` (OpenAI) | Blocks weak ACs pre-code (`Gate G1`) | `02-questions.md` |
| **3. Architect** | `claude` (Anthropic) | Reviewed by `antigravity` Design Reviewer (`3a`) | `03-design.md` |
| **3a. Design Reviewer** | `antigravity` (Google Gemini) | Validates NFRs, security, `owns` isolation (`Gate G2`) | `reviews/design-r1.md` |
| **4. Planner** | `antigravity` (Google Gemini) | Linted by `factory lint tasks` & synced to Orca DAG | `04-tasks.yaml` |
| **5. Developers (Parallel)** | Rotation: `claude` / `codex` / `antigravity` | Strict `owns` globs + child git worktrees | `src/**`, `tests/**` |
| **6. Code Reviewers** | `claude -> codex -> antigravity -> claude` | Selected deterministically by `factory pick-reviewer` | `reviews/<task>-r<N>.md` |
| **7. QA Engineer** | `antigravity` (Google Gemini) | Unit, DB, API, UI & real TCP E2E + coverage | `reports/test-report.md` |
| **8. SDD Auditor** | `codex` (OpenAI) | Semantic AC verification, `trace --strict`, drift check | `reports/sdd-audit.md` |
| **9. Reporter** | `claude` (Anthropic) | Metrics + Markdown/HTML delivery package (`Gate G3`) | `reports/final-report.md`, `.html` |

---

## Repository Structure

```text
Factory_farm/
├── AGENTS.md                        # Repository rules for Coordinator & multi-vendor workers
├── pyproject.toml                   # Python >= 3.11 package & pytest config for `factory` CLI
├── README.md                        # Portfolio overview (this file)
├── .github/workflows/ci.yml         # CI for factory CLI tests/linters + coffee-memory Node 24 suite
├── docs/
│   ├── CASE_STUDY.md                # 1-page freelance portfolio case study (EN + RU summary)
│   └── plan/                        # 10 architecture & process planning docs (01..10)
├── factory/
│   ├── pipeline.yaml                # Stages, loopbacks, gates (G1/G2/G3), budgets, vendor rotation
│   ├── roles/                       # Role playbooks (coordinator, analyst, interrogator, ... reporter)
│   ├── templates/                   # SDD artifact & worker-spec templates
│   ├── cli/                         # Deterministic Typer CLI (lint, trace, metrics, board, orca sync)
│   ├── board/                       # Zero-build Kanban UI (index.html, styles.css, app.js)
│   └── tests/                       # 54 pytest unit & E2E factory tests (incl. test_second_brief_s7.py)
└── projects/
    └── coffee-memory/               # Pilot product built by the factory (Node 24 + TypeScript + Hono)
        ├── .sdd/                    # Complete SDD trail (00-brief..final-report, reviews/, board.json)
        ├── src/                     # Product code (config, domain, db, repositories, services, routes, public)
        ├── tests/                   # 70 Vitest tests (unit, db/benchmark, api, ui jsdom, real TCP e2e)
        ├── Dockerfile               # node:24-slim multi-stage build (zero C++ build tools)
        └── docker-compose.yml       # Persistent /app/data SQLite volume + /api/health healthcheck
```

---

## Quickstart

### 1. Factory CLI & Tests (`Python >= 3.11` + `uv`)

```powershell
# Install Factory Farm CLI and dev dependencies
uv sync --extra dev

# Run all 54 factory unit + second-brief E2E tests
uv run pytest factory/tests -v

# Explore deterministic CLI commands
uv run factory --help
uv run factory lint spec coffee-memory
uv run factory lint tasks coffee-memory
uv run factory trace coffee-memory --strict
uv run factory metrics coffee-memory --json

# Initialize a new SDD project under projects/ and start via Orca
uv run factory init my-app --title "My App MVP" --autonomy gated
```

### 2. Kanban Board & Standalone Snapshot

```powershell
# Synchronize state.json, events.jsonl, and traceability into .sdd/board.json
uv run factory board sync coffee-memory

# Export a self-contained single-file HTML snapshot (.sdd/board-snapshot.html)
uv run factory board export coffee-memory

# Serve live local Kanban UI with SSE updates & sandboxed artifact viewer
uv run factory board serve coffee-memory
# Open http://127.0.0.1:8765/
```

### 3. Coffee Memory Pilot MVP (`Node.js 24+`)

```powershell
cd projects/coffee-memory
npm install
npm run typecheck
npm test        # runs 70 Vitest tests across 14 files with V8 coverage
npm run dev     # starts http://localhost:3000/ (demo PINs: Barista 1234, Admin 9999)
```

Or launch via Docker Compose (`projects/coffee-memory/`):

```powershell
cd projects/coffee-memory
docker compose up --build
```
