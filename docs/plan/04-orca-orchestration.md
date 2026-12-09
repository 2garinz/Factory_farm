# 04. Реализация на Orca

Orca уже даёт почти всё, что нужно для оркестрации, поэтому свой «движок агентов» писать не надо:

| Нужно фабрике | Примитив Orca |
|---|---|
| Прогон одного продукта | **Run**: `orca orchestration run-create --objective ...` |
| Задачи, сабтаски, зависимости | **Task DAG**: `task-create --spec ... --parent <id> --deps '[...]'` |
| Запуск агента нужного вендора | `worker-start --task <id> --agent claude\|codex\|antigravity\|cursor --model ... --effort ...` |
| Изоляция параллельной разработки | `--worktree new-child --name <slug>-<id>` (ветка `task/<slug>-<id>`, отдельный git worktree) |
| Вопросы воркера к координатору | `ask` / `reply`, Orca сам будит адресата |
| Возврат на доработку | `send` воркеру (переоткрывает закрытого) |
| Гейты человека | `gate-create --task ... --question ... --options '[...]'`, `gate-resolve` |
| Статус и заметки | `task-update`, `task-list --json`, `worker-list`, `worker-read` |
| Ретраи упавших | `worker-start --task <id> --retry-of <dispatch>` |

> [!IMPORTANT]
> Всегда передавать `--environment local` в `run-create`, `task-create`, `task-list`, `worker-list`, `worker-start`. Многострочные спеки передавать через `--spec-file`, а не heredoc.

## Архитектура фабрики

```mermaid
flowchart TB
    Human(["Человек"]) <-->|"бриф, ответы, гейты G1/G-UI/G2/G3"| Coord
    subgraph Orca
        Coord["Coordinator: Claude-чат + playbook"]
        Coord -->|"worker-start"| W1["Analyst: claude"]
        Coord -->|"worker-start"| W2["Interrogator: codex"]
        Coord -->|"worker-start"| WU["UI Designer: codex · только если UI"]
        Coord -->|"worker-start"| W3["Dev x N: claude / codex / antigravity / cursor"]
        Coord -->|"worker-start"| W4["Reviewer / QA / Auditor"]
        W1 & W2 & WU & W3 & W4 -->|"worker_done, ask"| Coord
    end
    Coord <-->|"вызовы"| CLI["factory CLI: state, lint, ui, checks, sync"]
    CLI --> State[("state.json + .sdd/* + ui/")]
    CLI -->|"task-list --json"| Orca
    State --> Board["Board UI (Dev Flow / Columns)"]
```

После G1 Coordinator либо помечает UI как `skipped` (`uv run factory ui skip <project> --reason "..."`), либо запускает UI Designer и после кросс-ревью создаёт гейт **G-UI** (`gate-create`) со ссылкой на `.sdd/ui/r<N>/index.html`. Выбор человека обязателен и в `autonomous`. Контракт — [11-ui-approval.md](11-ui-approval.md).

### Компоненты

1. **Coordinator playbook** (`factory/roles/coordinator.md` + `AGENTS.md` в корне). Это инструкция для координатора: стадии, правила переходов, лимиты циклов, какой роли какой агент, как формировать spec-file воркера. Координатор — обычный агент в Orca-чате, «программируется» текстом.
2. **`factory` CLI** (Python, Typer; или Node). Детерминированная часть, которую нельзя доверять LLM:
   - `factory init <project>` — создать `.sdd/` из шаблонов;
   - `factory stage <name> --start|--done` — переход стейт-машины (с проверкой разрешённых переходов);
   - `factory lint spec|tasks` — валидация ID, AC, ссылок, циклов в DAG;
   - `factory plan-to-orca` — из `04-tasks.yaml` создать Orca Tasks (`--parent`, `--deps`) и записать маппинг id;
   - `factory spec-file <project> --role <role> [--task <id>]` — сгенерировать self-contained spec для воркера из шаблона роли;
   - `factory pick-reviewer <project> --task <task_id>` — выбрать вендор ≠ автор;
   - `factory trace` — собрать матрицу трассируемости (grep по `REQ-xxx` в коде, тестах, коммитах);
   - `factory board sync` — слить Orca `task-list --json` + `worker-list` + `state.json` в `board.json`;
   - `factory metrics` / `factory report` — собрать цифры для отчёта.
3. **Board UI** — Dev Flow graph + Columns (см. [05-kanban-board.md](05-kanban-board.md)).

## Жизненный цикл прогона (команды)

```text
# 0. Старт
factory init coffee-memory
orca orchestration run-create --environment local --objective "Coffee Memory MVP по SDD"

# 1. Spec (PowerShell-friendly; no shell redirection of multiline specs)
uv run factory spec-file coffee-memory --role analyst
orca orchestration worker-start --environment local --json --spec-file projects/coffee-memory/.sdd/specs/analyst.md --task-title "Spec: Coffee Memory" --worktree current --agent claude
# ... worker_done -> uv run factory lint spec coffee-memory

# 2. Grill-me
uv run factory spec-file coffee-memory --role interrogator
orca orchestration worker-start --environment local --json --spec-file projects/coffee-memory/.sdd/specs/interrogator.md --task-title "Grill-me: Coffee Memory" --worktree current --agent codex
orca orchestration gate-create --environment local --json --task <spec-task> --question "Ответьте на вопросы в 02-questions.md и утвердите спеку" --options '["approve","answers-provided","reject"]'

# 4. Decompose -> DAG
uv run factory plan-to-orca coffee-memory

# 5. Implement: prefer factory dispatch / worktree (ensure_task_worktree), not raw worker-start
uv run factory worktree create coffee-memory T-001
uv run factory dispatch coffee-memory --task T-001

# 6. Review: after worker_done
uv run factory pick-reviewer coffee-memory --task T-001
# then stage/review worker via factory helpers; changes_requested -> uv run factory orca send ...
```

Координатор **не опрашивает** Orca в цикле: он заканчивает ход, а Orca будит его на `worker_done`, `ask` или эскалации. Канбан обновляется отдельным процессом `factory board sync --watch`. Этот процесс только читает состояние и почту координатора не трогает.

## Ветки и мерж

- `main` защищённая. Каждая задача пишется в `task/<slug>-<id>` в своём worktree (`--name <slug>-<id>`).
- После `approve` мержит Integrator (координатор или отдельный воркер): `rebase` на `main`, прогон тестов, merge. При конфликте задача возвращается автору.
- Коммиты содержат `REQ-xxx` и `Task: T-xxx` в trailer: это нужно для трассируемости.

## Наблюдаемость и стоимость

- Каждый `worker_done` содержит длительность; токены и стоимость берём из транскриптов (`worker-read --source transcript`) или из биллинга провайдеров. Сохраняем в `state.json -> metrics`.
- Лог событий `events.jsonl` (стадия, карточка, агент, действие, ts). Это источник для таймлайна на доске и для отчёта.
