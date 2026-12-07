# 09. Роадмап реализации фабрики

Оценки даны для одного человека с помощью агентов, в рабочих днях.

| Этап | Что делаем | Оценка | Definition of Done |
|---|---|---|---|
| **M0. Каркас** | Структура репо, `AGENTS.md`, `pipeline.yaml`, шаблоны артефактов, промпты 10 ролей (черновики) | 1–2 д | Шаблоны и роли в репо, ревью промптов |
| **M1. CLI ядро** | `factory init`, стейт-машина стадий, `state.json`, `events.jsonl`, `lint spec`, `lint tasks`, тесты CLI | 2 д | `pytest` зелёный, lint ловит заготовленные ошибки |
| **M2. Spec + Grill-me через Orca** | Coordinator playbook для стадий 0–2, запуск Analyst (claude) и Interrogator (codex), гейт G1 через `gate-create` | 2 д | На брифе Coffee Memory получены spec + questions, гейт утверждён |
| **M3. Design + Decompose** | Architect, Design Reviewer, Planner; `plan-to-orca` (Task DAG с `--parent` / `--deps`) | 2 д | В Orca есть DAG задач и сабтасков, lint tasks ок |
| **M4. Доска v0** | `board sync` + статический HTML (вариант C) | 1 д | Карточки видны и обновляются при изменении задач |
| **M5. Implement + Review** | Цикл ready → worker-start в `new-child` worktree, ротация вендоров, `pick-reviewer`, циклы `send`, мерж, CI | 3–4 д | 3+ задачи прошли путь dev → review → merge автоматически |
| **M6. QA + SDD audit** | QA-агент + Playwright, `factory trace`, Auditor, gap/bug-карточки | 2–3 д | Матрица собрана, аудит находит заранее подложенный пробел |
| **M7. Report + метрики** | `factory metrics`, Reporter, HTML-отчёт | 1–2 д | Отчёт по шаблону с реальными цифрами |
| **M8. Полный прогон Coffee Memory** | Прогон от брифа до G3, исправление фабрики (не продукта!) по ходу | 3–5 д | Критерии S1–S6 из [01](01-vision-and-scope.md) выполнены |
| **M9. Доска v1 + портфолио** | React UI (вариант A), зеркало в GitHub Projects, видео, кейс-стади, README | 3–4 д | Видео и публичный репо готовы |
| **M10. Второй прогон** | Маленький бриф (TODO / бронирование) без правок кода фабрики | 1–2 д | Критерий S7 |

**Итого:** ~3–5 недель неполного дня.

## Порядок и параллельность

```mermaid
flowchart LR
    M0 --> M1 --> M2 --> M3 --> M5 --> M6 --> M7 --> M8 --> M9 --> M10
    M1 --> M4
    M4 --> M5
```

Доску (M4) делаем рано: дальше она служит инструментом отладки самой фабрики.

## Ближайшие шаги (предлагаю начать с них)

1. Ответить на открытые вопросы из [10-risks-and-open-questions.md](10-risks-and-open-questions.md).
2. M0: каркас репо, `pipeline.yaml`, шаблоны, промпты ролей.
3. M1: CLI ядро с тестами.
4. Проверочный мини-прогон стадий 0–2 на брифе Coffee Memory: самый быстрый способ увидеть, работает ли идея.
