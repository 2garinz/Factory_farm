# Design: Coffee Memory MVP v1.0

- **Project:** coffee-memory
- **Spec Version:** v2.0
- **Architect:** `claude`
- **Date:** 2026-12-07

---

## 1. Tech Stack

- **Runtime / Language:** Node.js `24` (`v24.15.0`) + TypeScript `5.8+` (`strict: true`, ESM `NodeNext`, `tsc` build to `dist/` for production, `tsx` for local dev). Explicit UTF-8 (`encoding: "utf-8"`) on all file I/O and HTTP headers.
- **Backend Framework:** Hono (`hono`, `@hono/node-server`) with `@hono/node-server/serve-static` for tablet static assets and lightweight server-side HTML rendering (SSR) for `/my/:token`.
- **Frontend UI:** Vanilla JavaScript ESM (`src/public/`) + responsive CSS (`src/public/styles.css`) with zero frontend bundler (no Vite/Webpack/React). QR code SVG generation via pure-JS `qrcode` (`@types/qrcode`) on the server (`GET /api/customers/:id/qr.svg`) with zero native dependencies or external CDN calls.
- **Database / Storage:** Node.js 24 built-in `node:sqlite` (`DatabaseSync`) — zero native C++ addons (no `better-sqlite3`). Parameterized prepared statements (`db.prepare(...)`) only, `PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`.
- **Auth & Crypto:** Node.js built-in `node:crypto` (`scryptSync` + 16-byte random salt + `timingSafeEqual` for PINs; HMAC-SHA256 signed `HttpOnly` cookie session `<= 12 h`; CSPRNG `randomBytes(24).toString("base64url")` 192-bit `share_token`; salted SHA-256 HMAC for `audit_logs.subject_hash`).
- **Testing / E2E:** Vitest (`vitest`, `@vitest/coverage-v8`) for unit, repository/DB, NFR benchmark, and Hono `app.request()` API integration tests; Playwright (`@playwright/test`) (`tests/playwright/browser.spec.ts`) for real headless browser responsive tablet (`768px`–`1366px`), mobile (`360px`), and full end-to-end flows. Emits `reports/vitest.json`, `reports/junit.xml`, and `reports/playwright-junit.xml` for `uv run factory trace`.
- **Packaging / Local Run:** `Dockerfile` (`node:24-slim`, zero build-essential/python toolchain needed) + `docker-compose.yml` with named volume `/app/data` for SQLite persistence and `GET /api/health` healthcheck.

---

## 2. Architecture

Coffee Memory follows a clean, layered modular monolith architecture backed by a single shared SQLite database for all `3` pre-seeded cafes:

1. **Presentation Layer (`src/public/` & `src/routes/publicShareRoutes.ts`):**
   - **Tablet Barista & Admin SPA (`/`):** Vanilla ESM modules (`app.js`, `customerPanel.js`, `recipeEditor.js`, `adminPanel.js`) persisting selected `cafe_id` in `localStorage` across page reloads (`F5`), enforcing `>= 44 px` touch targets and `>= 4.5:1` contrast, and communicating strictly via JSON APIs with `HttpOnly` session cookies.
   - **Customer Read-Only SSR View (`/my/:token`):** Server-rendered HTML with strict `escapeHtml()` escaping, returning HTTP `200` with strictly allowlisted customer name and sorted recipes, HTTP `404` for missing/revoked/erased tokens, and HTTP `405` for non-GET methods.
2. **HTTP & Auth Middleware Layer (`src/routes/`, `src/middleware/`):**
   - Hono routes validate input payloads, enforce `cm_session` HMAC-SHA256 signed `HttpOnly` cookies (never trusting raw `x-role` headers), enforce RBAC (`Barista` vs `Admin`), and map domain error codes (`USUAL_RECIPE_NOT_SET`, `UNDO_WINDOW_EXPIRED`, `DUPLICATE_PHONE`, etc.) to deterministic HTTP status codes.
3. **Domain & Service Layer (`src/domain/`, `src/services/`):**
   - Pure domain rules (E.164 phone normalization, fixed curated modifier validation, deterministic recipe sorting) and transactional business workflows (`CustomerService`, `RecipeService`, `OrderService`, `AuthService`, `CafeService`).
4. **Repository & SQLite Layer (`src/repositories/`, `src/db/`):**
   - Thin prepared-statement repositories using `withTransaction(db, ...)` (`BEGIN IMMEDIATE ... COMMIT / ROLLBACK`), enforcing `node:sqlite` safety (`Number(lastInsertRowid)`, pre-folded `name_folded` for `< 150 ms` Cyrillic search, and DB-level partial unique index for `is_usual = 1`).

```mermaid
flowchart LR
    Tablet["Barista / Admin Tablet UI (src/public/, localStorage cafe_id)"] -->|"HttpOnly Cookie + JSON"| AuthMW["Auth Middleware (HMAC Cookie & RBAC)"]
    Guest["Guest Browser (/my/:token)"] -->|"GET /my/:token"| PublicSSR["Public Share SSR & API (Allowlist DTO)"]
    AuthMW --> Routes["Hono REST Routes (src/routes/)"]
    Routes --> Services["Application Services (src/services/)"]
    PublicSSR --> Services
    Services --> Domain["Pure Domain Rules (E.164, Dictionary, Sort)"]
    Services --> Repos["SQLite Repositories (src/repositories/)"]
    Repos --> DB[("Node 24 node:sqlite DatabaseSync (WAL, FK=ON)")]
```

---

## 3. Component -> REQ Mapping

