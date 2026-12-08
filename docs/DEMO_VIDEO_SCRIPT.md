# Factory Farm — Portfolio Demo Video Script (`3:30–4:00`)

> **Format:** 5-scene live walkthrough + replay demo showcasing **Factory Farm** (Orca-orchestrated multi-agent SDD factory) building **Coffee Memory MVP** end-to-end.
>
> **Languages:** Full ready-to-read **EN** and **RU** voiceover tracks timed for ~130–145 words/minute (`3 min 45 sec` target runtime).

---

## Pre-Recording OBS & Screen-Recording Checklist

### 1. Display & OBS Studio Setup
- [ ] **Resolution & Frame Rate:** `1920x1080` (`16:9`), `30 fps` (or `60 fps` for smooth Kanban animations), lossless/high-bitrate MP4/MKV (`CRF 16–18` or `12–18 Mbps` CBR).
- [ ] **Font & Browser Zoom:** Terminal font `15–16 pt` (`JetBrains Mono` / `Cascadia Code`); browser zoom `110%` so `REQ-xxx` badges, Kanban cards, and tablet buttons read effortlessly on LinkedIn/YouTube/Upwork players.
- [ ] **Audio Check:** Dedicated mic (`-12 dB` to `-6 dB` peaks), noise suppression enabled, 5-second room-tone test playback before recording.
- [ ] **Desktop Hygiene:** Close notifications (Windows Focus Assist ON), hide unrelated bookmarks/tabs, clear terminal scrollback (`cls`).

### 2. Pre-Flight Environment Commands (PowerShell)
Run these in **3 separate terminal tabs** before pressing Record:

```powershell
# Terminal A (Repo root — Factory CLI & SDD verification)
cd D:\Programing\farm\Factory_farm
uv run factory board export coffee-memory
uv run factory board serve coffee-memory --port 8765
# Opens live Kanban + SSE at http://127.0.0.1:8765/
# Exported standalone offline HTML: projects/coffee-memory/.sdd/board-snapshot.html
```

```powershell
# Terminal B (Product server — Coffee Memory Node 24 app)
cd D:\Programing\farm\Factory_farm\projects\coffee-memory
npm install
npm run dev
# Runs Coffee Memory at http://localhost:3000/ (Barista PIN: 1234, Admin PIN: 9999)
```

```powershell
# Terminal C (Clean demo shell for live commands: lint, trace, git log, tests)
cd D:\Programing\farm\Factory_farm
cls
```

### 3. Browser Tabs Ready (in order)
1. **Tab 1:** VS Code / Editor showing `projects/coffee-memory/.sdd/00-brief.md` and `README.md` (with SDD pipeline Mermaid diagram).
2. **Tab 2:** VS Code split view: `projects/coffee-memory/.sdd/01-spec.md` (v2.0) + `projects/coffee-memory/.sdd/02-questions.md` (Codex Grill-me blockers).
3. **Tab 3:** Live Kanban Board `http://127.0.0.1:8765/` (or offline `projects/coffee-memory/.sdd/board-snapshot.html`).
4. **Tab 4:** Coffee Memory Tablet UI `http://localhost:3000/` (DevTools responsive bar set to `1024x768` tablet, plus a second tab/window sized to `390x844` mobile ready for `/my/<token>`).
5. **Tab 5:** Final Delivery Report `projects/coffee-memory/.sdd/reports/final-report.html`.

---

## Scene Breakdown (0:00 – 4:00)

---

### Scene 1 (0:00 – 0:40) — Hook & Problem: Why Single-Prompt Coding Fails on Client Projects

- **Duration:** `40s`
- **Visual Cues & Screen Actions:**
  - `0:00–0:15`: Show split screen: generic chat prompt failing vs **Factory Farm** `README.md` 10-stage SDD pipeline diagram (`0. Intake -> 9. Report`).
  - `0:15–0:30`: Switch to `projects/coffee-memory/.sdd/00-brief.md` — highlight the raw client message (3-location coffee chain, tablet counter speed, one-tap *"as usual"*, read-only guest recipe link, 152-FZ/GDPR consent, tight MVP budget).
  - `0:30–0:40`: Quick pan over `factory/pipeline.yaml` showing the three competing AI vendors (**Claude**, **Codex/GPT**, **Google Gemini**) orchestrated via **Orca**.

