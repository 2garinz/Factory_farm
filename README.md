# Factory Farm — Spec-Driven Multi-Agent Software Factory

> **EN:** **Factory Farm** is an autonomous **Spec-Driven Development (SDD)** multi-agent software factory orchestrated via **Orca**. Four agent families (**Claude**, **GPT/Codex**, **Google Gemini / Antigravity**, and **Cursor**) collaborate across a deterministic SDD pipeline (`Intake → Spec → Grill-me → [optional UI / G-UI] → Design → Design Review → Decompose → Implement → Code Review → QA → SDD Audit → Report`), with per-product git repos, isolated task worktrees, code-enforced `owns` globs, cross-vendor review (`author_vendor != reviewer_vendor`), checklist-first functional QA (manual UI / lean e2e; units stay with Developers), live **Dev Flow** observability, and one-command launch via `factory start`.
>
> **RU:** **Factory Farm** — автономная мультиагентная фабрика ПО по **SDD** на **Orca**. Четыре семейства агентов (**Claude**, **GPT/Codex**, **Gemini / Antigravity**, **Cursor**) идут по пайплайну с отдельным git-репо на продукт, worktree на задачу, проверкой `owns`, кросс-вендорным ревью, QA с чеклистом по функциональности (UI/e2e; юниты — у Developer), доской **Dev Flow** и запуском одной командой `factory start`.

---

## Product repository settings

From the factory checkout, run `Copy-Item factory-repos.example.toml factory-repos.toml` in PowerShell.
Set `projects_dir` to the product directory, e.g. `"D:/Products"`. Set `owner` to the GitHub user or organization that should own new repositories.
For another publishing account, set `token_env` to the name of an environment variable containing that account's GitHub token. The token must have permission to create repositories under the selected owner and push code. Without this setting, the factory uses the current GitHub CLI and Git credentials.

`uv run factory init <slug>` and the launcher create a local repository on `main` with `src/`, `tests/` and `.sdd/`. By default they also publish a public repository. Set `private = true` for private repos or `publish = false` for local-only creation. Use `factory repo publish <slug>` to publish later. An existing `origin` remains the push destination. Changing the directory selects a different collection of projects without moving existing files.

To select another settings file, set `FACTORY_REPO_CONFIG` to its absolute path before running the factory. For the project directory, `--projects-dir` overrides `FACTORY_PROJECTS_DIR`, which overrides the file. The default directory is `./projects`. The hub reads its project directory at startup.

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
    Human(["Human"]) <-->|"Single hub: Brief, answers, G1 / G-UI / G2 / G3"| Coord
    subgraph Orca["Orca local orchestration"]
        Coord["Coordinator (from available_vendors)"]
        Coord -->|"Product root"| Stage["Analyst / Grill-me / Architect / Planner / QA / Auditor / …"]
        Coord -->|"--worktree path:<product-worktree>"| Dev["Developers: auto-detected available_vendors rotation"]
        Coord -->|"pick-reviewer → merge"| Rev["Cross-vendor reviewers (≠ author)"]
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

## Multi-Vendor Strategy & Roles

- Live dispatch uses only accounts confirmed by `orca account list --json` and allowed by `factory/pipeline.yaml` under `available_vendors`. Check `uv run factory vendors --project <project>` for availability and previous launch failures. Missing status, sign-out, quota exhaustion and failed checks never authorize a launch. Use `--no-probe` only for offline inspection.
- Use `uv run factory dispatch <project> --role analyst --live` for a stage and add `--task <task_id>` for development or code review. Omit `--agent` for automatic selection. An explicit provider is a preference. If startup fails, Factory records the failure in `degraded_vendors` and tries another eligible provider once per candidate. Independent reviews still require a different provider.
- **Human ↔ Coordinator single-hub:** The human interacts **only** with the Coordinator chat (brief, answers, gates `G1`/`G-UI`/`G2`/`G3`). Workers never talk directly to the human—they route all questions and completions to Coordinator via `orca orchestration ask` / `worker_done`.