| Component | Module Path | Covered REQs | Covered NFRs | Responsibilities |
|---|---|---|---|---|
| **Config & Bootstrap** | `src/config/`, `src/db/`, `src/server.ts`, `src/app.ts` | REQ-001, REQ-009 | NFR-001, NFR-003, NFR-004 | Env loading, SQLite WAL/FK setup, schema DDL, idempotent seeding of 3 cafes + scrypt PIN hashes + system secrets, static serving, healthcheck |
| **Domain Core** | `src/domain/` | REQ-002, REQ-003, REQ-004, REQ-005, REQ-006 | NFR-001, NFR-003 | E.164 phone normalizer & Cyrillic search folder, fixed curated modifier dictionary, deterministic recipe sorter, typed error codes |
| **Auth & Cafe Management** | `src/services/authService.ts`, `src/services/cafeService.ts`, `src/middleware/authMiddleware.ts`, `src/repositories/staffRepo.ts`, `src/repositories/cafeRepo.ts`, `src/routes/authRoutes.ts`, `src/routes/cafeRoutes.ts`, `src/routes/adminLogRoutes.ts` | REQ-001, REQ-009 | NFR-003 | `scrypt` PIN hashing & verification, `Barista PIN` rotation, HMAC-SHA256 `HttpOnly` cookie (`<= 12h`), raw `x-role` rejection (`401`), RBAC (`403`), 3 cafes metadata update, `Consent Log` & `Audit Log` viewing |
| **Customer, Consent & PD Erasure** | `src/repositories/customerRepo.ts`, `src/repositories/logRepo.ts`, `src/services/customerService.ts`, `src/routes/customerRoutes.ts` | REQ-001, REQ-002, REQ-003, REQ-007, REQ-008 | NFR-001, NFR-003 | `< 150 ms` phone/name search, registration with E.164 + `cafe_id` + consent check + `Consent Log` write, share token generation/rotation, QR SVG, Admin transactional hybrid PD erasure + `Audit Log` |
| **Recipe & Usual Management** | `src/repositories/recipeRepo.ts`, `src/services/recipeService.ts`, `src/routes/recipeRoutes.ts` | REQ-004, REQ-005 | NFR-001, NFR-003 | Curated dictionary validation (`custom_notes <= 500`), recipe CRUD, atomic `BEGIN IMMEDIATE` `is_usual` swap, deterministic sorting |
| **Orders & 10s Soft Undo** | `src/repositories/orderRepo.ts`, `src/services/orderService.ts`, `src/routes/orderRoutes.ts` | REQ-001, REQ-006, REQ-010 | NFR-001, NFR-003 | 1-click usual order (`409 USUAL_RECIPE_NOT_SET` if unset), repeat recipe/historical order, immutable `recipe_snapshot_json`, `10 sec` soft undo (`409 UNDO_WINDOW_EXPIRED`), active `order_count` & last 20 active orders across 3 cafes |
| **Public Read-Only Share** | `src/routes/publicShareRoutes.ts` | REQ-005, REQ-007 | NFR-002, NFR-003 | `GET /api/public/share/:token` & SSR `GET /my/:token` with strict allowlist (name + sorted recipes only; zero phone, notes, orders, or IDs), `404` for revoked/missing tokens, `405` on mutating HTTP methods |
| **Tablet Barista & Admin UI** | `src/public/` | REQ-001, REQ-002, REQ-003, REQ-004, REQ-005, REQ-006, REQ-007, REQ-008, REQ-009, REQ-010 | NFR-002, NFR-003 | Responsive `768px`–`1366px` UI (`>= 44px` touch targets, `>= 4.5:1` contrast), `localStorage` `cafe_id` persistence, 1-click repeat + 10s undo banner, first-recipe default `is_usual=true`, QR modal + copy/rotate link, Admin panel |

---

## 4. Data Model

All timestamps are UTC ISO-8601 strings (`YYYY-MM-DDTHH:mm:ss.sssZ`). Booleans in SQLite use `INTEGER CHECK (col IN (0, 1))` and map cleanly to JSON booleans in services/routes.
*Naming unification note:* `01-spec.md` uses `client_id` / `clients.notes` in prose; the canonical SQLite schema and REST API standardize on `customers` (`customer_id` / `customers.notes`), while preserving the exact `Audit Log` event string `'CLIENT_ERASURE'` required by `REQ-008` (`AC-008.1`).

### Entity: `cafes` (REQ-001, REQ-009)
Pre-seeded idempotently on first bootstrap (`id` `1`, `2`, `3`: `Чистые пруды`, `Покровка`, `Маросейка`). Addition or deletion is disallowed in MVP.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PK` | Fixed `1`, `2`, `3` |
| `slug` | `TEXT` | `NOT NULL, UNIQUE` | `'chistye-prudy'`, `'pokrovka'`, `'maroseyka'` |
| `name` | `TEXT` | `NOT NULL` | Editable by Admin (`1..120` chars) |
| `address` | `TEXT` | `NOT NULL` | Editable by Admin (`1..240` chars) |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |
| `updated_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |

### Entity: `customers` (REQ-002, REQ-003, REQ-007, REQ-008)
Stores guest profiles shared across all `3` cafes. Hard-deleted upon `REQ-008` PD erasure, freeing `phone_normalized` and invalidating `share_token`.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTOINCREMENT` | Internal surrogate ID (never exposed on `/my/:token`) |
| `name` | `TEXT` | `NOT NULL` | Display name (`1..120` chars) |
| `name_folded` | `TEXT` | `NOT NULL` | JS `name.trim().toLowerCase()` for Cyrillic case-insensitive search (`NFR-001`) |
| `phone_normalized` | `TEXT` | `NOT NULL, UNIQUE` | Canonical E.164 (`+7XXXXXXXXXX` or `+<10..15 digits>`) |
| `notes` | `TEXT` | `NOT NULL DEFAULT ''` | Internal barista notes (`<= 500` chars; excluded from `/my/:token`) |
| `share_token` | `TEXT` | `NOT NULL, UNIQUE` | `crypto.randomBytes(24).toString('base64url')` (`192 bit >= 128 bit`, 32 chars) |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |
| `updated_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |

