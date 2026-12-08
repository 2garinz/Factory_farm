# 06. Структура репозитория и шаблоны артефактов

## Структура

```text
Factory_farm/
├── AGENTS.md                      # общие правила для всех агентов в репо
├── docs/plan/                     # этот план
├── factory/
│   ├── pipeline.yaml              # стадии, гейты, лимиты, роли -> агенты/модели
│   ├── roles/                     # промпты ролей
│   │   ├── coordinator.md
│   │   ├── analyst.md
│   │   ├── interrogator.md        # grill-me
│   │   ├── ui_designer.md         # M11: варианты UI + G-UI
│   │   ├── architect.md
│   │   ├── design_reviewer.md
│   │   ├── planner.md
│   │   ├── developer.md
│   │   ├── reviewer.md
│   │   ├── qa.md
│   │   ├── auditor.md
│   │   └── reporter.md
│   ├── templates/                 # шаблоны артефактов (ниже)
│   ├── cli/                       # factory CLI (Python + Typer)
│   ├── board/                     # Dev Flow graph + Columns + Pipeline UI, hub, SSE
│   └── tests/                     # тесты самой фабрики (lint, trace, state machine)
└── projects/                      # gitignored в фабрике; каждая папка = отдельный git-репо
    └── coffee-memory/             # `factory init` → git init + gh repo create/push
        ├── .git/
        ├── README.md
        ├── .gitignore
        ├── .sdd/                  # brief, spec, design, tasks, reviews, reports
        ├── src/                   # код продукта
        └── tests/                 # автотесты продукта
```

Каждый продукт — **отдельный GitHub-репозиторий** (код + `.sdd` + тесты). Фабрика оркестрирует снаружи; `uv run factory init <slug>` создаёт локальную папку и сразу публикует репо (`--no-remote` / `FACTORY_SKIP_GITHUB=1` для локальных прогонов; `factory repo ensure|publish` для миграции).

После G1 при изменениях UI Coordinator запускает [UI Designer](11-ui-approval.md). Артефакты ревизии — `.sdd/ui/r<N>/` (`index.html`, варианты, `manifest.json` по шаблону `factory/templates/ui-manifest.json`). Решение человека — `.sdd/ui/decisions/<gate-id>.json` и поле `ui_approval` в `state.json`.

## Шаблон `01-spec.md`

```markdown
# Spec: <product> v<N>
## 1. Контекст и цели
## 2. Персоны
## 3. Функциональные требования
### REQ-001 <название>  [MUST]
Описание.
- AC-001.1 Given ... When ... Then ...
- AC-001.2 Given ... When ... Then ...
## 4. Нефункциональные требования
### NFR-001 <название> — измеримый критерий
## 5. Вне рамок
## 6. Допущения
## 7. Глоссарий
## 8. Changelog (по раундам grill-me)
```

## Шаблон `02-questions.md` (grill-me)

```markdown
# Grill-me: раунд 1   (Interrogator: codex)
| ID | REQ | Важность | Вопрос | Рекомендуемый ответ | Если не ответить |
|----|-----|----------|--------|---------------------|------------------|
| Q-001 | REQ-003 | blocker | Клиент идентифицируется по телефону или по QR? | По телефону, QR в v2 | Невозможно спроектировать модель Customer |

## Ответы человека
- Q-001: ок / <свой ответ>
```

## Шаблон `04-tasks.yaml`

```yaml
epics:
  - id: E-03
    title: Избранные рецепты
    reqs: [REQ-007, REQ-008]
    tasks:
      - id: T-014
        title: Сохранение рецепта как избранного
        reqs: [REQ-007]
        acs: [AC-007.1, AC-007.2]
        size: M
        deps: [T-009]
        owns: ["src/recipes/**", "tests/recipes/**"]
        dod: ["тесты AC зелёные", "lint ok", "ревью approve"]
        subtasks:
          - { id: T-014.1, title: "Модель и миграция Favorite" }
          - { id: T-014.2, title: "API POST/DELETE /favorites" }
          - { id: T-014.3, title: "UI: звёздочка на карточке рецепта" }
```

## Шаблон ревью `reviews/<task>-r<N>.md`

```markdown
# Review T-014 round 2 — reviewer: codex, author: claude
Verdict: approve | changes_requested
## Соответствие AC
- AC-007.1: ✅ тест tests/recipes/test_favorite.py::test_add
- AC-007.2: ❌ нет проверки дубля
## Замечания
- [blocking] ...
- [nit] ...
```

## QA checklist + test report

- Шаблон чеклиста: `factory/templates/qa-checklist.md` → `.sdd/reports/qa-checklist.md` (пишется **до** прогона; все MUST AC/NFR).
- Шаблон отчёта: `factory/templates/test-report.md` → `.sdd/reports/test-report.md` (после исполнения, со ссылками на `CHK-*`).

## Шаблон `final-report.md`

```markdown
# Final report: Coffee Memory v0.1.0
## Итог (1 абзац)
## Как запустить
## Скриншоты / демо
## Матрица трассируемости   (REQ | AC | задачи | тесты | статус)
## Метрики прогона
| Стадия | Длительность | Агентов | Кругов | Стоимость |
## Качество: тесты, покрытие, найденные баги по стадиям
## Отклонения от спеки и принятые допущения
## Известные ограничения / следующий шаг
```
