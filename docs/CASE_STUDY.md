# Case Study: Shipping a Production-Grade Multi-Location MVP via Spec-Driven Multi-Agent AI (`Factory Farm` x `Coffee Memory`)

> **RU / Краткое резюме для заказчиков:**
> Вместо хаотичной генерации кода одним промптом **Factory Farm** превращает идею в проверяемый продукт через 10-стадийный SDD-пайплайн с оркестрацией в **Orca** и тремя независимыми моделями (**Claude**, **GPT/Codex**, **Google Gemini**). На пилоте **Coffee Memory** (веб-приложение для сети из 3 кофеен на Node.js 24 + TypeScript + SQLite) фабрика ещё до написания кода сняла `8` архитектурных неоднозначностей (`Grill-me`), поймала `3` реальных блокирующих дефекта авторизации, утечки внутреннего ID и UI-состояния на кросс-модельном ревью (`author != reviewer`), достигла **`94.54%`** покрытия тестами (`70/70` тестов) и **`0.663 ms` p95** поиска на базе `5 000` гостей без единого бага на QA и SDD-аудите.

---

## 1. Client Problem & Constraints

A 3-location specialty coffee chain needed a pragmatic MVP (**Coffee Memory**) to eliminate counter bottlenecks and lost repeat-guest loyalty when baristas rotate across shops or miss custom drink preferences:

- **Speed at the counter:** Sub-150 ms guest search by last 4 phone digits or Cyrillic name (`>= 2` chars) on up to `5,000` guests, persistent active cafe selector (`localStorage`) on `768px–1366px` tablets, 1-click "Repeat Usual" ordering, and a `10-second` soft-undo safety net for rush-hour misclicks.
- **Zero-PII guest sharing:** Customers wanted read-only browser access (`/my/<share_token>`) via counter QR code without exposing phone numbers, staff notes, order history, or internal database IDs.
- **152-FZ / GDPR compliance & security:** Mandatory E.164 phone uniqueness, immutable `Consent Log`, signed `HttpOnly` cookie PIN auth (`Barista` vs `Admin` RBAC), and atomic Admin Personal Data erasure (`ON DELETE SET NULL` + PII snapshot sanitization + salted SHA-256 `Audit Log`).
- **Budget & deployment simplicity:** Zero native C++ addons (`node-gyp` / `better-sqlite3` issues on Windows & slim containers) — built cleanly on Node.js `24` built-in `node:sqlite` (`DatabaseSync` WAL), Hono, and `node:crypto`.

---

## 2. Multi-Agent SDD Approach (Orca + `Claude` / `Codex` / `Gemini`)

Rather than prompting a single chat window to "build an app", **Factory Farm** orchestrated Orca Run `run_7394c0c6281d` across **10 deterministic stages**:

1. **Specification as Single Source of Truth (`01-spec.md`):** Strict `REQ-xxx [MUST|SHOULD]`, `AC-xxx.y` Given/When/Then criteria, and numeric `NFR-xxx` targets enforced by `uv run factory lint spec`.
2. **Pre-Code Interrogation (`Stage 2: Grill-me`):** An independent `codex` Interrogator challenged `claude`'s spec before architecture or coding began.
3. **Architecture & Cross-Vendor Design Review (`Stages 3–3a`):** `claude` designed the layered Node 24 + `node:sqlite` + Hono monolith (`03-design.md`), and `antigravity` (Gemini) audited ADRs, security invariants, and parallel file-ownership boundaries.
4. **DAG Decomposition & Isolated Worktrees (`Stages 4–5`):** `antigravity` decomposed the design into `4` epics and `8` tasks (`23` subtasks) with non-overlapping `owns` globs (`uv run factory lint tasks`). After `claude` delivered foundation tasks `T-001` and `T-002`, **three feature streams (`E-02` `codex`, `E-03` `antigravity`, `E-04` `claude`) executed concurrently**.
5. **Mandatory Cross-Vendor Review (`Stage 6`):** Circular vendor mapping (`claude -> codex -> antigravity -> claude`) guaranteed `author_vendor != reviewer_vendor` on every single task.
6. **Independent QA & Semantic SDD Audit (`Stages 7–8`):** `antigravity` built full-stack real-TCP E2E tests (`coffee-memory.e2e.test.ts`), and `codex` verified every line of implementation against all `10` REQs and `36` ACs.

---

## 3. Concrete Defects Prevented Before Production

### A. 8 Ambiguities Resolved Before a Single Line of Code (`Grill-me`, `02-questions.md`)