- **Indexes:** `UNIQUE idx_customers_phone_normalized(phone_normalized)`, `UNIQUE idx_customers_share_token(share_token)`, `INDEX idx_customers_name_folded(name_folded)`.
- **Cyrillic search note:** Standard SQLite `LOWER()`/`LIKE` is ASCII-only; maintaining `name_folded` in JS and querying `instr(name_folded, ?) > 0` guarantees exact Cyrillic case-insensitivity in `< 1 ms` at `5,000` customers (`NFR-001`) with zero SQL wildcard injection.

### Entity: `recipes` (REQ-004, REQ-005, REQ-008)
Structured guest coffee recipes validated against the fixed curated modifier dictionary. Cascade-deleted on customer PD erasure (`REQ-008`).

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTOINCREMENT` | Recipe ID |
| `customer_id` | `INTEGER` | `NOT NULL, FK -> customers(id) ON DELETE CASCADE` | Owner customer |
| `name` | `TEXT` | `NOT NULL` | Recipe title (`1..120` chars) |
| `base` | `TEXT` | `NOT NULL, CHECK IN (...)` | `'espresso' \| 'americano' \| 'cappuccino' \| 'latte' \| 'flat_white' \| 'raf' \| 'filter'` |
| `volume` | `TEXT` | `NOT NULL, CHECK IN (...)` | `'200 ml' \| '300 ml' \| '400 ml'` |
| `milk` | `TEXT` | `NOT NULL, CHECK IN (...)` | `'regular' \| 'oat' \| 'almond' \| 'coconut' \| 'soy' \| 'lactose_free' \| 'none'` |
| `shots` | `INTEGER` | `NOT NULL, CHECK (shots BETWEEN 1 AND 6)` | Integer `1..6` |
| `syrup` | `TEXT` | `NOT NULL DEFAULT 'none', CHECK IN (...)` | `'none' \| 'vanilla' \| 'caramel' \| 'hazelnut' \| 'salted_caramel' \| 'lavender'` |
| `sugar` | `TEXT` | `NOT NULL, CHECK IN (...)` | `'none' \| '1_spoon' \| '2_spoons' \| '3_spoons' \| 'sweetener'` |
| `temperature` | `TEXT` | `NOT NULL, CHECK IN (...)` | `'standard' \| 'extra_hot' \| 'warm' \| 'iced'` |
| `toppings` | `TEXT` | `NOT NULL DEFAULT 'none', CHECK IN (...)` | `'none' \| 'cinnamon' \| 'cocoa' \| 'chocolate' \| 'nutmeg'` |
| `custom_notes` | `TEXT` | `NOT NULL DEFAULT ''` | Rare/seasonal notes (`<= 500` chars) |
| `is_favorite` | `INTEGER` | `NOT NULL DEFAULT 0, CHECK (is_favorite IN (0, 1))` | Favorite flag |
| `is_usual` | `INTEGER` | `NOT NULL DEFAULT 0, CHECK (is_usual IN (0, 1))` | At most 1 per customer |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |
| `updated_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |

- **Indexes:**
  - `CREATE UNIQUE INDEX idx_recipes_one_usual_per_customer ON recipes(customer_id) WHERE is_usual = 1;` (DB-level uniqueness invariant for `REQ-005`).
  - `CREATE INDEX idx_recipes_customer_sort ON recipes(customer_id, is_usual DESC, is_favorite DESC, updated_at DESC, id ASC);`

### Entity: `orders` (REQ-006, REQ-008, REQ-010)
Immutable order ledger supporting 1-click repeats, `10 sec` soft undo, and hybrid anonymization on PD erasure.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTOINCREMENT` | Order ID |
| `customer_id` | `INTEGER` | `NULLABLE, FK -> customers(id) ON DELETE SET NULL` | Set to `NULL` on PD erasure (`REQ-008`) |
| `recipe_id` | `INTEGER` | `NULLABLE, FK -> recipes(id) ON DELETE SET NULL` | Set to `NULL` if recipe deleted or PD erased |
| `cafe_id` | `INTEGER` | `NOT NULL, FK -> cafes(id) ON DELETE RESTRICT` | Validated active cafe |
| `recipe_snapshot_json` | `TEXT` | `NOT NULL` | JSON snapshot `{ name, base, volume, milk, shots, syrup, sugar, temperature, toppings, custom_notes }`; sanitized on `REQ-008` erasure to `{ base, volume, milk, shots, syrup, sugar, temperature, toppings }` |
| `status` | `TEXT` | `NOT NULL DEFAULT 'active', CHECK IN ('active', 'cancelled')` | Soft-cancel state |
| `is_usual_order` | `INTEGER` | `NOT NULL DEFAULT 0, CHECK (is_usual_order IN (0, 1))` | `1` when triggered via usual-order endpoint |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 (basis for `<= 10 sec` undo check) |
| `cancelled_at` | `TEXT` | `NULLABLE` | Set on soft cancel (`REQ-006`) |

- **Indexes:**
  - `CREATE INDEX idx_orders_customer_active ON orders(customer_id, status, created_at DESC, id DESC);`
  - `CREATE INDEX idx_orders_cafe_status ON orders(cafe_id, status, created_at DESC);`

### Entity: `consent_logs` (REQ-003, REQ-008, REQ-009)
Append-only PD consent audit trail; `customer_id` is unlinked (`NULL`) on `REQ-008` erasure while preserving anonymized consent proof.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTOINCREMENT` | Log ID |
| `customer_id` | `INTEGER` | `NULLABLE, FK -> customers(id) ON DELETE SET NULL` | Set to `NULL` on PD erasure |
| `consent_version` | `TEXT` | `NOT NULL` | e.g. `'v1.0-152fz'` |
| `accepted` | `INTEGER` | `NOT NULL, CHECK (accepted = 1)` | Always `1` |
| `actor_role` | `TEXT` | `NOT NULL, CHECK (actor_role IN ('barista', 'admin'))` | Authenticated staff role |
| `cafe_id` | `INTEGER` | `NOT NULL, FK -> cafes(id) ON DELETE RESTRICT` | Validated cafe |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |

