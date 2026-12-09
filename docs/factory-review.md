# Factory Farm — ревью реализации по плану

**8 декабря 2026 · четыре независимых среза (stages/Orca, git/review, quality/pilots, board/roadmap) · план [01–11](plan/README.md)**

**Вывод.** Каркас M0–M10 и два пилота (Coffee Memory, Todo Focus) в целом воспроизводят задуманный SDD-флоу. Жёсткая стейт-машина, cross-vendor merge gate, owns и доска с SSE/replay — сильные стороны. Полностью заявить «все критерии S1–S7 закрыты» нельзя: у Coffee Memory слабый S2 (git Author человека), нет демо-видео (S6/M9), merge не гоняет тесты сам, бюджет cost почти не собирается. **M11 (UI Designer + G-UI)** вшит в план и частично в CLI bookkeeping; полноценный runtime галереи ещё впереди.

## Срезы проверки

| Срез | Вердикт |
|---|---|
| Стадии / гейты / Orca | Стейт-машина с exit-checks, stale gate snapshots, dry-run/live и pinned review-task — да. Live-пилоты часто с `orca_gate_id: null`. `max_worker_failures` из YAML не применяется. |
| Review / owns / merge | Cross-vendor на pick → dispatch → merge; owns на commit+merge. Нет авто-rebase и прогона тестов внутри `factory merge`. Два пути worktree (Orca `new-child` vs `factory worktree`) не склеены. |
| Quality / S1–S7 / пилоты | Lint, trace, QA/audit/report работают. S1/S3/S4/S5/S7 убедительны; S2 (CM) и S6 (видео) — дыры. |
| Board / M0–M10 | Доска и портфолио-тексты готовы к демо. React/GH Projects из дословного DoD M9 не делались (vanilla + README честнее). |

## P1 — закрыть до следующего автономного прогона с UI или без

| # | Проблема | Evidence / проверка |
|---|---|---|
| 1 | `factory merge` требует rebase на актуальный `main`, но **не делает** rebase и **не гоняет тесты** сам | `factory/cli/git_ops.py`; план [04](plan/04-orca-orchestration.md) |
| 2 | Worktree: Orca `new-child` и `factory worktree create` — разные имена/пути; dispatch не вызывает factory worktree | `orca_client.py` vs `git_ops.py` |
| 3 | Reviewer dispatch по умолчанию тоже `new-child`, playbook требует `current` | `orca_client.py` / `coordinator.md` |
| 4 | Live-гейты пилотов без Orca gate ID — локальный `--approve` обходит `gate-create` | `projects/*/ .sdd/state.json` → `orca_gate_id: null` |
| 5 | M11: без `factory ui skip <project>` / `approve <project>` новый прогон с `ui_approval.status=pending` не пустит в Design; полный G-UI runtime ещё не готов | [11-ui-approval.md](plan/11-ui-approval.md), `factory/cli/ui_approval.py` |

## P2 — достоверность процесса

| Пробел | Заметка |
|---|---|
| `CIRCULAR_REVIEW_MAP` захардкожен в `models.py`, YAML не SSOT | Смена карты в `pipeline.yaml` не меняет `pick-reviewer` |
| Бюджет USD: пороги есть, сбор cost на dispatch — нет | Metrics/report часто показывают 0 |
| Grill-me: round-limit → assumptions в коде не как в плане | Exit требует 0 blockers |
| Trace: NFR и coverage вне CLI matrix; возможен double-count Vitest+JUnit | См. audit Coffee Memory |
| Final-report MD-генератор беднее шаблона | Todo Focus тоньше Coffee Memory narrative |
| `board serve` не включает live Orca sync сам | Нужен параллельный `board sync --watch --live` |
| S2 Coffee Memory | Product commits Author `2garinz`, не Factory Developer |
| S6 / M9 видео | Есть `DEMO_VIDEO_SCRIPT.md`, нет файла записи в репо |

## Что совпадает с планом хорошо

- 11 стадий, loopbacks с caps, per-task CR limit, G1–G3 snapshots.
- Dry-run vs live Orca, DAG `--parent/--deps`, `max_parallel_workers: 4`.
- Owns lint (overlap) + enforce на commit/merge; stale approve при смене SHA.
- Оба пилота: lint spec/tasks, trace MUST, audit compliant, G3 + теги релизов.
- S7: Todo Focus без правок `factory/` относительно baseline прогона.
- Доска: **Dev Flow** graph (топология `02-sdd-flow.md` + карточки на узлах), Columns toggle, Pipeline graph (G1/G-UI/G2/G3 + UI-ветка), SSE, Replay, Metrics, hub `factory start`; board sync больше не затирает concurrent gate в `state.json` (покрыто тестом).

## Критерии S1–S7

| ID | Статус | Кратко |
|---|---|---|
| S1 | Pass | Оба пилота: brief → report + артефакты |
| S2 | Partial | Todo Focus ок; Coffee Memory — human Author в git |
| S3 | Pass | MUST покрыты в пересобранных матрицах |
| S4 | Pass* | По QA-отчётам ≥80%; CLI coverage не enforce |
| S5 | Pass | Ревью с разными вендорами в артефактах |
| S6 | Partial | Доска + скрипт; нет видеофайла |
| S7 | Pass | Второй бриф без правок фабрики |

## Дорожная карта M0–M10 + M11

| Этап | Состояние |
|---|---|
| M0–M1 | Done (роли, шаблоны, CLI, тесты) |
| M2–M5 | Partial — пилоты прошли; live gate ID / merge-tests / worktree glue |
| M6–M7 | Partial — QA/audit/report есть; planted-gap и cost — слабо |
| M8 | Partial — CM прогон есть; S2/S6 |
| M9 | Partial — Dev Flow/Pipeline graph board + hub + README/CASE_STUDY; нет видео/GH Projects |
| M10 | Done — Todo Focus / S7 |
| **M11** | **В плане и bookkeeping** — роль `ui_designer`, `factory ui *`, блок Design при pending; галерея + Orca G-UI + lint `ui_ref` — дальше |

## Порядок работ

1. Склеить worktree-пути и починить merge (rebase + tests) / reviewer `current`.
2. Требовать Orca gate receipt на live G1–G3.
3. Довести M11 по сценариям из [11-ui-approval.md](plan/11-ui-approval.md) (API skip + UI approve на одном брифе).
4. Для портфолио: агентная атрибуция на CM или явная оговорка; записать демо-видео.
