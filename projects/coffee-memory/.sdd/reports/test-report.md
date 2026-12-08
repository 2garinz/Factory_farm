# Test Report: Coffee Memory MVP

- **Project:** `coffee-memory`
- **QA Agent:** `antigravity`
- **Branch / Commit:** `main` @ `49bebeb`
- **Date:** 2026-12-07

Overall Status: pass

## 1. Summary
- **Total Tests:** 76 (73 Vitest + 3 real headless Chromium Playwright specs)
- **Passed:** 76
- **Failed:** 0
- **Skipped:** 0
- **Domain Logic Coverage:** 94.46% lines / 94.54% statements / 97.24% functions / 85.93% branches (V8 coverage via `vitest run --coverage`; threshold >= 80%)
- **Smoke Launch:** Passed (`@hono/node-server` bound on `127.0.0.1` ephemeral TCP port backed by real on-disk SQLite WAL DB; `GET /api/health` returned `200 { ok: true, db: "connected", cafes: 3 }`; `/`, `/styles.css`, `/app.js`, `/my.js`, `/my` returned `200`)

## 2. Test Suites
| Suite | Command | Passed | Failed | Skipped | Duration | Artifact |
|---|---|---|---|---|---|---|
| Typecheck | `npm run typecheck` (`tsc --noEmit`) | 0 errors | 0 | 0 | — | — |
| Unit (`tests/unit/*.test.ts`) | `npm run test:ci` | 24 | 0 | 0 | 171 ms | `projects/coffee-memory/reports/junit.xml` |
| DB & NFR-001 Benchmark (`tests/db/*.test.ts`) | `npm run test:ci` | 12 | 0 | 0 | 1,223 ms | `projects/coffee-memory/reports/junit.xml` |
| API & OpenAPI Contract (`tests/api/*.test.ts`) | `npm run test:ci` | 13 | 0 | 0 | ~1.7s | `projects/coffee-memory/reports/junit.xml` |
| UI (jsdom) (`tests/ui/*.test.ts`) | `npm run test:ci` | 18 | 0 | 0 | 354 ms | `projects/coffee-memory/reports/junit.xml` |
| E2E (Real TCP HTTP + Disk SQLite) (`tests/e2e/coffee-memory.e2e.test.ts`) | `npm run test:ci` | 6 | 0 | 0 | 642 ms | `projects/coffee-memory/reports/vitest.json` |
| Headless Browser Playwright (`tests/playwright/browser.spec.ts`) | `npm run test:playwright` | 3 | 0 | 0 | 2.4s | `projects/coffee-memory/reports/playwright-junit.xml` |
| **Total (`vitest` + `playwright`)** | `npm run test:all` | **76** | **0** | **0** | **~4.2s** | `reports/vitest.json`, `reports/junit.xml`, `reports/playwright-junit.xml` |

### V8 Coverage Breakdown (`npm run test:ci`)
| Module Group | % Stmts | % Branch | % Funcs | % Lines |
|---|---|---|---|---|
| `All files` | 94.54% | 85.93% | 97.24% | 94.46% |
| `src/app.ts` | 93.54% | 81.81% | 100.00% | 92.98% |
| `src/config/env.ts` | 96.77% | 93.10% | 100.00% | 96.77% |
| `src/db/*` | 98.00% | 90.90% | 100.00% | 98.00% |
| `src/domain/*` | 94.04% | 89.01% | 97.56% | 93.80% |
| `src/middleware/*` | 95.12% | 94.59% | 100.00% | 95.12% |
| `src/repositories/*` | 91.06% | 80.95% | 100.00% | 91.03% |
| `src/routes/*` | 99.48% | 87.50% | 100.00% | 99.48% |
| `src/services/*` | 94.94% | 84.09% | 84.84% | 94.94% |