### Entity: `audit_logs` (REQ-008, REQ-009)
Append-only security & PD erasure log containing zero plaintext PII.

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTOINCREMENT` | Log ID |
| `event` | `TEXT` | `NOT NULL` | `'CLIENT_ERASURE'` (`AC-008.1`) |
| `actor_role` | `TEXT` | `NOT NULL, CHECK (actor_role IN ('barista', 'admin'))` | `'admin'` for erasure |
| `cafe_id` | `INTEGER` | `NULLABLE, FK -> cafes(id) ON DELETE RESTRICT` | Optional validated cafe context |
| `subject_hash` | `TEXT` | `NOT NULL` | `HMAC-SHA256(auditSalt, String(customerId))` hex |
| `created_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 (exposed as `erased_at_utc` & `created_at`) |

### Entity: `staff_config` & `system_config` (REQ-009, NFR-003)
Role-based PIN hashes (`staff_config`) and persisted CSPRNG fallback secrets (`system_config` when env vars are unset).

| Table / Field | Type | Constraints | Notes |
|---|---|---|---|
| `staff_config.role` | `TEXT` | `PK, CHECK (role IN ('barista', 'admin'))` | Two MVP roles |
| `staff_config.pin_hash` | `TEXT` | `NOT NULL` | `'scrypt$<salt_hex>$<hash_hex>'` (`BARISTA_PIN` default `'1234'`, `ADMIN_PIN` default `'9999'`) |
| `staff_config.updated_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |
| `system_config.key` | `TEXT` | `PK` | `'session_secret' \| 'audit_salt'` |
| `system_config.value` | `TEXT` | `NOT NULL` | 256-bit CSPRNG hex if env var omitted |
| `system_config.updated_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 |

---

## 5. API Contracts

The canonical machine-readable REST & public share contract is maintained in [`.sdd/openapi.yaml`](./openapi.yaml) (**OpenAPI 3.1.0**) and verified against live `createApp` routes by [`tests/api/openapi-contract.test.ts`](../tests/api/openapi-contract.test.ts).

All authenticated routes require a valid signed `HttpOnly` cookie `cm_session` (`<= 43200s` TTL). Passing unsigned headers (such as raw `x-role`) without a valid cookie ALWAYS returns `401 Unauthorized`.

### `GET /api/health`
- **REQ / AC:** System health & Docker Compose probe (`NFR-004`)
- **Auth / Role:** Public
- **Responses:**
  - `200 OK`: `{"status": "ok", "db": "ok", "timestamp": "2026-12-07T19:00:00.000Z"}`

### `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`
- **REQ / AC:** REQ-009 (`AC-009.1`), NFR-003
- **Auth / Role:** Public (`login`, `logout`); Authenticated (`me`: `Barista` or `Admin`)
- **`POST /api/auth/login` Request:** `{"role": "barista" | "admin", "pin": "1234"}`
- **Responses:**
  - `200 OK`: Sets `Set-Cookie: cm_session=<payload>.<sig>; HttpOnly; Path=/; SameSite=Lax; Max-Age=43200` and returns `{"role": "barista", "expires_at": "<UTC ISO>"}`.
  - `400 Bad Request`: `{"error": "...", "code": "VALIDATION_ERROR"}`
  - `401 Unauthorized`: `{"error": "Invalid role or PIN", "code": "INVALID_CREDENTIALS"}` (also returned by `GET /api/auth/me` on missing/expired/tampered cookie or raw `x-role`).

### `POST /api/admin/barista-pin`
- **REQ / AC:** REQ-009 (`AC-009.2`, `AC-009.4`)
- **Auth / Role:** `Admin` only (`401` unauthenticated, `403` if `Barista`)
- **Request Body:** `{"pin": "5678"}` (`^\d{4,16}$`)
- **Responses:**
  - `200 OK`: Re-hashes `barista` PIN in `staff_config` with fresh random salt + `scryptSync`; returns `{"ok": true, "role": "barista", "updated_at": "<UTC ISO>"}`.
  - `400 Bad Request` / `401 Unauthorized` / `403 Forbidden`.

### `GET /api/cafes` & `PATCH /api/cafes/:id` & `GET /api/modifiers`
- **REQ / AC:** REQ-001 (`AC-001.1`, `AC-001.3`), REQ-004 (`AC-004.1`), REQ-009 (`AC-009.2`, `AC-009.3`)
- **Auth / Role:** `GET /api/cafes`, `GET /api/modifiers`: `Barista` or `Admin`; `PATCH /api/cafes/:id`: `Admin` only (`403` for `Barista`).
- **`PATCH /api/cafes/:id` Request:** `{"name"?: "Чистые пруды", "address"?: "Чистопрудный б-р, 12"}`
- **Responses:**
  - `GET /api/cafes` -> `200 OK`: `{"cafes": [{"id": 1, "slug": "...", "name": "...", "address": "...", "created_at": "...", "updated_at": "..."}]}` (always 3 rows). `POST /api/cafes` & `DELETE /api/cafes/:id` are not permitted (`404`/`405`).
  - `PATCH /api/cafes/:id` -> `200 OK`: `{"cafe": {...}}`; `400` invalid fields; `404` unknown cafe.
  - `GET /api/modifiers` -> `200 OK`: `{"dictionary": { base: [...], volume: [...], milk: [...], shots: { min: 1, max: 6 }, syrup: [...], sugar: [...], temperature: [...], toppings: [...], custom_notes_max_length: 500 }}`.

