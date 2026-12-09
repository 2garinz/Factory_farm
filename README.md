# Factory Farm — Spec-Driven Multi-Agent Software Factory

> **EN:** **Factory Farm** is an autonomous **Spec-Driven Development (SDD)** multi-agent software factory orchestrated via **Orca**. Four agent families (**Claude**, **GPT/Codex**, **Google Gemini / Antigravity**, and **Cursor**) collaborate across a deterministic SDD pipeline (`Intake → Spec → Grill-me → [optional UI / G-UI] → Design → Design Review → Decompose → Implement → Code Review → QA → SDD Audit → Report`), with per-product git repos, isolated task worktrees, code-enforced `owns` globs, cross-vendor review (`author_vendor != reviewer_vendor`), checklist-first functional QA (manual UI / lean e2e; units stay with Developers), live **Dev Flow** observability, and one-command launch via `factory start`.
>
> **RU:** **Factory Farm** — автономная мультиагентная фабрика ПО по **SDD** на **Orca**. Четыре семейства агентов (**Claude**, **GPT/Codex**, **Gemini / Antigravity**, **Cursor**) идут по пайплайну с отдельным git-репо на продукт, worktree на задачу, проверкой `owns`, кросс-вендорным ревью, QA с чеклистом по функциональности (UI/e2e; юниты — у Developer), доской **Dev Flow** и запуском одной командой `factory start`.

---

## Pilot Results and Evidence

The [implementation review](docs/factory-review.md) records evidence for S1–S7. Two pilots demonstrate factory reuse (**S7**): **Coffee Memory** (TypeScript/Hono) and **Todo Focus** (Python stdlib). Product folders live under local `projects/<slug>/` (each its own GitHub-backed repo; `projects/` is gitignored in this factory repo). See [Case Study](docs/CASE_STUDY.md) and [Demo Script](docs/DEMO_VIDEO_SCRIPT.md).

| Pilot | Stack | Highlights |
|---|---|---|
| **Coffee Memory** `v0.1.0` | Node 24 + TS + Hono + `node:sqlite` + Playwright | Full Stages 0–9, OpenAPI 3.1, Vitest + Chromium E2E, Gate G3 release tag |
| **Todo Focus** `todo-focus-v0.1.0` | Python 3.11 stdlib + SQLite WAL | Second-brief **S7** (no `factory/` edits during pilot), agent-attributed worktree commits (**S2**) |

---

## SDD Pipeline

Every requirement in `01-spec.md` is linted (`REQ-xxx` + MoSCoW, testable `AC-xxx.y`, measurable `NFR-xxx`), challenged in Grill-me, optionally routed through **UI Designer + Gate G-UI**, designed with ADRs, decomposed into non-overlapping `owns`, implemented on `task/…` branches in child worktrees, cross-reviewed, merged with `factory merge` (git `--no-ff` under the hood), then QA’d checklist-first and audited with `factory trace`.

```mermaid
flowchart LR
    B["0. Intake"] --> S["1. Spec"]
    S --> G["2. Grill-me"]
    G -->|"blockers"| S
    G --> G1{{"G1 Spec"}}
    G1 -->|"UI changes"| UI["2a UI + G-UI"]
    G1 -->|"no UI"| D["3. Design"]
    UI --> D
    D --> DR["3a Design Review"]
    DR -->|"findings"| D
    DR --> G2{{"G2 Design"}}
    G2 --> P["4. Decompose"]
    P --> I["5. Implement worktrees"]
    I --> R["6. Cross-vendor Review"]
    R -->|"CR"| I
    R --> Q["7. QA checklist → smoke+neg e2e"]
    Q -->|"bugs"| I
    Q --> A["8. SDD Audit"]
    A -->|"gaps"| I
    A -->|"spec-change"| S
    A --> F["9. Report"]
    F --> G3{{"G3 Release"}}
```

Full process: [`docs/plan/02-sdd-flow.md`](docs/plan/02-sdd-flow.md) · Board UX: [`docs/plan/05-kanban-board.md`](docs/plan/05-kanban-board.md) · QA quality: [`docs/plan/07-quality-and-verification.md`](docs/plan/07-quality-and-verification.md)

---

## Orca Orchestration & Board

`factory/pipeline.yaml` separates deterministic CLI governance (`uv run factory …`) from role playbooks (`factory/roles/*.md`). Orca runs workers with reactive wakeups (`worker_done` / `ask` / gates — no poll loops), `max_parallel_workers: 4`, and logged messaging.

```mermaid
flowchart TB
    Human(["Human"]) <-->|"Brief, G1 / G-UI / G2 / G3"| Coord
    subgraph Orca["Orca local orchestration"]
        Coord["Coordinator (claude or cursor)"]
        Coord -->|"--worktree current"| Stage["Analyst / Grill-me / Architect / Planner / QA / Auditor / …"]
        Coord -->|"--worktree new-child"| Dev["Developers: claude / codex / antigravity / cursor"]
        Coord -->|"pick-reviewer → merge"| Rev["Cross-vendor reviewers"]
    end
    Coord <--> CLI["factory CLI"]
    CLI --> State[("projects/slug/.sdd/")]
    CLI -->|"factory start / board serve"| Board["Dev Flow board :8765"]
```

