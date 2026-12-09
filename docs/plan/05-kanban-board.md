# 05. Канбан-доска и SDD Flow UI

Цель: в реальном времени видеть **весь процесс разработки** (как в [02-sdd-flow.md](02-sdd-flow.md)), на каком этапе какая задача, как карточки двигаются по колонкам, и какой агент над чем работает. Для портфолио это самая «продающая» часть, на ней держится демо-видео.

Запуск: `uv run factory start` (хаб проектов → board) или `uv run factory board serve <slug>`.

## Вкладки UI (`factory/board/`)

| Вкладка | Что показывает |
|---|---|
| **Dev Flow** | По умолчанию **4 фазы** (Spec → UI? → Design → Build): линейные куски без ветвлений схлопнуты в блоки; единственная развилка — опциональный UI. Внутри блока видны задачи с бейджем стадии. **Клик по фазе** — drill-down во внутренние стадии/гейты (как в `02-sdd-flow.md`). Esc / «← All phases» — назад. **Flow \| Columns** — классические 10 колонок. |
| **SDD Pipeline (0–9)** | Тот же граф без карточек: статусы стадий, длительности, артефакты, гейты. |
| **Live Timeline** | Лента `events.jsonl` с фильтром по стадии / вендору. |
| **Agents & Metrics** | Воркеры, CR, трассируемость, KPI стоимости/длительности. |

Вендоры в легенде: Claude, Codex/GPT, Gemini, **Cursor**.

## Колонки (режим Columns)

| Колонка | Что в ней | Узел на Dev Flow |
|---|---|---|
| **Backlog** | Карточки после декомпозиции, зависимости не готовы | `decompose` (или ранняя стадия, если продукт ещё в intake/spec/grill-me) |
| **Spec** | Эпик / продукт на стадии спеки и grill-me | `spec` / `intake` / `grill_me` |
| **Ready** | Все `deps` закрыты, можно брать | `implement` |
| **In Progress** | Воркер-разработчик работает | `implement` |
| **Review** | Идёт кросс-модельное ревью | `code_review` |
| **Changes Requested** | Вернулась автору (с номером круга) | `implement` (loopback CR) |
| **Testing** | QA / интеграционные тесты | `qa` |
| **SDD Check** | Аудит соответствия | `sdd_audit` |
| **Done** | Принято, смержено | `report` |
| **Blocked / Needs Human** | Гейт G1/G2/G3/**G-UI**, эскалация или вопрос к человеку | `needs_human` |

## Карточка

```json
{
  "id": "T-014",
  "type": "task",              // epic | task | subtask | bug | gap | spec-change
  "title": "Сохранение рецепта как избранного",
  "parent": "E-03",
  "children": ["T-014.1", "T-014.2", "T-014.3"],
  "reqs": ["REQ-007"],
  "column": "review",
  "agent": { "role": "reviewer", "vendor": "codex", "dispatch": "d_..." },
  "author_vendor": "claude",
  "review_round": 2,
  "deps": ["T-009"],
  "orca_task_id": "task_...",
  "started_at": "...", "updated_at": "...",
  "artifacts": ["reviews/T-014-r2.md"]
}
```

На карточке (Columns) и на chip в графе (Flow) видно:
- бейдж вендора (Claude / GPT / Gemini / Cursor) и роль;
- прогресс сабтасков: `2/3` и полоска (Columns);
- ссылки на REQ, по клику открывается фрагмент спеки;
- счётчик кругов ревью; клик открывает drawer с сабтасками, событиями и артефактами.

Дополнительно: **▶ Replay Run** — пошаговая реконструкция прогона по `events.jsonl` (scrubber, скорость, подсветка активной карточки).

## Источник данных

```mermaid
flowchart LR
    O["Orca: task-list --json, worker-list"] --> S["factory board sync --watch"]
    ST["state.json: стадии, круги ревью, роли, gates G1/G-UI/G2/G3"] --> S
    E["events.jsonl"] --> S
    S --> B["board.json"]
    B -->|"SSE"| UI["Board UI: Dev Flow graph + Columns + Pipeline"]
    Hub["factory start hub"] --> UI
```

- **Orca** — источник истины по исполнению (какие задачи есть, родитель, зависимости, кто запущен, done или failed).
- **`state.json`** — бизнес-статус фабрики, которого нет в Orca: колонка, круг ревью, вендор автора, гейты (включая **G-UI**, если есть).
- Колонку вычисляет sync по правилам (например, Orca-задача ready + нет воркера → `Ready`; есть ревью-воркер → `Review`).
- UI — zero-build ES module (`factory/board/app.js` + `styles.css`); overview фазы — `SDD_FLOW_PHASES`, drill-down по стадиям/гейтам — `SDD_FLOW_GRAPH` (SVG-рёбра поверх CSS grid).

## Реализация (факт)

| Слой | Где |
|---|---|
| Sync / snapshot / SSE | `factory/cli/board_sync.py`, `factory board serve\|sync\|export` |
| Hub launcher | `factory/cli/launcher.py`, `factory start`, `factory/board/hub.html` |
| Dev Flow + Pipeline graph | `factory/board/app.js` (`SDD_FLOW_PHASES` overview, `SDD_FLOW_GRAPH` drill-down, `drawFlowEdges`) |
| Статика / стили | `factory/board/index.html`, `styles.css` |

> [!NOTE]
> Доска — **только наблюдатель** (read-only). Управление фабрикой идёт через координатора и гейты. Ручное перетаскивание карточек в первой версии не нужно, иначе появятся два источника истины. В v2 можно разрешить действия из UI: «утвердить гейт», «ответить на вопрос», через `gate-resolve` / `reply`.