### `GET /api/customers?q=...`
- **REQ / AC:** REQ-002 (`AC-002.1`, `AC-002.2`, `AC-002.3`), REQ-006 (`AC-006.5`), NFR-001
- **Auth / Role:** `Barista` or `Admin`
- **Behavior:** For query `q` (`length >= 2`), matches either phone digits/E.164 normalization (`phone_normalized`) or case-folded Cyrillic/Latin name (`name_folded`), returning up to `25` matches with `usual_recipe` (`null` if unset) and `active_order_count` in `< 150 ms p95`.
- **Responses:**
  - `200 OK`: `{"customers": [{"id": 1, "name": "...", "phone_normalized": "+79991234567", "usual_recipe": {...} | null, "active_order_count": 3}]}`

### `POST /api/customers`
- **REQ / AC:** REQ-001 (`AC-001.3`), REQ-003 (`AC-003.1`..`AC-003.4`), NFR-003
- **Auth / Role:** `Barista` or `Admin`
- **Request Body:**
  ```json
  {
    "name": "Анна Смирнова",
    "phone": "8 (999) 123-45-67",
    "notes": "Любит корицу",
    "consent_accepted": true,
    "consent_version": "v1.0-152fz",
    "cafe_id": 1
  }
  ```
- **Responses:**
  - `201 Created`: `{"customer": {...}, "share_url": "/my/<share_token>", "consent_log": {...}}`
  - `400 Bad Request`: Missing/invalid `cafe_id` (`INVALID_CAFE_ID`), invalid phone (`INVALID_PHONE`), missing PD consent (`CONSENT_REQUIRED`), or `notes > 500` chars, with `field_errors`.
  - `409 Conflict`: `{"error": "Customer with this phone already exists", "code": "DUPLICATE_PHONE", "existing_customer_id": 1, "existing_customer_name": "Анна Смирнова"}`

### `GET /api/customers/:id`, `PATCH /api/customers/:id`, `POST /api/customers/:id/rotate-share-token`, `GET /api/customers/:id/qr.svg`
- **REQ / AC:** REQ-001 (`AC-001.2`), REQ-003, REQ-005 (`AC-005.2`), REQ-007 (`AC-007.4`), REQ-010 (`AC-010.1`, `AC-010.2`)
- **Auth / Role:** `Barista` or `Admin`
- **`GET /api/customers/:id` `200 OK`:** `{"customer": {..., "order_count": 3}, "recipes": [...sorted...], "recent_orders": [...up to 20 active...]}`
- **`PATCH /api/customers/:id` Request:** `{"name"?: "...", "phone"?: "...", "notes"?: "..."}` -> `200 OK` | `400` | `404` | `409 DUPLICATE_PHONE`.
- **`POST /api/customers/:id/rotate-share-token` `200 OK`:** Replaces `share_token` with new `192-bit` token (`AC-007.4`); returns `{"customer_id": 1, "share_token": "...", "share_url": "/my/...", "updated_at": "..."}`.
- **`GET /api/customers/:id/qr.svg` `200 OK`:** `Content-Type: image/svg+xml; charset=utf-8`, `Cache-Control: no-store`.

### `DELETE /api/customers/:id`
- **REQ / AC:** REQ-008 (`AC-008.1`, `AC-008.2`, `AC-008.3`), REQ-003 (`AC-003.4`), NFR-003
- **Auth / Role:** `Admin` only (`401` unauthenticated, `403` for `Barista`)
- **Request Body / Query (optional):** `{"cafe_id"?: 1}` or `?cafe_id=1` (validated against `cafes` if supplied -> `400` if invalid).
- **Responses:**
  - `200 OK`: Executes atomic hybrid PD erasure transaction (`customers` + `recipes` deleted; `orders.customer_id = NULL`, `orders.recipe_id = NULL`, `recipe_snapshot_json` stripped of `name` & `custom_notes`/`notes`; `consent_logs.customer_id = NULL`; `audit_logs` records `CLIENT_ERASURE` + `subject_hash`); returns `{"erased": true, "audit_log": {"id": 1, "event": "CLIENT_ERASURE", "actor_role": "admin", "cafe_id": 1, "subject_hash": "...", "erased_at_utc": "..."}}`.
  - `404 Not Found` | `403 Forbidden` | `401 Unauthorized`.

### `POST /api/customers/:id/recipes`, `PATCH /api/recipes/:id`, `DELETE /api/recipes/:id`
- **REQ / AC:** REQ-004 (`AC-004.1`..`AC-004.3`), REQ-005 (`AC-005.1`..`AC-005.4`)
- **Auth / Role:** `Barista` or `Admin`
- **`POST /api/customers/:id/recipes` Request:**
  ```json
  {
    "name": "Капучино на овсяном",
    "base": "cappuccino",
    "volume": "300 ml",
    "milk": "oat",
    "shots": 2,
    "syrup": "none",
    "sugar": "none",
    "temperature": "standard",
    "toppings": "cinnamon",
    "custom_notes": "",
    "is_favorite": true,
    "is_usual": true
  }
  ```
  *(Note: In API requests `is_usual` defaults to `false` if omitted; the Tablet UI form pre-checks `is_usual=true` when `customer.recipes.length === 0` per `AC-005.4`.)*
- **Responses:**
  - `201 Created` / `200 OK`: `{"recipe": {...}}` (runs `BEGIN IMMEDIATE` atomic `is_usual` swap when `is_usual=true`).
  - `400 Bad Request`: Dictionary/range/`custom_notes > 500` error with `field_errors`.
  - `404 Not Found`.

