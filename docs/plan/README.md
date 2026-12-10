# Factory Farm: план работ

**Factory Farm** — автономная фабрика ИИ-агентов. Она ведёт продукт от брифа до готового результата по **Spec-Driven Development (SDD)**: спецификация → допрос (grill-me) → дизайн → декомпозиция → разработка → код-ревью → тесты → проверка соответствия спеке → отчёт.

Агенты не локальные: все запускаются через **Orca** (`orca orchestration`). Приоритетный пул задаётся в `factory/pipeline.yaml -> available_vendors` (`cursor` → `antigravity` → `claude` → `codex`). Выбор работает в два уровня: `uv run factory vendors` (и `plan-to-orca --live` / `dispatch --live`) по умолчанию опрашивают `orca account list --json` и отфильтровывают недоступных/разлогиненных/100%-quota вендоров (`--no-probe` для статического YAML), а при ошибке `worker-start` в `dispatch --live` сбойный вендор фиксируется в `state.degraded_vendors` (`vendor_fallback`) и запуск автоматически повторяется на следующем рабочем вендоре с сохранением кросс-вендорной независимости (`reviewer != author`, `interrogator != analyst`, `design_reviewer != architect/analyst`, `auditor != analyst/architect/reporter`). Человек общается **только с Coordinator** (единый хаб); воркеры никогда не общаются с человеком напрямую.

Цель проекта — портфолио для фриланса: показать, что я умею строить мультиагентные системы с контролем качества, а не просто «попросил ChatGPT написать код».

## Состав проекта

| Часть | Что это | Где живёт |
|---|---|---|
| 1. Фабрика | Пайплайн, роли агентов, шаблоны артефактов, CLI, канбан-доска | `factory/` |
| 2. Продукт | То, что пишет фабрика. Пилот: **Coffee Memory**, система запоминания кофейных рецептов клиента | `projects/coffee-memory/` |

## Документы плана

| # | Файл | О чём |
|---|---|---|
| 01 | [01-vision-and-scope.md](01-vision-and-scope.md) | Цели, рамки, критерии успеха, что показываем заказчикам |
| 02 | [02-sdd-flow.md](02-sdd-flow.md) | **Флоу фабрики по SDD**: стадии, гейты, артефакты, циклы возврата |
| 03 | [03-agents-and-roles.md](03-agents-and-roles.md) | Роли, `available_vendors`, хаб Coordinator, кросс-модельное ревью |
| 04 | [04-orca-orchestration.md](04-orca-orchestration.md) | Как это реализуется на Orca: Run, Task DAG, воркеры, гейты, сообщения |
| 05 | [05-kanban-board.md](05-kanban-board.md) | Dev Flow graph + Columns, Pipeline, карточки, sync/SSE |
| 06 | [06-artifacts-and-templates.md](06-artifacts-and-templates.md) | Структура репозитория, шаблоны spec / questions / design / tasks / review / report |
| 07 | [07-quality-and-verification.md](07-quality-and-verification.md) | Код-ревью, тестирование, матрица трассируемости, проверка соответствия SDD |
| 08 | [08-pilot-coffee-memory.md](08-pilot-coffee-memory.md) | Бриф пилотного продукта (вход для фабрики) |
| 09 | [09-roadmap.md](09-roadmap.md) | Этапы реализации фабрики с оценками и Definition of Done |
| 10 | [10-risks-and-open-questions.md](10-risks-and-open-questions.md) | Риски и открытые вопросы, которые нужно решить мне |
| 11 | [11-ui-approval.md](11-ui-approval.md) | Предложение по UI Designer, вариантам интерфейса и выбору человека на G-UI |

[Ревью реализации по плану](../factory-review.md) — сверка M0–M10 и статус M11. Флоу G-UI описан ниже и в [11-ui-approval.md](11-ui-approval.md); полный runtime галереи ещё не закрыт.

## Кратко про флоу

```mermaid
flowchart TD
    B[Бриф] --> S[Spec]
    S --> G[Grill-me]
    G -->|ответы человека| S
    G --> H1{{"Гейт G1: спека утверждена"}}
    H1 --> U{"Меняется UI?"}
    U -->|Да| VU["UI Designer готовит варианты"]
    VU --> GU{{"G-UI · выбор человека"}}
    GU -->|Доработать| VU
    GU -->|Утверждено| D[Design]
    U -->|Нет| D
    D --> DR["Design review и G2"]
    DR --> P[Декомпозиция]
    P --> I[Разработка]
    I --> R[Код-ревью]
    R -->|changes requested| I
    R --> T[Тесты / QA]
    T -->|баги| I
    T --> V[Проверка SDD]
    V -->|gaps| I
    V -->|spec-change| S
    V --> F[Отчёт]
    F --> H2{{"Гейт G3: приёмка"}}
    H2 -->|Принято| L[Релиз]
```