#### Voiceover — EN
> "Ask a single AI chat window to build a client MVP, and it guesses the edge cases, skips security boundaries, and marks its own homework.
>
> So I built **Factory Farm** — an autonomous, Spec-Driven multi-agent software factory orchestrated with **Orca**, where **Claude**, **OpenAI Codex**, and **Google Gemini** collaborate across ten deterministic stages.
>
> Take this real client brief: **Coffee Memory** — a three-location coffee chain that needed a counter tablet app to recall regulars' recipes in one tap, share read-only drink links with guests, and stay compliant with personal data erasure laws — on a lean MVP budget. Let's watch how the factory built it."

#### Voiceover — RU
> «Если попросить одну нейросеть в чате написать MVP для заказчика, она додумает требования за вас, забудет про безопасность и сама себя похвалит.
>
> Поэтому я построил **Factory Farm** — мультиагентную фабрику разработки по методологии **Spec-Driven Development** на оркестраторе **Orca**, где **Claude**, **Codex** и **Google Gemini** работают по детерминированному пайплайну из десяти стадий.
>
> Вот реальный бриф заказчика — **Coffee Memory**: сеть из трёх кофеен хочет за секунду находить гостя на планшете, повторять заказ «как обычно» в один клик, отдавать клиенту read-only ссылку на рецепты и удалять персональные данные по 152-ФЗ. Посмотрим, как фабрика прошла путь от брифа до релиза».

---

### Scene 2 (0:40 – 1:30) — Grill-me & Spec Lock (`01-spec.md` -> `02-questions.md` -> `v2.0`)

- **Duration:** `50s`
- **Visual Cues & Screen Actions:**
  - `0:40–0:55`: Open `projects/coffee-memory/.sdd/01-spec.md` — scroll quickly over `REQ-001..REQ-010` (`[MUST]`/`[SHOULD]`, `AC-xxx.y` `Given/When/Then`, `NFR-001..NFR-004`).
  - `0:55–1:15`: Switch to `projects/coffee-memory/.sdd/02-questions.md` — highlight `Grill-me: раунд 1 (Interrogator: codex)` and the **5 blocker questions** caught before any code existed (`Q-001` E.164 phone uniqueness & post-erasure reuse, `Q-002` hybrid PD erasure `ON DELETE SET NULL` + PII snapshot stripping, `Q-003` missing `is_usual` -> `409 USUAL_RECIPE_NOT_SET`, `Q-005` zero-PII `/my/<token>` allowlist + token rotation, `Q-006` signed `HttpOnly` cookie PIN auth rejecting forged `x-role`).
  - `1:15–1:30`: In Terminal C, run spec linter to prove `v2.0` spec lock:
    ```powershell
    uv run factory lint spec coffee-memory
    ```
    Highlight output: `0` errors, `0` warnings, `10` REQs, `36` ACs, `4` NFRs, Gate `G1` locked.

#### Voiceover — EN
> "Stage 1 starts with **Claude** drafting `01-spec.md` — ten formal requirements with `Given / When / Then` acceptance criteria.
>
> Before a single line of code is written, Stage 2 triggers **Grill-me**: an independent **Codex** Interrogator attacks the spec. On Coffee Memory, Codex caught **eight ambiguities including five critical blockers**: What happens if a guest has no 'usual' drink yet? Should deleting personal data cascade-wipe cafe analytics or anonymize order snapshots? And how do we prevent a spoofed `x-role` header from granting Admin rights?
>
> Those answers loop back into **v2.0** of the spec, locked by Gate **G1** and validated deterministically with `factory lint spec` — ten requirements, thirty-six acceptance criteria, zero ambiguity."

