# Factory Farm: план работ

**Factory Farm** — автономная фабрика ИИ-агентов. Она ведёт продукт от брифа до готового результата по **Spec-Driven Development (SDD)**: спецификация → допрос (grill-me) → дизайн → декомпозиция → разработка → код-ревью → тесты → проверка соответствия спеке → отчёт.

Агенты не локальные: все запускаются через **Orca** (`orca orchestration`), используются три провайдера:
**Claude** (`--agent claude`), **GPT** (`--agent codex`), **Google Gemini** (`--agent antigravity`).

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
| 03 | [03-agents-and-roles.md](03-agents-and-roles.md) | Роли агентов, распределение по Claude / GPT / Gemini, кросс-модельное ревью |
| 04 | [04-orca-orchestration.md](04-orca-orchestration.md) | Как это реализуется на Orca: Run, Task DAG, воркеры, гейты, сообщения |
| 05 | [05-kanban-board.md](05-kanban-board.md) | Канбан-доска: колонки, карточки, сабтаски, статусы, реализация |
| 06 | [06-artifacts-and-templates.md](06-artifacts-and-templates.md) | Структура репозитория, шаблоны spec / questions / design / tasks / review / report |
| 07 | [07-quality-and-verification.md](07-quality-and-verification.md) | Код-ревью, тестирование, матрица трассируемости, проверка соответствия SDD |
| 08 | [08-pilot-coffee-memory.md](08-pilot-coffee-memory.md) | Бриф пилотного продукта (вход для фабрики) |
| 09 | [09-roadmap.md](09-roadmap.md) | Этапы реализации фабрики с оценками и Definition of Done |
| 10 | [10-risks-and-open-questions.md](10-risks-and-open-questions.md) | Риски и открытые вопросы, которые нужно решить мне |

## Кратко про флоу

```mermaid
flowchart LR
    B[Бриф] --> S[Spec]
    S --> G[Grill-me]
    G -->|ответы человека| S
    G --> H1{{"Гейт G1: спека утверждена"}}
    H1 --> D[Design]
    D --> P[Декомпозиция]
    P --> I[Разработка]
    I --> R[Код-ревью]
    R -->|changes requested| I
    R --> T[Тесты / QA]
    T -->|баги| I
    T --> V[Проверка SDD]
    V -->|расхождения| I
    V --> F[Отчёт + релиз]
    F --> H2{{"Гейт G3: приёмка"}}
```
