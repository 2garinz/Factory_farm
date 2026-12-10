# 03. Агенты и роли

## Принципы

1. **Одна роль = один чёткий контракт.** Вход, выход (файл по шаблону), критерий готовности.
2. **Кросс-вендорная проверка.** Кто написал, тот не проверяет. Ревьюер всегда от другого провайдера: модели ошибаются по-разному, и это ловит больше багов.
3. **Агент без памяти между стадиями.** Всё нужное лежит в файлах `.sdd/`. Это делает прогон воспроизводимым и дешёвым по контексту.
4. **Роль описана промптом в репо** (`factory/roles/<role>.md`): цель, вход, выход, чек-лист, запреты, формат `worker_done`.
5. **Человек говорит только с Coordinator.** Воркеры не получают отдельный чат с человеком: только `ask` / `worker_done` → Coordinator → ответ или `gate-create`.

## Пул доступных вендоров (SSOT)

Фактический список запускаемых агентов — `factory/pipeline.yaml -> available_vendors` (порядок = приоритет). Сейчас:

1. `cursor`
2. `antigravity`
3. `claude`
4. `codex`

Перед dispatch: `uv run factory vendors`. Чтобы отключить агента постоянно — убери его из `available_vendors` (≥2 рабочих вендора нужно для cross-vendor). `plan-to-orca` / `dispatch` / `pick-reviewer` / role defaults резолвятся только внутри рабочего пула.

### Двухуровневый авто-выбор и runtime fallback

1. **Preflight-проба (до запуска):** `uv run factory vendors` (по умолчанию опрашивает live-статус; `--no-probe` — статический YAML) и команды `plan-to-orca --live` / `dispatch --live` вызывают `orca account list --json` и автоматически отфильтровывают разлогиненных, недоступных или упёршихся в 100%-квоту вендоров с сохранением приоритета YAML. Если Orca недоступен / offline / `--dry-run`, CLI мягко откатывается к статическому `available_vendors` из YAML.
2. **Автоматический runtime fallback:** в `dispatch --live` (если `--agent` не закреплён явно) при сбое `orca orchestration worker-start` (`OrcaError`) сбойный вендор записывается в `state.degraded_vendors` на время прогона (с событием `vendor_fallback`), и `dispatch` автоматически повторяет запуск на следующем рабочем вендоре.

Предпочтения ролей в YAML (`agents.<role>.agent`) — это preference; если вендор недоступен или деградировал, CLI берёт следующий рабочий вендор по приоритету пула со строгим соблюдением независимости ролей:
- `reviewer != author` (для код-ревью и UI-ревью);
- `interrogator != analyst`;
- `design_reviewer != architect` и `!= analyst`;
- `auditor != analyst`, `!= architect`, `!= reporter`.

## Матрица ролей

| Роль | Стадия | Preference (YAML) | Почему так | Пишет |
|---|---|---|---|---|
| **Coordinator** | Все | `cursor` (хаб-чат) | Единственный контакт с человеком | `state.json`, Orca Run/Tasks |
| **Analyst** | 1. Spec | `cursor` | Структурированные тексты | `01-spec.md` |
| **Interrogator** (grill-me) | 2 | `antigravity` | Другой вендор (`≠ analyst`), критичный взгляд (auto-fallback при недоступности) | `02-questions.md` |
| **[UI Designer](11-ui-approval.md)** | 2a, только UI | `antigravity` | Варианты по одним AC; ревью — другой вендор (`pick-reviewer`) | `ui/r<N>/` |
| **Architect** | 3 | `cursor` | Архитектурные решения, ADR | `03-design.md` |
| **Design Reviewer** | 3a | `claude` | Независим (`≠ architect`, `≠ analyst`), авто-fallback с сохранением независимости | `reviews/design-r<N>.md` |
| **Planner** | 4 | `antigravity` | Длинный контекст: спека + дизайн | `04-tasks.yaml` |
| **Developer** | 5 | ротация по рабочему `available_vendors` | Баланс лимитов / мультимодель + runtime fallback | код, тесты |
| **Code Reviewer** | 6 | вендор ≠ автор | Правило кросс-ревью (`pick-reviewer`) | `reviews/<task>-r<N>.md` |
| **QA Engineer** | 7 | `antigravity` | чеклист → UI/e2e/feature | `reports/qa-checklist.md`, `reports/test-report.md` |
| **SDD Auditor** | 8 | `claude` | Независим (`≠ analyst`, `≠ architect`, `≠ reporter`), авто-fallback с сохранением независимости | `reports/sdd-audit.md` |
| **Reporter** | 9 | `cursor` | Итоговые документы | `reports/final-report.md` |

Конкретные модели (`--model`, `--effort`) задаются в `factory/pipeline.yaml`, не в коде. Пример:

```yaml
available_vendors: [cursor, antigravity, claude, codex]
agents:
  analyst:     { agent: cursor,      effort: high }
  interrogator:{ agent: antigravity, effort: high }
  developer:
    rotation: [cursor, antigravity, claude, codex]
review_policy:
  reviewer_must_differ_by: vendor
```

## Правило выбора ревьюера

Кольцо по приоритету пула (если YAML-карта не задаёт иное среди available):

```
author = cursor       -> reviewer = antigravity
author = antigravity  -> reviewer = claude
author = claude       -> reviewer = codex
author = codex        -> reviewer = cursor
```

Выбор: `uv run factory pick-reviewer <project> --task <task_id>`.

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

Если воркеру что-то неясно, он не додумывает, а задаёт вопрос через `orca orchestration ask`. Coordinator отвечает сам, если ответ есть в спеке, или поднимает вопрос человеку через gate — **не** через чат воркера.