#### Voiceover — RU
> «На первой стадии **Claude** оформляет `01-spec.md` — десять требований с формальными критериями приёмки `Given / When / Then`.
>
> И до первой строчки кода запускается стадия **Grill-me**: независимый агент **Codex** ищет дыры в спеке. На пилоте Coffee Memory он поймал **восемь нестыковок, включая пять блокеров**: что делать, если у гостя ещё нет напитка «как обычно»? Удалять ли заказы при отзыве ПДн или обезличивать снимок рецепта? И как защитить права администратора от подделки заголовка `x-role`?
>
> Ответы фиксируются в **Gate G1**, спека обновляется до версии **2.0** и проходит жёсткую проверку `factory lint spec`: десять требований, тридцать шесть критериев приёмки и ноль белых пятен».

---

### Scene 3 (1:30 – 2:30) — Live Kanban **▶ Replay Run** & Cross-Vendor Worktree Execution

- **Duration:** `60s`
- **Visual Cues & Screen Actions:**
  - `1:30–1:42`: Open Browser Tab 3 (`http://127.0.0.1:8765/` from `uv run factory board serve coffee-memory` or offline `board-snapshot.html`). Click **`▶ Replay Run`** in the top header bar, switch speed to **`2×`** (or **`4×`**) so viewers see the Replay Control Bar (`Play/Pause`, `⏮`, `◀`, `▶`, speed, scrubber, caption bar).
  - `1:42–1:55`: Watch Step `24` (`plan_synced_to_orca`) reveal `E-01..E-04` and `T-001..T-008` in `Ready`/`Backlog` with `0/M` subtasks, then Steps `27–40` move parallel developer streams across **10 Kanban columns** (Claude Amber, Codex Green, Gemini Blue), with `.card-replay-active` glowing on each moving card.
  - `1:55–2:15`: Pause or scrub to **Step 58** (`T-003`, `T-005`, `T-006` bouncing to **`Changes Requested`**) -> then step forward to **Steps 62–67** (`R2 Approve -> Done`). Pause on `T-006`, click **`REQ-006`** pill to open the **REQ Modal** (`Given/When/Then` + test links), close it, click **`T-006`** card to open the **Card Drawer**, and click **`reviews/T-006-r1.md`** to preview Claude's Round 1 cross-vendor review catching real UI/state bugs in Gemini's code!
  - `2:15–2:30`: Switch to Terminal C and run:
    ```powershell
    git log --oneline --graph -n 10
    ```
    Point out the layered commit graph (`f5843f4 -> a481bcd -> 3cc4d09 -> 1832742 -> 49bebeb -> 3cd443c`), and mention how parallel Orca child worktrees (`--worktree new-child --name task-<id>`) isolate file-ownership `owns` globs before merging cleanly back to `main`. *(If showcasing a secondary multi-branch demo repo like `todo-focus` alongside `coffee-memory`, briefly show its `git log --graph` worktree merges here.)*

#### Voiceover — EN
> "Now let's watch the entire run unfold using the board's built-in **Replay Run** mode — working live via SSE or from a single self-contained `board-snapshot.html`.
>
> At Step 24, **Gemini**'s task plan syncs to Orca, populating Ready and Backlog with zero-of-N subtasks. Foundation tasks run first, then three parallel streams — **Codex**, **Gemini**, and **Claude** — build the API, tablet SPA, and Docker packaging concurrently inside isolated `owns` boundaries.
>
> Now watch Stage 6 — mandatory **cross-vendor review**, where `author != reviewer`. Five tasks pass Round 1, while **T-003**, **T-005**, and **T-006** bounce to **Changes Requested**. Let's click **REQ-006** to inspect its exact acceptance criteria, then open **T-006**'s drawer and preview `reviews/T-006-r1.md`: **Claude** caught three real defects in **Gemini**'s tablet UI — including a modal trap on session expiry and an undo state mismatch — all fixed and approved in Round 2. Every task runs isolated and lands cleanly on `main`."