### `POST /api/customers/:id/usual-order`, `POST /api/orders`, `POST /api/orders/:id/undo`, `GET /api/customers/:id/orders`
- **REQ / AC:** REQ-001 (`AC-001.3`), REQ-006 (`AC-006.1`..`AC-006.5`), REQ-010 (`AC-010.1`..`AC-010.3`)
- **Auth / Role:** `Barista` or `Admin`
- **`POST /api/customers/:id/usual-order` Request:** `{"cafe_id": 1}`
  - `201 Created`: `{"order": {...}, "customer_order_count": 4}`
  - `400 Bad Request` (`INVALID_CAFE_ID`), `404 Not Found`, `409 Conflict` (`{"error": "Usual recipe is not set for this customer", "code": "USUAL_RECIPE_NOT_SET"}`).
- **`POST /api/orders` Request:** `{"customer_id": 1, "cafe_id": 1, "recipe_id": 10}` OR `{"customer_id": 1, "cafe_id": 1, "source_order_id": 55}` (`AC-006.2`, `AC-010.3`)
  - `201 Created`: `{"order": {...}, "customer_order_count": 5}`
  - `400 Bad Request` | `404 Not Found`.
- **`POST /api/orders/:id/undo`:**
  - `200 OK` (when `nowUtc - created_at <= 10000 ms`): sets `status='cancelled'`, `cancelled_at=UTC_NOW`, returns `{"order": {...}, "customer_order_count": 4}`.
  - `409 Conflict` (`{"error": "10-second undo window has expired", "code": "UNDO_WINDOW_EXPIRED"}` when `> 10000 ms`, or `ORDER_ALREADY_CANCELLED` if already cancelled).
- **`GET /api/customers/:id/orders`:**
  - `200 OK`: `{"orders": [...up to 20 active orders with cafe_name and recipe_snapshot...], "total_active_count": 5}`.

### `GET /api/admin/consent-logs` & `GET /api/admin/audit-logs`
- **REQ / AC:** REQ-009 (`AC-009.2`, `AC-009.3`), REQ-008 (`AC-008.1`)
- **Auth / Role:** `Admin` only (`401` unauthenticated, `403` for `Barista`)
- **Responses (`200 OK`):** `{"consent_logs": [...]}` / `{"audit_logs": [{"id": 1, "event": "CLIENT_ERASURE", "actor_role": "admin", "cafe_id": 1, "subject_hash": "...", "created_at": "...", "erased_at_utc": "..."}]}`.

### `GET /api/public/share/:token`, `GET /my`, `GET /my/:token`
- **REQ / AC:** REQ-005 (`AC-005.2`), REQ-007 (`AC-007.1`..`AC-007.4`), NFR-002, NFR-003
- **Auth / Role:** Public read-only (`GET` only; `POST`/`PUT`/`PATCH`/`DELETE` return `405 Method Not Allowed`)
- **`GET /api/public/share/:token` `200 OK`:**
  ```json
  {
    "customer_name": "Анна Смирнова",
    "recipes": [
      {
        "name": "Капучино на овсяном",
        "base": "cappuccino",
        "volume": "300 ml",
        "milk": "oat",
        "shots": 2,
        "syrup": "none",
        "sugar": "none",
        "temperature": "standard",
        "toppings": "cinnamon",
        "custom_notes": "корица сверху",
        "is_favorite": true,
        "is_usual": true
      }
    ]
  }
  ```
  *(Strictly omits `phone`, `phone_normalized`, `notes`, `orders`, `share_token`, `customer_id`, `recipe_id`.)*
- **`GET /my/:token`:** Returns `200 OK` SSR HTML (with `escapeHtml` on every string) or **`404 Not Found`** neutral HTML page when missing/revoked/erased.

---

## 6. Folder Structure

Directory boundaries are isolated by layer and domain slice so `Planner` (`04-tasks.yaml`) can schedule up to `4` parallel developer worktrees with non-overlapping `owns` globs.

```text
projects/coffee-memory/
├── .sdd/
│   ├── 00-brief.md
│   ├── 01-spec.md
│   ├── 02-questions.md
│   ├── 03-design.md
│   ├── 04-tasks.yaml
│   └── openapi.yaml
├── package.json
├── tsconfig.json
├── vitest.config.ts
├── playwright.config.ts
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── src/
│   ├── config/
│   │   └── env.ts
│   ├── domain/
│   │   ├── types.ts
│   │   ├── modifiers.ts
│   │   ├── phone.ts
│   │   └── sorting.ts
│   ├── db/
│   │   ├── connection.ts
│   │   ├── schema.ts
│   │   └── seed.ts
│   ├── repositories/
│   │   ├── cafeRepo.ts
│   │   ├── staffRepo.ts
│   │   ├── customerRepo.ts
│   │   ├── recipeRepo.ts
│   │   ├── orderRepo.ts
│   │   └── logRepo.ts
│   ├── services/
│   │   ├── authService.ts
│   │   ├── cafeService.ts
│   │   ├── customerService.ts
│   │   ├── recipeService.ts
│   │   └── orderService.ts
│   ├── middleware/
│   │   └── authMiddleware.ts
│   ├── routes/
│   │   ├── healthRoutes.ts
│   │   ├── authRoutes.ts
│   │   ├── cafeRoutes.ts
│   │   ├── customerRoutes.ts
│   │   ├── recipeRoutes.ts
│   │   ├── orderRoutes.ts
│   │   ├── adminLogRoutes.ts
│   │   └── publicShareRoutes.ts
│   ├── public/
│   │   ├── index.html
│   │   ├── styles.css
│   │   └── js/
│   │       ├── api.js
│   │       ├── app.js
│   │       ├── customerPanel.js
│   │       ├── recipeEditor.js
│   │       └── adminPanel.js
│   ├── app.ts
│   └── server.ts
└── tests/
    ├── domain/
    │   ├── phone.test.ts
    │   ├── modifiers.test.ts
    │   └── sorting.test.ts
    ├── db/
    │   ├── schema.test.ts
    │   └── performance.test.ts
    ├── services/
    │   ├── authService.test.ts
    │   ├── customerService.test.ts
    │   ├── recipeService.test.ts
    │   └── orderService.test.ts
    ├── api/
    │   ├── auth-customers.test.ts
    │   ├── openapi-contract.test.ts
    │   ├── public-share.test.ts
    │   └── recipes-orders.test.ts
    ├── e2e/
    │   └── coffee-memory.e2e.test.ts
    └── playwright/
        └── browser.spec.ts
```

