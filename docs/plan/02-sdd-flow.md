# 02. Флоу фабрики по SDD

Главный принцип SDD: **спецификация — источник истины**. Код, тесты и отчёт выводятся из неё и проверяются против неё. У каждого требования есть ID (`REQ-012`), и этот ID проходит через дизайн, задачи, коммиты, тесты и отчёт.

Narrative stages 0–9 (+3a Design Review) map to `factory/pipeline.yaml` / `STAGES` indexes 0–10 (`intake` … `report`).

## Общая схема

Ветка 2a и G-UI — [контракт M11](11-ui-approval.md). В CLI уже есть bookkeeping (`factory ui …`); Design блокируется при `ui_approval` = `null` / `pending` / `rejected` / `needs_revision`. Полная галерея, Orca G-UI и lint `ui_ref` — в очереди реализации.

```mermaid
flowchart TD
    S0["0. Intake: бриф"] --> S1["1. Spec: черновик спецификации"]
    S1 --> S2["2. Grill-me: допрос спеки"]
    S2 -->|"вопросы к человеку"| HQ{{"Человек отвечает"}}
    HQ --> S1
    S2 -->|"блокеров нет"| G1{{"G1: человек утверждает спеку"}}
    G1 --> UI{"Затронут UI?"}
    UI -->|Нет| S3["3. Design: архитектура, контракты, ADR"]
    UI -->|Да| UX["2a. UI Designer готовит варианты"]
    UX --> UR["Независимое ревью вариантов"]
    UR -->|Замечания| UX
    UR -->|Готово| GU{{"G-UI · выбор человека"}}
    GU -->|Доработать| UX
    GU -->|Выбор утверждён| S3
    GU -->|Отклонить все| H["Needs Human"]
    S3 --> S3R["3a. Design review: другая модель"]
    S3R -->|"замечания"| S3
    S3R --> G2{{"G2: утверждение дизайна, опционально"}}
    G2 --> S4["4. Decompose: эпики, задачи, сабтаски"]
    S4 --> S5["5. Implement: TDD, параллельные воркеры"]
    S5 --> S6["6. Code review: кросс-модельное"]
    S6 -->|"changes requested, до 3 раз"| S5
    S6 --> S7["7. QA: checklist-first, manual-ui / lean e2e"]
    S7 -->|"баг-карточки, max_loops 5"| S5
    S7 --> S8["8. SDD audit: проверка соответствия"]
    S8 -->|"gaps → implement"| S5
    S8 -->|"spec-change → spec"| S1
    S8 --> S9["9. Report: отчёт и релиз"]
    S9 --> G3{{"G3: приёмка человеком"}}
```

## Стадии подробно

### 0. Intake
- **Вход:** свободный текст брифа от человека (как от клиента на фрилансе). Человек общается **только с Coordinator** (единый хаб для брифа, ответов и гейтов G1/G-UI/G2/G3); воркеры никогда не общаются с человеком напрямую.
- **Кто:** Coordinator (из рабочего пула `available_vendors`; проверка `uv run factory vendors`, автоматическая проба `orca account list --json` + runtime fallback).
- **Выход:** `.sdd/00-brief.md`, нормализованный по шаблону (цель, пользователи, ограничения, сроки, стек, если задан).
- **Выход из стадии:** бриф сохранён, создан эпик-карточка на доске.

### 1. Spec
- **Кто:** Analyst (из `available_vendors`, preference `agents.analyst`).
- **Выход:** `.sdd/01-spec.md`:
  - контекст и цели, персоны;
  - функциональные требования `REQ-xxx` с приоритетом MoSCoW;
  - критерии приёмки к каждому REQ в формате **Given / When / Then** (`AC-xxx.y`);
  - нефункциональные требования `NFR-xxx` (производительность, безопасность, доступность);
  - глоссарий, допущения, вне рамок.
- **Выход из стадии:** spec-lint прошёл (у каждого REQ есть хотя бы один AC, нет дублей ID).