`Codex` Interrogator raised `5` blockers, `2` important questions, and `1` nice-to-have prior to Stage 3:
- Locked mandatory E.164 phone normalization (`8`/`7`/`9...` -> `+7...`) and post-erasure phone index release (`Q-001`).
- Defined hybrid PD erasure (`ON DELETE SET NULL` on orders + PII stripping inside `recipe_snapshot_json` + unlinked `consent_logs` + salted HMAC-SHA256 `audit_logs`) instead of conflicting `CASCADE` vs `SET NULL` guesses (`Q-002`).
- Specified exact handling when no recipe has `is_usual=true`: disabled button hint in UI + `409 USUAL_RECIPE_NOT_SET` API response (`Q-003`), plus `10s` soft-cancel semantics (`Q-004`).
- Eliminated the classic insecure `x-role` header shortcut in favor of salted `scrypt` PIN hashes + HMAC-signed `HttpOnly` cookies (`<= 12h`, `Q-006`) and enforced zero-PII allowlisting + token rotation on `/my/:token` (`Q-005`).

### B. 3 Real Blocking Defects Caught & Fixed by Cross-Vendor Code Review (`Stage 6`)

Out of `8` implementation tasks, `5` passed Round 1 cleanly while **`3` tasks (`T-003`, `T-005`, `T-006`) were rejected in Round 1** for concrete security, contract, and runtime state bugs:

1. **Auth Boundary Leak — `T-003` (`Codex` -> caught by `Gemini/antigravity`):**
   - *Bug:* `GET /api/auth/me` returned HTTP `200 { authenticated: false, role: null }` on unauthenticated or forged `x-role: admin` calls instead of `401 Unauthorized` (`AC-009.1`, `NFR-003`).
   - *Fix (Round 2):* Protected `/api/auth/me` with `requireAuth()` returning `401 UNAUTHORIZED`, and hardened role-less PIN checks to evaluate `baristaHash` before `adminHash` (least privilege).
2. **Internal Database ID Leak — `T-005` (`Codex` -> caught by `Gemini/antigravity`):**
   - *Bug:* `GET /api/public/share/:token` (`src/services/shareService.ts`) exposed `id: recipe.id` and `updated_at` in JSON responses, violating `REQ-007` (`AC-007.1`) and `NFR-003` (*"strictly exclude internal IDs"*).
   - *Fix (Round 2):* Switched serialization to strict allowlisted `PublicShareView` / `PublicRecipeView` DTOs and replaced `routes.all` with mutating HTTP method matchers so nested `GET` URLs return `404` rather than `405`.
3. **Runtime State Corruption & Modal Trap — `T-006` (`Gemini/antigravity` -> caught by `Claude`):**
   - *Bug 1 (`AC-006.3`):* `undoOrderBtn` resolved `state.selectedCustomerData?.customer?.id ?? data?.order?.customer_id`. Cancelling a search-result order for Guest B while Guest A's profile was open updated Guest A's counter instead of Guest B's.
   - *Bug 2 (`AC-009.1`):* When a `401` session timeout happened while a modal (`.modal-backdrop` at `z-index: 1000`) was open, `handleLoggedOut()` revealed `#login-overlay` underneath the fixed modal, trapping the user.
   - *Bug 3 (`AC-003.1`/`AC-003.2`):* `tests/ui/tablet.test.ts` mocked `201` customer registration without actually executing the submit path or server `400 INVALID_PHONE` field highlighting.
   - *Fix (Round 2):* Fixed `customerId` fallback order, implemented `closeAllModals()` inside `handleLoggedOut()`, hardened QR SVG sanitization (`DOMParser`), and added explicit UI regression tests for all three paths.

---

## 4. Verified Metrics & Reproducibility

| Dimension | Measured Evidence |
|---|---|
| **Traceability & Compliance** | `10/10` REQs (`8/8 MUST`), `36/36` ACs, `4/4` NFRs, `0` gaps, `0` scope creep (`uv run factory trace coffee-memory --strict`) |
| **Product Tests & Coverage** | `70/70` tests passed across `14/14` Vitest files (`unit`, `db`, `api`, `ui jsdom`, real TCP `e2e`); **`94.54%` stmts / `94.46%` lines** (`tsc --noEmit`: `0` errors) |
| **Database Latency (`NFR-001`)** | `0.663 ms` p95 search (max `0.981 ms`), `0.061 ms` p95 repeat on `5,000` customers + `25,000` recipes/orders |
| **Pipeline Throughput & Cost** | `12/12` cards & `23/23` subtasks done; `1,398.0 s` (`23m 18s`) active Stages 0–7 (`15,434.0 s` total including ~3h48m external Stage 8 quota reset); **`$0.00`** API spend via Orca subscriptions |
| **Framework Reproducibility** | **`54/54` Python `pytest` tests** pass (`6.66s`), including [`factory/tests/test_second_brief_s7.py`](../factory/tests/test_second_brief_s7.py), which replays Stages `0–9` end-to-end on a distinct second brief (`smart-bookmark-vault`) with `lint spec`, `lint tasks`, `plan-to-orca --dry-run`, cross-vendor `pick-reviewer`, `trace --strict`, `board export`, and HTML/MD reporting |
