# 03. Агенты и роли

## Принципы

1. **Одна роль = один чёткий контракт.** Вход, выход (файл по шаблону), критерий готовности.
2. **Кросс-вендорная проверка.** Кто написал, тот не проверяет. Ревьюер всегда от другого провайдера: модели ошибаются по-разному, и это ловит больше багов.
3. **Агент без памяти между стадиями.** Всё нужное лежит в файлах `.sdd/`. Это делает прогон воспроизводимым и дешёвым по контексту.
4. **Роль описана промптом в репо** (`factory/roles/<role>.md`): цель, вход, выход, чек-лист, запреты, формат `worker_done`.

## Матрица ролей

| Роль | Стадия | Агент Orca (по умолчанию) | Почему так | Пишет |
|---|---|---|---|---|
| **Coordinator** | Все | `claude` (чат Orca, долгоживущий) | Сильное планирование и следование процессу | `state.json`, Orca Run/Tasks |
| **Analyst** | 1. Spec | `claude` | Аккуратные структурированные тексты | `01-spec.md` |
| **Interrogator** (grill-me) | 2 | `codex` (GPT) | Другой вендор, критичный взгляд на спеку Claude | `02-questions.md` |
| **[UI Designer](11-ui-approval.md)** (проект) | 2a, только UI | `codex` | Готовит варианты по одним и тем же AC, ревью проводит `antigravity`, выбирает человек | `ui/r<N>/` |
| **Architect** | 3 | `claude` | Архитектурные решения, ADR | `03-design.md` |
| **Design Reviewer** | 3a | `antigravity` (Gemini) | Третий взгляд, длинный контекст | `reviews/design-r<N>.md` |
| **Planner** | 4 | `antigravity` (Gemini) | Длинный контекст: видит спеку и дизайн целиком | `04-tasks.yaml` |
| **Developer** | 5 | ротация `claude` / `codex` / `antigravity` / `cursor` | Демо мультимодельности, балансировка лимитов | код, тесты |
| **Code Reviewer** | 6 | вендор ≠ автор | Правило кросс-ревью | `reviews/<task>-r<N>.md` |
| **QA Engineer** | 7 | `antigravity` (Gemini) | чеклист → функциональность (UI/e2e/feature), не unit функций | `reports/qa-checklist.md`, `reports/test-report.md` |
| **SDD Auditor** | 8 | `codex` (GPT) | Независим от Analyst и Architect | `reports/sdd-audit.md` |
| **Reporter** | 9 | `claude` | Хорошо собирает итоговые документы | `reports/final-report.md` |

Конкретные модели (`--model`, `--effort`) задаются в `factory/pipeline.yaml`, не в коде. Пример:

```yaml
agents:
  analyst:     { agent: claude,      model: <claude-model-id>, effort: high }
  interrogator:{ agent: codex,       model: <gpt-model-id>,    effort: high }
  ui_designer: { agent: codex,       model: <gpt-model-id>,    effort: high }
  planner:     { agent: antigravity, model: <gemini-model-id> }
  developer:
    rotation: [claude, codex, antigravity, cursor]
ui_approval:
  after_stage: grill_me
  before_stage: design
  gate: G-UI
review_policy:
  reviewer_must_differ_by: vendor
```

## Правило выбора ревьюера

```
author = claude      -> reviewer = codex
author = codex       -> reviewer = antigravity
author = antigravity -> reviewer = cursor
author = cursor      -> reviewer = claude
```

Это круговая схема из четырёх вендоров (Claude, GPT/Codex, Gemini, Cursor): нагрузка распределяется равномерно. Карта в `factory/pipeline.yaml` — default SoT.

**Claude unavailable:** Coordinator may run as `cursor`. Edit `factory/pipeline.yaml` to override `agents.analyst` / `agents.architect` / `agents.reporter` and temporarily adjust `cross_review_map` so `cursor` does not require Claude as sole reviewer (e.g. `cursor -> antigravity`). Note: `DEFAULT_VENDOR_ROTATION` / `plan_to_orca` may still include `claude` until those mappings are overridden in `pipeline.yaml`.

## Контракт воркера

Каждый воркер получает self-contained spec (требование Orca) по шаблону:

```text
ROLE: Developer
TASK: T-014 «Сохранение рецепта как избранного» (parent: E-03)
REQS: REQ-007 (AC-007.1, AC-007.2)
READ: projects/coffee-memory/.sdd/01-spec.md#REQ-007, 03-design.md#recipes-api
OWN FILES: src/recipes/**, tests/recipes/**
DO: TDD. Сначала тесты по AC, потом код. Коммит "feat(REQ-007): ..."
DONE WHEN: тесты по AC зелёные, lint ok, ветка task/coffee-memory-T-014 запушена
REPORT (worker_done): summary, files changed, tests added, risks, open questions
```

Если воркеру что-то неясно, он не додумывает, а задаёт вопрос через `orca orchestration ask`. Coordinator отвечает сам, если ответ есть в спеке, или поднимает вопрос человеку.