### 2. Grill-me (допрос спеки)
Аналог скилла grill-me. Отдельный агент **другого вендора** пытается сломать спеку.
- **Кто:** Interrogator (из `available_vendors`, preference `agents.interrogator`, строго ≠ vendor `Analyst`).
- **Что делает:** ищет двусмысленности, противоречия, пропущенные edge cases, неявные решения и непроверяемые критерии.
- **Выход:** `.sdd/02-questions.md`. Каждый вопрос содержит:
  - ID `Q-xxx`, связанный REQ;
  - важность: `blocker` / `important` / `nice-to-have`;
  - **рекомендуемый ответ**, чтобы человек мог просто написать «ок»;
  - последствия, если не ответить.
- **Цикл:** человек отвечает → Analyst обновляет спеку и пишет changelog → Interrogator делает новый раунд. Раунды идут, пока есть `blocker`. Максимум 3 раунда, дальше открытые вопросы фиксируются как допущения.
- **Гейт G1 (человек):** «Спека утверждена». Это решение реализовано через `orca orchestration gate-create`.

### 2a. UI Designer и G-UI (предложение)

После G1 Coordinator определяет по REQ и AC, появятся ли новые экраны или изменения видимого интерфейса. Для таких изменений [UI Designer](11-ui-approval.md) готовит сравнимые превью. После независимого ревью человек выбирает конкретный вариант и ревизию. Переход к стадии 3 закрыт, пока `ui_approval` = `null` / `pending` / `rejected` / `needs_revision` (нужны `skipped` или `approved`). Для задач без изменений UI — `uv run factory ui skip <project> --reason "..."` и прямой переход G1 → 3.

Architect ссылается на выбранную ревизию в `03-design.md`, Planner переносит ссылку в UI-задачи. Developer и Reviewer сверяются с ней, QA прикладывает сравнение с реализацией, Auditor проверяет связь с REQ и AC. G2 сохраняет отдельную функцию согласования архитектуры.

### 3. Design
- **Кто:** Architect (из `available_vendors`, preference `agents.architect`), Design Reviewer (из `available_vendors`, preference `agents.design_reviewer`, строго ≠ vendor `Architect` и `Analyst`).
- **Выход:** `.sdd/03-design.md`: стек, компоненты, модель данных, API-контракты (OpenAPI), структура папок, ADR по ключевым решениям, стратегия тестирования. Для каждого компонента указано, какие REQ он закрывает.
- **3a. Design review:** независимый Design Reviewer (другой вендор из `available_vendors`) проверяет, что каждый `MUST`-REQ имеет место в дизайне, нет оверинжиниринга, контракты консистентны.
- **G2 (опционально, настраивается):** утверждение человеком.

### 4. Decompose
- **Кто:** Planner (из `available_vendors`, preference `agents.planner`).
- **Выход:** `.sdd/04-tasks.yaml` с иерархией **Epic → Task → Subtask**:
  - каждая задача ссылается на REQ / AC;
  - у задачи есть зависимости (`deps`), размер (S/M/L), Definition of Done, список файлов-владений (чтобы параллельные воркеры не конфликтовали);
  - задача размера L обязана быть разбита на сабтаски.
- Coordinator превращает YAML в **Orca Task DAG** (`task-create --parent --deps`) и в карточки на доске.
- **Выход из стадии:** проверка, что каждый `MUST`-REQ покрыт хотя бы одной задачей и в графе нет циклов.

### 5. Implement
- **Кто:** Developer-воркеры. Модели чередуются по `developer_rotation` ∩ рабочий `available_vendors` (`uv run factory vendors`, с автоматическим runtime fallback при сбое `worker-start`).
- **Как:** каждая ready-задача запускается отдельным воркером в своём git-worktree (`--worktree new-child --name <slug>-<id>`, ветка `task/<slug>-<id>`). До 4 параллельно.
- **TDD:** сначала тесты из AC задачи, потом код. Коммиты в формате `feat(REQ-012): ...`.
- **Выход:** ветка `task/<slug>-<id>`, отчёт воркера (`worker_done`): что сделано, какие тесты добавлены, что не получилось.

### 6. Code review
- **Кто:** Reviewer **другого вендора, чем автор** (жёсткое правило).
- **Чек-лист:** соответствие AC, тесты осмысленные, нет секретов, читаемость, ошибки, безопасность, соответствие design.md.
- **Выход:** `.sdd/reviews/<task-id>-r<N>.md` с вердиктом `approve` / `changes_requested` и списком замечаний `blocking` / `nit`.
- **Цикл:** при `changes_requested` задача возвращается автору (`orca orchestration send`). Максимум 3 круга, потом эскалация человеку (карточка в `Needs Human`).
- При `approve` ветка мержится в `main` (Integrator / Coordinator), CI прогоняет тесты.

