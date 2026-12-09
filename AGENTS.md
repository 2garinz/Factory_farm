# Factory Farm — Repository Rules for Coordinator & Workers

This repository implements **Factory Farm**, a Spec-Driven Development (SDD) multi-agent software factory orchestrated via **Orca**. All Coordinator sessions and Worker agents (`claude`, `codex`, `antigravity`, `cursor`) MUST follow these rules.

---

## 1. SDD Source-of-Truth Rule

1. **`01-spec.md` is the single source of truth** for product behavior. Code, tests, designs, tasks, commits, and reports are derived from it and verified against it.
2. Every functional requirement has a stable ID (`REQ-xxx`) with MoSCoW priority (`[MUST]`, `[SHOULD]`, `[COULD]`, `[WONT]`), and every acceptance criterion has a stable ID (`AC-xxx.y`) in `Given ... When ... Then ...` form. Non-functional requirements use `NFR-xxx` with measurable metrics.
3. **End-to-end traceability** is mandatory:
   - `03-design.md` maps components to `REQ-xxx`.
   - `04-tasks.yaml` binds tasks to `reqs` and `acs`.
   - Tests tag `REQ-xxx` and `AC-xxx.y` in **test function/case names** (not only docstrings) so JUnit / Vitest ingestion for `factory trace` can map them.
   - Git commits use `feat(REQ-xxx): <summary>` (or `fix(REQ-xxx): <summary>`) with git trailers:
     ```text
     REQ: REQ-xxx
     Task: T-xxx
     ```
4. **Never guess requirements or invent behavior.** If an AC, edge case, or interface is ambiguous, call `orca orchestration ask --environment local --json --question "..."` and end your turn to wait for the reply.
5. **No silent spec drift.** If implementation reveals a better design or missing requirement, do not silently diverge from `01-spec.md`: raise a `spec-change` item so Analyst and the human approve a spec update first.

---

## 2. Cross-Vendor Review & Role Separation

1. **Strict cross-vendor rule:** `author_vendor != reviewer_vendor` for every code review and design review.
2. **Circular vendor mapping** (`factory/pipeline.yaml -> cross_review_map`):
   - `claude` -> `codex`
   - `codex` -> `antigravity`
   - `antigravity` -> `cursor`
   - `cursor` -> `claude`
3. Developers rotate across `[claude, codex, antigravity, cursor]`. Coordinator selects the reviewer deterministically with `uv run factory pick-reviewer <project> --task <task_id>`.
4. Agents operate **statelessly across stages**: all persistent context lives in `.sdd/` artifacts (`00-brief.md` through `final-report.md`, `state.json`, `events.jsonl`) and Orca task records.
5. **Claude unavailable:** Coordinator may run as `cursor`. If Claude is unavailable, edit `factory/pipeline.yaml` to override `agents.analyst` / `agents.architect` / `agents.reporter` and temporarily adjust `cross_review_map` so `cursor` is not forced to Claude as sole reviewer (e.g. `cursor -> antigravity`). Note: `DEFAULT_VENDOR_ROTATION` / `plan_to_orca` may still include `claude` until those mappings are overridden in `pipeline.yaml`. Keep the circular map in `factory/pipeline.yaml` as the default source of truth.

---

## 3. Orca Orchestration Protocol

1. **Always pass `--environment local --json`** on every `orca orchestration ...` command (`run-create`, `task-create`, `task-list`, `worker-start`, `gate-create`, `send`, `reply`, `ask`, `worker-list`, `worker-read`).
2. **Never use shell heredocs or inline multiline flags.**
   - Pass multiline task/worker specs via `--spec-file <path>`.
   - Pass multiline messages/reviews via `--body-file <path>`.
3. **Never poll in loops.** After starting workers, sending mail, creating a gate, or calling `ask`, **end your turn**. Orca automatically wakes the Coordinator or Worker when `worker_done`, `ask`, `reply`, or gate resolution arrives.
4. **Product repos + parallel worktree isolation:**
   - Each `projects/<slug>/` is its **own git repository** (application `src/`, automated `tests/`, and `.sdd/`), created by `uv run factory init <slug>` and published to GitHub (`gh repo create`) unless `--no-remote` / `FACTORY_SKIP_GITHUB=1`.
   - Start each parallel implementation worker in an isolated worktree of that product repo: `--worktree new-child --name <slug>-<id>` (branch `task/<slug>-<id>`).
   - Respect `max_parallel_workers: 4` from `factory/pipeline.yaml`.