**Board (`factory start` → http://127.0.0.1:8765/):**
- **Dev Flow** — 4 phases (Spec → UI? → Design → Build); click a phase to drill into stages; tasks show stage badges
- **Columns** — classic 10-column kanban
- **SDD Pipeline** — detailed stage/gate graph
- **▶ Replay Run** — scrub `events.jsonl`

---

## Cross-Vendor Roles

Circular review map: `claude → codex → antigravity → cursor → claude`.

| Stage / Role | Default agent | Primary artifacts |
|---|---|---|
| **Coordinator** | `claude` (override to `cursor` OK) | `00-brief.md`, `state.json`, `events.jsonl` |
| **Analyst** | `claude` | `01-spec.md` |
| **Interrogator** | `codex` | `02-questions.md` → **G1** |
| **UI Designer** (optional) | `codex` | `.sdd/ui/rN/` → **G-UI** |
| **Architect** | `claude` | `03-design.md`, OpenAPI |
| **Design Reviewer** | `antigravity` | `reviews/design-r*.md` → **G2** |
| **Planner** | `antigravity` | `04-tasks.yaml` |
| **Developer** | rotation of 4 vendors | `src/**`, unit tests on `task/…` |
| **Code Reviewer** | ≠ author via `pick-reviewer` | `reviews/T-*-rN.md` then `factory merge` |
| **QA** | `antigravity` | Checklist-first **functionality**: manual UI and/or lean e2e (smoke + 2–3 negatives); not per-function units |
| **Auditor** | `codex` | `sdd-audit.md` (functional checklist evidence + `factory trace`) |
| **Reporter** | `claude` | `final-report.md` → **G3** |

**Tests:** Developer owns **unit/component** tests under `projects/<slug>/tests/`. QA verifies **features** via UI (manual/e2e) or black-box feature scenarios — never replaces unit coverage.

---

## Repository Structure

```text
Factory_farm/                    # this repo (factory only)
├── AGENTS.md
├── pyproject.toml
├── docs/plan/                   # process docs 01–11
├── factory/
│   ├── pipeline.yaml            # stages, gates, vendors, budgets
│   ├── roles/                   # playbooks (incl. qa checklist-first)
│   ├── templates/               # incl. qa-checklist.md, test-report.md
│   ├── cli/                     # Typer CLI + launcher (factory start)
│   ├── board/                   # Dev Flow UI + hub.html
│   └── tests/
└── projects/                    # gitignored — each slug is its own product git repo
    └── <slug>/
        ├── .sdd/                # brief → report + reports/qa-checklist.md
        ├── src/
        └── tests/               # unit / integration / e2e
```

---

## Quickstart

### 1. Launch (hub + board)

```powershell
uv sync --extra dev
uv run factory start
```

Opens http://127.0.0.1:8765/ — create or open a product, then use **Dev Flow**.  
Flags: `--no-remote` (local git only), `--live` (Orca board sync), `--no-browser`.

### 2. Create a product + start Coordinator

```powershell
uv run factory init my-app --no-remote
orca orchestration run-create --environment local --json --objective "my-app MVP via SDD"
```

`--objective` is only the Orca run label — the project name is the slug (`my-app` → `projects/my-app`).  
Start the Coordinator session as **`claude` or `cursor`**, point it at `AGENTS.md` + `factory/roles/coordinator.md`, and paste the client brief.

Implement workers use `--worktree new-child` (never commit product code straight to `main`); merge only via `factory merge` after cross-vendor approve.

### 3. Factory tests & linters

```powershell
uv run pytest factory/tests -v --cov=factory
uv run factory lint spec <slug>
uv run factory lint tasks <slug>
uv run factory trace <slug> --strict
```

### 4. Board without hub

```powershell
uv run factory board serve <slug>
uv run factory board export <slug>
```

---

## Docs

| Doc | Topic |
|---|---|
| [docs/plan/02-sdd-flow.md](docs/plan/02-sdd-flow.md) | Full stage graph + QA checklist rules |
| [docs/plan/05-kanban-board.md](docs/plan/05-kanban-board.md) | Dev Flow / Columns / Pipeline UI |
| [docs/plan/07-quality-and-verification.md](docs/plan/07-quality-and-verification.md) | Lint, review, QA, audit |
| [docs/plan/11-ui-approval.md](docs/plan/11-ui-approval.md) | UI Designer + G-UI |
| [docs/factory-review.md](docs/factory-review.md) | Implementation review vs plan |
| [docs/CASE_STUDY.md](docs/CASE_STUDY.md) | Portfolio write-up |
| [docs/DEMO_VIDEO_SCRIPT.md](docs/DEMO_VIDEO_SCRIPT.md) | Demo recording script |