| Stage / Role | Provider selection | Primary artifacts |
|---|---|---|
| **Coordinator** | Available human-facing session | `00-brief.md`, `state.json`, `events.jsonl` |
| **Analyst** | Automatic | `01-spec.md` |
| **Interrogator** | Different from Analyst | `02-questions.md` → **G1** |
| **UI Designer** (optional) | Automatic | `.sdd/ui/rN/` → **G-UI** |
| **Architect** | Automatic | `03-design.md`, OpenAPI |
| **Design Reviewer** | Different from Architect and Analyst | `reviews/design-r*.md` → **G2** |
| **Planner** | Automatic | `04-tasks.yaml` |
| **Developer** | Rotation across verified accounts | `src/**`, unit tests on `task/…` |
| **Code Reviewer** | Different from the author | `reviews/T-*-rN.md` then `factory merge` |
| **QA** | Automatic | Checklist-first **functionality**: manual UI and/or lean e2e (smoke + 2–3 negatives); not per-function units |
| **Auditor** | Different from Analyst, Architect and Reporter | `sdd-audit.md` (functional checklist evidence + `factory trace`) |
| **Reporter** | Automatic | `final-report.md` → **G3** |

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

### 2. Select a product and start the Coordinator

**New product.** The operator creates the product once in the Hub or from a human PowerShell session with `uv run factory init my-app`. The repository settings above control publication. For local-only creation the operator can use `--no-remote`. Factory rejects initialization, forced reinitialization and repository publication in recognized agent sessions and sessions pinned with `FACTORY_PROJECT_DIR`.

The CLI checks environment markers, so even a human in a terminal inherited from Cursor or Orca may see a block. The error names the marker without exposing its value. Use the Hub for creation or open PowerShell independently of the agent for creation, publication and `start --no-remote`. The Hub creates kebab-case names and can open existing CLI projects such as `Coffee_App.v2`.

**Existing product.** Choose **Copy Coordinator prompt** on its Hub card and paste it into the Coordinator chat with the brief. If the slug is missing or ambiguous, the Coordinator must ask which project to use. The following PowerShell sequence reads the current stage and pins subsequent commands in the same shell to the selected directory.

```powershell
$factoryRoot = $PWD.Path
$selected = uv run factory resume my-app | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "Select an existing project in Factory Hub." }
$env:FACTORY_PROJECT_DIR = $selected.project_dir
Set-Location -LiteralPath $env:FACTORY_PROJECT_DIR -ErrorAction Stop
if ($selected.orca_run_id) {
    orca orchestration run-use --environment local --json --id $selected.orca_run_id
    if ($LASTEXITCODE -ne 0) { throw "Verify the saved Orca run." }
}
uv run --project $factoryRoot factory run my-app --live
```

Start this sequence in the Factory checkout. The Coordinator switches to the product root after `resume`. Keep using `uv run --project $factoryRoot factory` there. `run --live` creates or verifies the saved run. The default `run` mode is a local simulation. `plan-to-orca` and `dispatch` accept `--run` to check an expected ID.

The product owns its brief, specification, design, task plan, events and board in `.sdd/`. Worker briefs go to `.sdd/specs/`, handoffs to `.sdd/messages/`, reviews to `.sdd/reviews/` and reports to `.sdd/reports/`. Relative `spec-file --out` paths start at the product root. Temporary files and task worktrees live in the product’s `.factory/`.

New product repositories keep live worker briefs and handoffs available for Git history. Review them for sensitive content before staging. The generated ignore rules exclude `.sdd/specs/dry-run/` and temporary workspaces. Existing repositories retain their own ignore rules.

`resume` always reports the live run ID. Adding `--live` verifies it with Orca. Factory runs Orca from the product root. On the first `run --live` for a legacy ID, Factory saves the key from the matching objective if present. Preserve the project marker and key when editing the objective. A missing or changed key on a keyed run blocks live actions.

Run ID collision checks cover the product's parent directory and the active projects directory. For additional locations, set `$env:FACTORY_RUN_ROOTS = 'D:\Products;E:\Team Projects'` in every participating session (use `:` on Unix). Each entry contains product directories. Unlisted locations are outside the check.

Use `uv run factory vendors` to select an available Coordinator. Keep the brief, answers and gates in its chat. Factory dispatch attaches each developer to one product worktree, including on retries. Merge via `factory merge` after cross-vendor approval.

### Usability checks for UI projects

Compare prototypes by completing the same user task, including recovery from a mistake. Reviewers check the implemented interaction against the chosen variant. QA runs it again on the integrated build.

For each approved G-UI group, include `CHK-UX` rows in `.sdd/reports/qa-checklist.md` following the checklist template. Exercise the primary journey at the smallest and largest declared widths and complete a recovery journey. Keep individual PNG or JPEG screenshots with synthetic data in `.sdd/reports/ux/`. QA and audit check these records. G3 includes the evidence in its approval snapshot. Existing UI projects reaching these checks must supply the new rows. Projects with UI explicitly skipped keep their existing checks.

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