## 3. AC Verification Matrix
| AC ID | REQ ID | Test Case | Suite | Result | Evidence |
|---|---|---|---|---|---|
| AC-001.1 | REQ-001 | `persists cm_active_cafe_id across reload and blocks operations when unset`; `serves GET /api/health and static frontend assets over real TCP HTTP` | UI / E2E | ✅ | `cm_active_cafe_id` persists across reload (`tablet.test.ts`); 3 cafes seeded & served (`coffee-memory.e2e.test.ts`) |
| AC-001.2 | REQ-001 | `registers, searches, updates, rotates token, and generates SVG QR`; `completes multi-cafe registration, recipes, atomic usual swap, fast search, 1-click order, and 10s soft undo` | DB / API / UI / E2E | ✅ | Customer registered at Cafe #1 loads identical profile & recipes from Cafe #2 with zero duplicate (`coffee-memory.e2e.test.ts`) |
| AC-001.3 | REQ-001 | `handles 1-click usual/recipe/history repeats, 409 guards...`; `completes multi-cafe registration...` | API / UI / E2E | ✅ | Missing/unknown `cafe_id: 99` rejected with HTTP `400 INVALID_CAFE_ID`; UI blocks ops until cafe selected |
| AC-002.1 | REQ-002 | `achieves p95 search < 150 ms and p95 usual repeat < 250 ms`; `completes multi-cafe registration...` | DB / API / UI / E2E | ✅ | Last-4 digits (`4567`) and Cyrillic name (`алена`/`алёна`) search returns guest + `usual_recipe` in `< 150 ms` |
| AC-002.2 | REQ-002 | `normalizes 11-digit phones...`; `normalizes 10-digit...`; `accepts strict E.164...` | Unit / DB / API / UI / E2E | ✅ | `8 (999) 123-45-67`, `79991234567`, `9991234567` -> `+79991234567`; `+447911123456` preserved |
| AC-002.3 | REQ-002 | `handles 0-match CTA prefill...`; `completes multi-cafe registration...` | DB / API / UI / E2E | ✅ | Unmatched query returns `items: []` and renders register CTA prefilled with search query |
| AC-003.1 | REQ-003 | `completes multi-cafe registration...`; `generates >= 128-bit URL-safe CSPRNG share_token` | Unit / DB / API / UI / E2E | ✅ | Registration returns `201`, canonical E.164 phone, `share_token.length >= 22`, and `Consent Log` entry |
| AC-003.2 | REQ-003 | `enforces PD consent, executes Admin hybrid erasure...`; `rejects empty, non-E.164...` | Unit / DB / API / UI / E2E | ✅ | `consent_accepted: false` returns `400 CONSENT_REQUIRED`; invalid phone returns `400 INVALID_PHONE` |
| AC-003.3 | REQ-003 | `completes multi-cafe registration...` | DB / API / UI / E2E | ✅ | Duplicate normalized phone rejected with `409 DUPLICATE_PHONE` + `existing_customer_id` |
| AC-003.4 | REQ-003 | `enforces PD consent, executes Admin hybrid erasure... frees phone` | DB / API / E2E | ✅ | Re-registering `+79991234567` after Admin erasure returns `201` with new ID & token |
| AC-004.1 | REQ-004 | `exposes fixed curated modifier dictionary...`; `returns curated modifier dictionary...` | Unit / API / UI / E2E | ✅ | Fixed modifiers validated & defaults (`syrup="none"`, `toppings="none"`) applied |
| AC-004.2 | REQ-004 | `completes multi-cafe registration...`; `performs atomic is_usual swap...` | Unit / DB / API / UI / E2E | ✅ | Updating recipe (`milk: "almond"`) updates recipe without mutating past order `recipe_snapshot` (`"oat"`) |
| AC-004.3 | REQ-004 | `rejects missing required fields, non-curated modifiers...` | Unit / API / UI / E2E | ✅ | Invalid `base`, `volume`, `shots: 7`, `custom_notes > 500` return `400 VALIDATION_ERROR` with `fieldErrors` |
| AC-005.1 | REQ-005 | `enforces at most one is_usual=1 recipe per customer...`; `completes multi-cafe registration...` | DB / API / E2E | ✅ | Partial unique index + atomic swap ensures exactly one `is_usual=true` recipe on toggle |
| AC-005.2 | REQ-005 | `sorts recipes strictly by usual, favorite, updated_at DESC, and id ASC`; `serves QR SVG...` | Unit / DB / API / UI / E2E | ✅ | Ordering verified in domain sorter, profile API, tablet UI, `/api/public/share/:token`, and `/my/:token` |
| AC-005.3 | REQ-005 | `performs atomic is_usual swap...`; `supports unsetting is_usual/is_favorite...` | DB / API / UI / E2E | ✅ | Unsetting `is_usual` / `is_favorite` updates flags and re-sorts deterministically |
| AC-005.4 | REQ-005 | `defaults is_usual=true for first recipe...` | UI | ✅ | First recipe modal defaults `#recipe-usual-checkbox` to `checked = true`; second recipe defaults `false` |
| AC-006.1 | REQ-006 | `completes multi-cafe registration...` | DB / API / UI / E2E | ✅ | `POST /api/customers/:id/usual-order` creates `active` order at Cafe #2 and increments `customerOrderCount` |
| AC-006.2 | REQ-006 | `completes multi-cafe registration...` | DB / API / UI / E2E | ✅ | `POST /api/orders` with specific non-usual `recipe_id` creates `active` order even when `is_usual` is unset |
| AC-006.3 | REQ-006 | `completes multi-cafe registration...`; `enforces 10-second undo boundary...` | Unit / DB / API / UI / E2E | ✅ | `POST /api/orders/:id/undo` within window sets `status: "cancelled"`, `cancelled_at`, decrements `customerOrderCount`, hides from active feed |
| AC-006.4 | REQ-006 | `rejects undo with 409 UNDO_WINDOW_EXPIRED once 10s window elapses over real TCP HTTP` | Unit / DB / API / UI / E2E | ✅ | `POST /api/orders/:id/undo` after `10,001 ms` returns `409 UNDO_WINDOW_EXPIRED` |
| AC-006.5 | REQ-006 | `completes multi-cafe registration...`; `supports 1-click repeat...` | DB / API / UI / E2E | ✅ | Unset or deleted `is_usual` returns `409 USUAL_RECIPE_NOT_SET` on `usual-order`; UI disables button with hint |
| AC-007.1 | REQ-007 | `serves QR SVG, read-only public share JSON/HTML without PII leaks...` | API / UI / E2E | ✅ | `/api/public/share/:token` & `/my/:token` expose only `customer_name` + sorted recipes; zero `phone`, `notes`, `orders`, or internal IDs |
| AC-007.2 | REQ-007 | `serves QR SVG...`; `shows neutral 404 screen...` | API / UI / E2E | ✅ | Unknown/XSS-shaped/rotated/erased tokens return `404` cleanly without script reflection or PII |
| AC-007.3 | REQ-007 | `serves QR SVG... rejects POST with 405` | API / E2E | ✅ | `POST`, `PUT`, `PATCH`, `DELETE` on `/api/public/share/:token` and `/my/:token` return `405 Method Not Allowed` |
| AC-007.4 | REQ-007 | `serves QR SVG... and rotates token` | Unit / DB / API / UI / E2E | ✅ | `GET /api/customers/:id/qr.svg` returns `image/svg+xml`; `rotate-share-token` invalidates old token (`404`) and activates new token (`200`) |
| AC-008.1 | REQ-008 | `enforces PD consent, executes Admin hybrid erasure...` | Unit / DB / API / UI / E2E | ✅ | `DELETE /api/customers/:id?cafe_id=2` removes customer & recipes, strips `name`/`custom_notes` from order snapshots (`SET NULL`), unlinks consent logs, writes `CLIENT_ERASURE` + `subject_hash` |
| AC-008.2 | REQ-008 | `enforces PD consent, executes Admin hybrid erasure...` | DB / API / E2E | ✅ | Search returns `[]`, profile & `/my/:token` return `404`, phone freed for `201` re-registration |
| AC-008.3 | REQ-008 | `enforces PIN cookie auth...`; `hides Admin UI for Barista...` | API / UI / E2E | ✅ | Barista receives `403` on `DELETE /api/customers/:id`; unauthenticated receives `401` |
| AC-009.1 | REQ-009 | `enforces PIN cookie auth, rejects raw x-role...` | Unit / API / UI / E2E | ✅ | Unauthenticated & forged `x-role: admin` rejected `401`; `cm_session` is `HttpOnly`, `SameSite=Lax`, `Max-Age <= 43200`; expired cookies rejected `401` |
| AC-009.2 | REQ-009 | `enforces PIN cookie auth... enforces RBAC...` | API / UI / E2E | ✅ | Barista receives `403` on `PATCH /api/cafes/1`, `POST /api/admin/barista-pin`, `DELETE /api/customers/1`, `GET /api/admin/*` |
| AC-009.3 | REQ-009 | `enforces PIN cookie auth... edits cafe #2...` | DB / API / UI / E2E | ✅ | Admin edits `PATCH /api/cafes/2` (`200`), views consent/audit logs, cannot add/delete cafes (`405`) |
| AC-009.4 | REQ-009 | `enforces PIN cookie auth... rotates Barista PIN` | Unit / DB / API / UI / E2E | ✅ | `POST /api/admin/barista-pin` re-hashes via `scrypt`; old PIN fails `401`, new PIN succeeds `200` |
| AC-010.1 | REQ-010 | `completes multi-cafe registration...`; `handles 1-click usual/recipe/history repeats...` | DB / API / UI / E2E | ✅ | `GET /api/customers/:id/orders` lists active orders across Cafes #1/#2/#3 newest-first, excluding `cancelled` |
| AC-010.2 | REQ-010 | `completes multi-cafe registration...` | DB / API / UI / E2E | ✅ | Historical order retains `"oat"` snapshot after recipe is edited to `"almond"` |
| AC-010.3 | REQ-010 | `completes multi-cafe registration...` | DB / API / UI / E2E | ✅ | `POST /api/orders` with `source_order_id` repeats Cafe #1 snapshot into active Cafe #3 |