#### Voiceover — RU
> «Теперь включим режим **Replay Run** прямо на Канбан-доске — он работает как на живом SSE-сервере, так и в автономном `board-snapshot.html`.
>
> На 24-м шаге декомпозиция от **Gemini** синхронизируется с Orca, и задачи появляются с нулевым прогрессом подзадач. После базового слоя стартуют три параллельных потока: **Codex**, **Gemini** и **Claude** одновременно пишут API, SPA-интерфейс и Docker-сборку в изолированных зонах владения `owns`.
>
> На 6-й стадии срабатывает **строгое кросс-модельное ревью** (`author != reviewer`). Пять задач проходят с первого раза, а **T-003**, **T-005** и **T-006** возвращаются в **Changes Requested**. Откроем **REQ-006** в модальном окне, а затем в карточке **T-006** откроем отчёт `reviews/T-006-r1.md`: **Claude** поймал у **Gemini** три реальных блокирующих бага — включая перекрытие экрана логина модалкой и сбой счётчика при отмене заказа. Все правки уходят во второй раунд и попадают в `main»`.

---

### Scene 4 (2:30 – 3:20) — Working Product Demo (`Coffee Memory` Tablet UI, 1-Click Repeat, 10s Undo, `/my/<token>`, Tests)

- **Duration:** `50s`
- **Visual Cues & Screen Actions:**
  - `2:30–2:42`: Switch to Browser Tab 4 (`http://localhost:3000/`, `1024x768` tablet view). Enter Barista PIN `1234`, select active cafe (`Кофейня №1 — Чистые пруды`), reload (`F5`) briefly to show `localStorage` persistence, and search by 4 phone digits (`4567` or guest name).
  - `2:42–2:58`: Click **"Повторить как обычно"** (1 click!) -> order toast appears with **10-second Undo countdown** (`Отменить заказ`). Click Undo within 10s (show order count roll back) -> then repeat again cleanly so an active order records.
  - `2:58–3:10`: Open the guest's **QR / Share Link** modal, copy `/my/<token>`, open in the `390x844` mobile browser view -> point out **read-only drink cards**, deterministic order (`is_usual` first), and **zero PII** (no phone number, no staff notes, no order history).
  - `3:10–3:20`: Switch to Terminal C and run the full automated Coffee Memory verification suite (unit, DB 5k benchmark, API, UI DOM, and real TCP HTTP + disk SQLite E2E; or run a Playwright browser script if demonstrating live Chromium):
    ```powershell
    cd D:\Programing\farm\Factory_farm\projects\coffee-memory
    npm test
    ```
    Highlight `14 test files`, `70/70 tests passed`, `94.54%` statement coverage, and `0.663 ms` p95 search on `5,000` guests.

#### Voiceover — EN
> "Now let's test the shipped product at `localhost:3000`. A barista logs in with a PIN backed by `scrypt` and signed `HttpOnly` cookies, picks Shop #1 — which persists across `F5` — and searches a guest by their last four phone digits in under a millisecond.
>
> One tap on **'Repeat as usual'** logs the order and triggers a **ten-second soft-undo window** for rush-hour misclicks. Tap Undo, and the counter rolls back cleanly.
>
> From the same profile, the barista pulls up a pure-JS SVG QR code. Opening `/my/<token>` on a phone gives the customer their saved drink cards — **completely read-only, with zero phone numbers, internal notes, or order history leaked**.
>
> And behind it sits the full automated test run: **70 out of 70 tests green across 14 files**, covering real TCP HTTP end-to-end flows, a 5,000-guest SQLite benchmark at `0.663 milliseconds` p95, and **94.5% code coverage**."

#### Voiceover — RU
> «Проверим готовый продукт на `localhost:3000`. Бариста входит по PIN-коду через `scrypt` и подписанную `HttpOnly`-куку, выбирает кофейню №1 — выбор переживает `F5` — и мгновенно находит гостя по четырём цифрам телефона.
>
> Одно нажатие на **«Повторить как обычно»** создаёт заказ и запускает **10-секундное окно отмены** от случайных мискликов в час пик. Отмена моментально откатывает счётчик.
>
> Здесь же генерируется QR-код для гостя: по мобильной ссылке `/my/<token>` клиент видит только своё имя и рецепты в режиме **read-only** — без утечки телефона, заметок или истории визитов.
>
> Всё это подтверждено прогоном автотестов: **70 из 70 тестов в 14 файлах**, включая реальный TCP HTTP E2E и бенчмарк на 5 000 гостей с откликом `0.663 миллисекунды` p95 при покрытии **94.5%**».

