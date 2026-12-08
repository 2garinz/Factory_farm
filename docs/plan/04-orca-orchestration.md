# 04. Реализация на Orca

Orca уже даёт почти всё, что нужно для оркестрации, поэтому свой «движок агентов» писать не надо:

| Нужно фабрике | Примитив Orca |
|---|---|
| Прогон одного продукта | **Run**: `orca orchestration run-create --objective ...` |
| Задачи, сабтаски, зависимости | **Task DAG**: `task-create --spec ... --parent <id> --deps '[...]'` |
| Запуск агента нужного вендора | `worker-start --task <id> --agent claude\|codex\|antigravity --model ... --effort ...` |
| Изоляция параллельной разработки | `--worktree new-child --name task-T014` (отдельный git worktree) |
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
        Coord -->|"worker-start"| W3["Dev x N: claude / codex / antigravity"]
        Coord -->|"worker-start"| W4["Reviewer / QA / Auditor"]
        W1 & W2 & WU & W3 & W4 -->|"worker_done, ask"| Coord
    end
    Coord <-->|"вызовы"| CLI["factory CLI: state, lint, ui, checks, sync"]
    CLI --> State[("state.json + .sdd/* + ui/")]
    CLI -->|"task-list --json"| Orca
    State --> Board["Board UI (Dev Flow / Columns)"]
```

После G1 Coordinator либо помечает UI как `skipped` (`uv run factory ui skip --reason ...`), либо запускает UI Designer и после кросс-ревью создаёт гейт **G-UI** (`gate-create`) со ссылкой на `.sdd/ui/r<N>/index.html`. Выбор человека обязателен и в `autonomous`. Контракт — [11-ui-approval.md](11-ui-approval.md).

### Компоненты

1. **Coordinator playbook** (`factory/roles/coordinator.md` + `AGENTS.md` в корне). Это инструкция для координатора: стадии, правила переходов, лимиты циклов, какой роли какой агент, как формировать spec-file воркера. Координатор — обычный агент в Orca-чате, «программируется» текстом.
2. **`factory` CLI** (Python, Typer; или Node). Детерминированная часть, которую нельзя доверять LLM:
   - `factory init <project>` — создать `.sdd/` из шаблонов;
   - `factory stage <name> --start|--done` — переход стейт-машины (с проверкой разрешённых переходов);
   - `factory lint spec|tasks` — валидация ID, AC, ссылок, циклов в DAG;
   - `factory plan-to-orca` — из `04-tasks.yaml` создать Orca Tasks (`--parent`, `--deps`) и записать маппинг id;
   - `factory spec-file <task>` — сгенерировать self-contained spec для воркера из шаблона роли;
   - `factory pick-reviewer <task>` — выбрать вендор ≠ автор;
   - `factory trace` — собрать матрицу трассируемости (grep по `REQ-xxx` в коде, тестах, коммитах);
   - `factory board sync` — слить Orca `task-list --json` + `worker-list` + `state.json` в `board.json`;
   - `factory metrics` / `factory report` — собрать цифры для отчёта.
3. **Board UI** — Dev Flow graph + Columns (см. [05-kanban-board.md](05-kanban-board.md)).

## Жизненный цикл прогона (команды)

```text
# 0. Старт
factory init coffee-memory
orca orchestration run-create --environment local --objective "Coffee Memory MVP по SDD"

# 1. Spec
factory spec-file analyst > .factory/tmp/analyst.md
orca orchestration worker-start --environment local --spec-file .factory/tmp/analyst.md \
     --task-title "Spec: Coffee Memory" --worktree current --agent claude
# ... worker_done -> factory lint spec

# 2. Grill-me
orca orchestration worker-start ... --agent codex            # Interrogator -> 02-questions.md
orca orchestration gate-create --task <spec-task> \
     --question "Ответьте на вопросы в 02-questions.md и утвердите спеку" \
     --options '["approve","answers-provided","reject"]'

# 4. Decompose -> DAG
factory plan-to-orca        # task-create с --parent / --deps для каждой задачи и сабтаски

# 5. Implement: цикл координатора
orca orchestration task-list --environment local --ready --json
#  для каждой ready (до 4 одновременно):
orca orchestration worker-start --environment local --task <id> \
     --worktree new-child --name task-<id> --agent <ротация>

# 6. Review: после worker_done
orca orchestration worker-start --task <review-id> --agent $(factory pick-reviewer <id>)
#  changes_requested -> orca orchestration send <автор> --body-file review.md
```

Координатор **не опрашивает** Orca в цикле: он заканчивает ход, а Orca будит его на `worker_done`, `ask` или эскалации. Канбан обновляется отдельным процессом `factory board sync --watch`. Этот процесс только читает состояние и почту координатора не трогает.

## Ветки и мерж

- `main` защищённая. Каждая задача пишется в `task/<id>` в своём worktree.
- После `approve` мержит Integrator (координатор или отдельный воркер): `rebase` на `main`, прогон тестов, merge. При конфликте задача возвращается автору.
- Коммиты содержат `REQ-xxx` и `Task: T-xxx` в trailer: это нужно для трассируемости.

## Наблюдаемость и стоимость

- Каждый `worker_done` содержит длительность; токены и стоимость берём из транскриптов (`worker-read --source transcript`) или из биллинга провайдеров. Сохраняем в `state.json -> metrics`.
- Лог событий `events.jsonl` (стадия, карточка, агент, действие, ts). Это источник для таймлайна на доске и для отчёта.