5. **Strict `owns` glob enforcement:**
   - Each task defines `owns` globs in `04-tasks.yaml` (provided as `OWN FILES` in `worker-spec.md`), relative to the product repo root.
   - Workers MUST ONLY create or modify files matching their assigned `owns` globs.
   - If a task requires editing a file outside its `owns` globs, stop and ask the Coordinator via `orca orchestration ask --environment local --json`.
6. **Worker completion signal (`worker_done`):**
   - Workers signal completion via:
     ```powershell
     orca orchestration send --environment local --json --type worker_done --outcome succeeded --subject "Done <TASK_ID>" --task-id <ORCA_TASK_ID> --dispatch-id <ORCA_DISPATCH_ID> --files-modified "<csv>" --report-path "<path>" --body-file <summary_file>
     ```
   - Use `--outcome failed` ONLY when the worker could not execute/finish (e.g., broken environment or missing access). Completed reviews with `changes_requested` or QA runs that found bugs still report `--outcome succeeded` with findings in the report.
7. **Deterministic CLI first:** Stage transitions, linting, DAG generation, traceability matrices, board syncing, and cost/duration metrics MUST be computed by `uv run factory ...` commands—never manually calculated or hallucinated by an LLM.
8. **Model & effort flag rule:** In Orca `worker-start`, `--effort` requires `--model` to also be set. Only pass `--effort` when a concrete `--model` ID is configured in `factory/pipeline.yaml`.

---

## 4. Environment, Shell, Python & Node Rules

1. **Windows PowerShell 5.1:**
   - NEVER use `&&` or `||` command chaining; use `;` and check `$LASTEXITCODE` / `$?`.
   - NEVER use POSIX heredocs (`<<EOF`) or assume GNU-only CLI flags (`head -n`, `rm -rf`, `grep`).
   - Quote group addresses in PowerShell when messaging Orca (e.g., `--to "@all"`).
2. **Explicit UTF-8 everywhere:**
   - In Python, ALWAYS pass `encoding="utf-8"` to `open()`, `Path.read_text()`, `Path.write_text()`, and `subprocess.run(..., encoding="utf-8")`.
   - In PowerShell, use `-Encoding utf8` with `Out-File` / `Set-Content` when writing files outside tool calls, or prefer `write_file` / `edit_file`.
3. **Python via `uv run`:**
   - Python dependencies are managed by `uv` in root `pyproject.toml`.
   - NEVER run global `pip install`.
   - ALWAYS run Python, tests, and the factory CLI via `uv run ...` (e.g., `uv run pytest`, `uv run factory lint spec`).
4. **Node.js 24 `node:sqlite`:**
   - For Node.js components (such as `factory/board/` or lightweight TypeScript/Node services), use **Node 24's built-in `node:sqlite`** (`DatabaseSync`) rather than native C++ addons like `better-sqlite3`, avoiding `node-gyp` build issues on Windows.
5. **Git & Security Hygiene:**
   - Factory Farm repo tracks the factory only (`projects/` is gitignored). Product work happens in each product repo.
   - Product `main` is protected; never commit directly to it during implementation.
   - Rebase feature branches (`task/<slug>-<id>`) onto product `main` and pass tests before merging.
   - Never commit secrets, tokens, `.env` credentials, or temporary `.factory/tmp/` scratch files.

---

## 5. Factory Configuration & Playbooks

- Pipeline state machine, gates, budgets, Kanban columns, and role->agent mappings: `factory/pipeline.yaml`
- Role playbooks: `factory/roles/*.md` (`coordinator.md`, `analyst.md`, `interrogator.md`, `ui_designer.md`, `architect.md`, `design_reviewer.md`, `planner.md`, `developer.md`, `reviewer.md`, `qa.md`, `auditor.md`, `reporter.md`)
- UI approval (M11): after G1, if visible UI changes — UI Designer + human gate G-UI before Design; see `docs/plan/11-ui-approval.md` and `uv run factory ui --help`
- Artifact & worker templates: `factory/templates/*`