### 7. QA
- **Кто:** QA-агент (из `available_vendors`, preference `agents.qa`).
- **Разделение с Developer:** юнит-тесты **функций/модулей** пишет Developer на Implement. QA **не** покрывает отдельные функции юнитами.
- **Что (checklist-first, функциональность):**
  1. Пишет `.sdd/reports/qa-checklist.md` по всем `[MUST]` AC / NFR / smoke / негативам. Методы строк: `manual-ui` | `e2e` | `feature` (black-box сценарий фичи) | `measure` — не `unit`.
  2. Исполняет чеклист: проходит функциональность **руками через UI** и/или автоматизацией e2e; при API-only — feature-сценарии логики. **E2E lean:** все smoke + **2–3 главных негатива**. Юнит-сьют Developer только наблюдает (счётчики), не расширяет.
  3. Пишет `.sdd/reports/test-report.md` со ссылками на `CHK-*`.
- **Выход:** `qa-checklist.md` + `test-report.md`. Падение → баг → стадия 5. Auditor проверяет функциональные доказательства по MUST, не «только unit green».

### 8. SDD audit (проверка соответствия)
- **Кто:** Auditor (из `available_vendors`, preference `agents.auditor`, строго ≠ vendor `Analyst`, `Architect` и `Reporter`). Независимая модель, не писавшая код.
- **Что:** строит **матрицу трассируемости** REQ → AC → задачи → файлы → тесты → результат. Ищет:
  - требования без тестов;
  - код и фичи, которых нет в спеке (scope creep);
  - расхождения поведения с AC (drift);
  - нарушения NFR.
- **Выход:** `.sdd/reports/sdd-audit.md`, вердикт `compliant` / `gaps_found`. Пробелы (`gap`) → стадия 5 (`sdd_audit->implement`, max 2); `spec-change` → Analyst / спека (`sdd_audit->spec`, max 2).

### 9. Report
- **Кто:** Reporter (из `available_vendors`, preference `agents.reporter`) + Coordinator.
- **Выход:** `.sdd/reports/final-report.md` и HTML-версия:
  - что построено, как запустить, скриншоты;
  - матрица трассируемости;
  - метрики прогона: длительность по стадиям, число агентов и вызовов, стоимость, круги ревью, найденные баги по стадиям;
  - известные ограничения и что дальше.
- **G3 (человек):** приёмка. Тег релиза `v0.1.0`.

## Гейты и уровни автономности

| Гейт | Где | Режим `gated` | Режим `autonomous` |
|---|---|---|---|
| G1 | После grill-me | Человек утверждает | Авто, если нет `blocker`-вопросов (берутся рекомендуемые ответы) |
| G-UI (проект) | Только при изменениях UI, после 2a | Человек выбирает вариант | Человек выбирает вариант |
| G2 | После design review | Человек утверждает | Авто |
| G3 | После отчёта | Человек принимает | Человек принимает |
| Эскалация | 3 круга ревью / 2 падения воркера | Человек решает | Человек решает |

Режим задаётся в `factory/pipeline.yaml` (`autonomy.default: gated | autonomous`).

## Правила возврата (loopbacks)

| Откуда | Куда | Триггер | Лимит |
|---|---|---|---|
| Grill-me | Spec | Есть `blocker`-вопросы | 3 раунда |
| UI review / G-UI (проект) | UI Designer | Блокер или запрос правок | После двух возвратов — Needs Human |
| Design review | Design | Есть блокирующие замечания | 2 раунда |
| Code review | Implement | `changes_requested` | 3 круга на задачу |
| QA | Implement | Тест упал | `max_loops: 5` (баг-карточки; escalate / alert beyond) |
| SDD audit | Implement | Gap / drift in code or tests | 2 полных цикла |
| SDD audit | Spec | `spec-change` (scope creep / better-than-spec) | 2 полных цикла |

Если в коде найдено поведение, которое лучше спеки, Auditor не правит код молча. Он создаёт **change request к спеке**, и тот проходит через Analyst и человека. Спека остаётся источником истины.