---

## 7. Architecture Decision Records (ADRs)

### ADR-001: Node.js 24 Built-in `node:sqlite` (`DatabaseSync`) Instead of `better-sqlite3` or External RDBMS
- **Context:** MVP runs across `3` cafes with `<= 5,000` customers and `<= 25,000` recipes/orders (`NFR-001`), must run reliably on Windows developers' machines and inside lightweight Docker Compose containers without C++ compiler toolchains (`node-gyp`).
- **Decision:** Use Node.js `v24.15.0`'s built-in synchronous `node:sqlite` (`DatabaseSync`) with `WAL` mode, `PRAGMA foreign_keys = ON`, parameterized `db.prepare()` statements, and an explicit `withTransaction()` (`BEGIN IMMEDIATE`) helper.
- **Alternatives Considered:** `better-sqlite3` (native C++ addon prone to Windows ABI/build failures), PostgreSQL (unnecessary operational complexity for single-node MVP), Prisma (heavy schema/engine overhead for simple SQLite queries).
- **Consequences:** Zero native compilation in Windows/Docker; synchronous atomic transactions prevent race conditions on `is_usual` swap and PD erasure; all `lastInsertRowid` values are cast with `Number(...)` to avoid `bigint` serialization quirks.

### ADR-002: Role PIN Authentication with `scrypt` + HMAC-SHA256 Signed `HttpOnly` Cookie (`<= 12h`)
- **Context:** `REQ-009` and `NFR-003` require lightweight `Barista` and `Admin` authentication without per-employee user CRUD, while strictly preventing privilege spoofing via raw `x-role` headers.
- **Decision:** Hash PINs using `node:crypto` `scryptSync` with 16-byte random salt and `timingSafeEqual`; issue HMAC-SHA256 signed `HttpOnly; SameSite=Lax` cookie `cm_session` with server-enforced TTL `<= 43200s` (`12h`). Reject all protected `/api/*` requests lacking a valid signed cookie with `401 Unauthorized`, ignoring any raw `x-role` header.
- **Alternatives Considered:** Client-sent `x-role` header (trivially spoofable, violates `AC-009.1`), external OAuth/SSO or staff user accounts table (out of scope per `01-spec.md`), `bcrypt` native addon (unnecessary C++ dependency).
- **Consequences:** Works identically in browser and API tests, supports Admin `Barista PIN` rotation (`AC-009.4`), and requires zero native dependencies.

### ADR-003: Hybrid PD Erasure with Immutable Order Analytics (`REQ-008`)
- **Context:** `152-ФЗ` / GDPR right-to-erasure requires total removal of customer PII and immediate invalidation of `share_token` and `phone_normalized`, while cafes still retain aggregated beverage statistics across the `3` points.
- **Decision:** Execute `DELETE /api/customers/:id` (`Admin` only) inside a single `BEGIN IMMEDIATE` transaction that: (1) sanitizes `orders.recipe_snapshot_json` to retain only non-PII drink attributes (`base`, `volume`, `milk`, `shots`, `syrup`, `sugar`, `temperature`, `toppings`), stripping `name` and `custom_notes`/`notes`; (2) sets `orders.customer_id = NULL`, `orders.recipe_id = NULL`, and `consent_logs.customer_id = NULL`; (3) hard-deletes `recipes` and `customers` (freeing `phone_normalized` and invalidating `/my/:token` to `404`); and (4) writes `CLIENT_ERASURE` + `HMAC-SHA256(auditSalt, customerId)` to `audit_logs`.
- **Alternatives Considered:** Full cascade deletion of `orders` (destroys cafe analytics), soft-deleting `customers` with `deleted_at` (leaves PII and blocks phone re-registration under unique index).
- **Consequences:** Zero residual PII in any table after erasure (`AC-008.1`, `AC-008.2`), immediate phone number reuse (`AC-003.4`), and intact anonymized beverage telemetry.

### ADR-004: Zero-Build Vanilla ESM Tablet UI + Server-Rendered `/my/:token` + Local SVG QR
- **Context:** Budget constraints (`00-brief.md`), fast tablet ergonomics (`NFR-002`), strict HTTP `404` / `405` semantics on `/my/:token` (`AC-007.2`, `AC-007.3`), and zero PII leakage (`NFR-003`).
- **Decision:** Serve Vanilla JS ESM modules (`src/public/`) directly via Hono static middleware without a frontend build pipeline, render `/my/:token` directly on the server via `escapeHtml()` SSR (returning true HTTP `404` on unknown/revoked tokens and `405` on non-GET requests), and generate QR codes locally as SVG via pure-JS `qrcode` (`GET /api/customers/:id/qr.svg`).
- **Alternatives Considered:** React + Vite build (extra build step and dual dependency tree), client-only SPA for `/my/:token` (returns HTTP `200` shell on missing tokens instead of `404`), external QR image API (leaks `share_token` to third parties and breaks offline Docker demos).
- **Consequences:** Instant startup, simple debugging, strict HTTP `404` and PII allowlist guarantees on `/my/:token`, and offline self-containment.