---

### Scene 5 (3:20 – 4:00) — SDD Audit, Deterministic Traceability & Freelance Client CTA

- **Duration:** `40s`
- **Visual Cues & Screen Actions:**
  - `3:20–3:35`: In Terminal C (at repo root `D:\Programing\farm\Factory_farm`), run deterministic traceability & metrics:
    ```powershell
    cd D:\Programing\farm\Factory_farm
    uv run factory trace coffee-memory --strict
    ```
    Highlight: `8/8 MUST` passed, `10/10` total REQs, `36/36` ACs, `4/4` NFRs, `0` missing, `0` failed.
  - `3:35–3:50`: Open Browser Tab 5 (`projects/coffee-memory/.sdd/reports/final-report.html`) — scroll briefly over the Executive Summary, Traceability Matrix, Cross-Vendor Defect Matrix (`T-003`, `T-005`, `T-006`), and Run Metrics (`0` QA defects, `Verdict: compliant`).
  - `3:50–4:00`: Hold on clean split card / closing slide (`Factory Farm` + contact CTA).

#### Voiceover — EN
> "Finally, Stage 8 runs an independent **Codex SDD Audit** plus deterministic traceability via `factory trace --strict`.
>
> Every single requirement is verified: **8 out of 8 MUST requirements**, **10 out of 10 total**, **36 acceptance criteria**, **94.5% test coverage**, zero scope creep, and zero unverified claims. And Stage 9 packages everything into `final-report.html` — complete with metrics, review history, and Docker deployment instructions.
>
> If you want an MVP shipped with **real specifications, multi-model code reviews, and verifiable test proof** instead of fragile prototypes — reach out, and let's build your product through Factory Farm."

#### Voiceover — RU
> «На финальной стадии **Codex** проводит независимый SDD-аудит, а команда `factory trace --strict` детерминированно сверяет спеку с кодом и тестами.
>
> Итог: **8 из 8 MUST-требований**, **10 из 10 всего**, **36 критериев приёмки**, **94.5% покрытия**, ноль отклонений от ТЗ и ноль скрытых багов. На 9-й стадии фабрика собирает готовый `final-report.html` для заказчика со всей трассируемостью, метриками и Docker-доставкой.
>
> Если вам нужен MVP не на уровне «сгенерированного прототипа», а с жёсткой спецификацией, кросс-модельным ревью и доказанным качеством — пишите, запустим ваш проект через **Factory Farm**».

---

## Quick Timing Reference

| Scene | Time | Core Visual Proof | Key Numbers Mentioned |
|---|---|---|---|
| **1. Hook & Problem** | `0:00–0:40` | Pipeline diagram + `00-brief.md` | `10` stages, `3` AI vendors (`Claude`, `Codex`, `Gemini`) |
| **2. Grill-me & Spec Lock** | `0:40–1:30` | `01-spec.md` + `02-questions.md` + `lint spec` | `5` blockers (`8` total questions), `10` REQs, `36` ACs |
| **3. Kanban ▶ Replay Run** | `1:30–2:30` | Replay bar + `T-003`/`T-005`/`T-006` R2 + `reviews/T-006-r1.md` + `git log --graph` | `10` columns, `3` tasks bounced & fixed, `author != reviewer` |
| **4. Product Demo** | `2:30–3:20` | Tablet SPA (`localhost:3000`) + 10s Undo + `/my/<token>` + `npm test` | `< 1 ms` (`0.663 ms` p95), `70/70` tests, `94.5%` coverage |
| **5. Audit & Final Report** | `3:20–4:00` | `factory trace --strict` + `final-report.html` + CTA | `8/8 MUST` (`10/10` total), `0` gaps, `compliant` |