## 4. NFR Verification
| NFR ID | Target Metric | Measured Result | Status | Notes |
|---|---|---|---|---|
| NFR-001 | Search `< 150 ms` p95 and counter ops `< 250 ms` p95 at 5,000 customers / 25,000 recipes+orders | Passed (`benchmark-nfr001.test.ts` completed full seed + 40 searches + 30 repeats in `441 ms`, asserting `searchP95 < 150 ms` & `repeatP95 < 250 ms`; real TCP E2E searches `< 150 ms`) | ✅ | Verified on pre-folded `name_folded` and indexed `phone_normalized` (`coffee-memory.e2e.test.ts` + `benchmark-nfr001.test.ts`) |
| NFR-002 | Tablet (`768px`–`1366px`) & `/my` (`360px`–`1440px`) responsive, `>= 44px` targets, `>= 4.5:1` contrast | Real headless Chromium (`tests/playwright/browser.spec.ts`) verified `scrollWidth <= innerWidth` at `768x1024`, `1366x768`, and `360x800` + `boundingBox() >= 44x44` on interactive controls; `jsdom` verified CSS & WCAG AA `>= 4.5:1` ratios | ✅ | Verified in both real Chromium (`npm run test:playwright`) and `jsdom` (`tests/ui/*`) |
| NFR-003 | `100%` consent & E.164 check, `scrypt` + `HttpOnly` cookie `<= 12h`, `401` on raw `x-role`, `0` PII leaks, XSS safe, salted SHA-256 `Audit Log` | `0` PII leaks in public share JSON/HTML or post-erasure admin logs; `401` on raw `x-role`; `Max-Age <= 43200`; `>= 128-bit` `share_token`; `64-hex` `subject_hash`; XSS escaped | ✅ | Verified across unit, API, UI, real TCP HTTP E2E, and Playwright browser specs |
| NFR-004 | `>= 80%` automated coverage, `<= 120s` full test run, JUnit/JSON reports + `/api/health` | `94.46%` lines, `94.54%` statements, `97.24%` functions; `73` Vitest + `3` Playwright tests passed; `reports/vitest.json`, `reports/junit.xml`, `reports/playwright-junit.xml` written; `GET /api/health` returned `200` | ✅ | Verified via `npm run typecheck` and `npm run test:all` |

## 5. Bug Cards (Route -> `implement`)
| Bug ID | Severity | REQ / AC | Title | Expected | Actual | Suggested `owns` |
|---|---|---|---|---|---|---|
| — | — | — | No defects found | All 70 unit, DB, API, UI, and real TCP HTTP E2E tests pass with 94.46% line coverage | 0 failures, 0 skipped assertions | — |