### ADR-005: Pre-Folded `name_folded` Column & Partial Unique Index for `is_usual`
- **Context:** SQLite's built-in `LOWER()`/`LIKE` is ASCII-only and fails on Cyrillic case-folding (`"Анна"` vs `"анна"`), while `REQ-005` requires strict uniqueness of at most one `is_usual=true` recipe per customer.
- **Decision:** Store JS-computed `name_folded = name.trim().toLowerCase()` indexed in `customers`, query Cyrillic/Latin names via `instr(name_folded, ?) > 0`, and enforce `CREATE UNIQUE INDEX idx_recipes_one_usual_per_customer ON recipes(customer_id) WHERE is_usual = 1` alongside the `BEGIN IMMEDIATE` swap transaction.
- **Alternatives Considered:** Loading all `5,000` customers into Node memory on every search, or compiling custom SQLite ICU extensions.
- **Consequences:** Sub-millisecond Cyrillic substring search on `5,000` rows (`NFR-001`) and database-enforced invariant against duplicate `is_usual` flags (`AC-005.1`).

---

## 8. Test Strategy

All automated tests tag exact `REQ-xxx` and `AC-xxx.y` identifiers in `describe`/`it` titles so `uv run factory trace coffee-memory --strict` maps every requirement and acceptance criterion cleanly. Full test suite runtime target is `<= 120 sec` (`NFR-004`).

- **Unit Tests (`tests/domain/`, `tests/services/`, `tests/db/`):**
  - `phone.test.ts`: E.164 normalization (`8...`, `7...`, `9...`, `+44...`), stripping spaces/parens/dashes, invalid rejections (`REQ-002`, `REQ-003`, `AC-002.2`, `AC-003.1`, `AC-003.2`).
  - `modifiers.test.ts` & `sorting.test.ts`: Curated dictionary bounds, `shots` `1..6`, `custom_notes <= 500`, deterministic sort `is_usual DESC, is_favorite DESC, updated_at DESC, id ASC` (`REQ-004`, `REQ-005`, `AC-004.1`..`AC-005.2`).
  - `schema.test.ts` & `performance.test.ts`: DB partial unique index, `ON DELETE SET NULL`/`CASCADE`, and `< 150 ms p95` search + `< 250 ms p95` repeat benchmark seeded with `5,000` customers and `25,000` recipes/orders (`NFR-001`).
  - `authService.test.ts`, `customerService.test.ts`, `recipeService.test.ts`, `orderService.test.ts`: `scrypt` hashing, `<= 12h` cookie expiry, atomic `is_usual` swap, injectable clock boundary at `10,000 ms` vs `10,001 ms` (`AC-006.3`, `AC-006.4`), hybrid PD erasure & snapshot sanitization (`AC-008.1`).
- **OpenAPI Contract & API Integration Tests (`tests/api/`):**
  - `openapi-contract.test.ts`: Parses `.sdd/openapi.yaml` (`OpenAPI 3.1.0`), verifies bidirectional route parity against `src/routes/*.ts` and mounted Hono routes, confirms `cm_session` cookie security scheme and `ErrorEnvelope`, and validates live `createApp` payloads (`/api/health`, auth, customers, recipes, orders, `/api/public/share/:token`) against OpenAPI schemas.
  - Exercise real Hono `app.request()` against isolated temporary SQLite DBs for every endpoint and negative path: `401` on raw `x-role` (`AC-009.1`), `403` on `Barista` calling Admin endpoints (`AC-008.3`, `AC-009.2`), `400` on missing/invalid `cafe_id` or missing PD consent (`AC-001.3`, `AC-003.2`), `409 DUPLICATE_PHONE` + re-registration after erasure (`AC-003.3`, `AC-003.4`), `409 USUAL_RECIPE_NOT_SET` (`AC-006.5`), `409 UNDO_WINDOW_EXPIRED` (`AC-006.4`), `GET /api/public/share/:token` & `/my/:token` strict PII omission, `404` after rotation/erasure, and `405` on mutating requests (`AC-007.1`..`AC-007.4`).
- **Real Headless Browser E2E & Responsive Tests (`tests/playwright/browser.spec.ts`, Playwright):**
  - `tests/playwright/browser.spec.ts` boots a live `@hono/node-server` TCP server backed by temporary SQLite storage and executes real headless Chromium journeys:
    1. Tablet counter journey (`1024x768`): Barista PIN login, Cafe #2 selection & `localStorage` persistence across `page.reload()` (`AC-001.1`), guest search & consent registration (`AC-003.1`), first recipe creation with pre-checked `is_usual=true` (`AC-005.4`), 1-click usual order repeat (`AC-006.1`), and `10s` soft undo rollback (`AC-006.3`).
    2. Responsive layout & touch-target audit (`NFR-002`): zero horizontal overflow (`scrollWidth <= innerWidth`) and `>= 44px x 44px` bounding boxes across visible primary controls at `768x1024` and `1366x768`.
    3. Mobile public share (`360x800`): unauthenticated `/my/:token` read-only view (`0` form/input/button/select controls, zero phone/notes PII leakage, zero horizontal overflow) and HTTP `404` neutral page for `/my/nonexistent` (`REQ-007`, `NFR-002`, `NFR-003`).
- **Coverage & Traceability Outputs:**
  - Vitest (`@vitest/coverage-v8`) enforces `>= 80%` lines/statements/functions coverage across `src/domain/`, `src/services/`, `src/repositories/`, `src/middleware/`, and `src/routes/` (`NFR-004`).
  - `vitest.config.ts` / `package.json` writes `reports/vitest.json` and `reports/junit.xml`; `playwright.config.ts` writes `reports/playwright-junit.xml`, consumed directly by `uv run factory trace coffee-memory --strict`.
