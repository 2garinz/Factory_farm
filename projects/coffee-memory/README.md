# Coffee Memory MVP

> **EN:** Lightweight tablet & mobile web application for a 3-location coffee shop chain to remember guests' coffee preferences, repeat "the usual" order in 1 click (with a 10-second undo window), share read-only personal recipe pages via QR code (`/my/:token`), and comply with personal data regulations (152-FZ / GDPR).
>
> **RU:** Лёгкое веб-приложение для сети из 3 кофеен: мгновенный поиск гостя на планшете, повтор напитка «Как обычно» в 1 клик (с 10-секундной мягкой отменой), персональная read-only страница рецептов `/my/:token` по QR-коду и гибридное удаление ПДн (152-ФЗ / GDPR).

---

## Overview / Обзор

- **Runtime:** Node.js `24` (built-in `node:sqlite` `DatabaseSync` with WAL + `node:crypto`) — **zero native C++ addons** (no `better-sqlite3`, no `node-gyp`, no `python3` or `build-essential`).
- **Backend:** TypeScript `5.8` (`strict: true`, ESM `NodeNext`) + [Hono](https://hono.dev/) (`@hono/node-server`) + pure-JS `qrcode` SVG generation.
- **Frontend:** Zero-build Vanilla ESM tablet SPA (`src/public/`, `768px`–`1366px`) + server-rendered read-only guest view `/my/:token` (`360px`–`1440px`).
- **Pre-seeded Locations (3 cafes):**
  1. `id=1` (`chistye-prudy`) — Кофейня №1 — Чистые пруды
  2. `id=2` (`pokrovka`) — Кофейня №2 — Покровка
  3. `id=3` (`maroseyka`) — Кофейня №3 — Маросейка

---

## Features & Requirements Traceability (`REQ-001`..`REQ-010`)

| Requirement | Capability (EN / RU) |
|---|---|
| **REQ-001** | Active location (`cafe_id`) selector persisted in tablet `localStorage` across `F5`, validated server-side on every order and consent entry, backed by a unified database across all 3 cafes. / Выбор активной кофейни из 3 предзаведённых точек (`localStorage`) и единая база гостей. |
| **REQ-002** | Sub-150 ms p95 guest search (up to 5,000 guests) by normalized E.164 phone / last 4 digits or case-folded Cyrillic/Latin name (`>= 2` chars), showing the usual drink and 1-click repeat button. / Быстрый поиск по телефону или имени (`< 150 ms`). |
| **REQ-003** | Guest registration requiring valid E.164 phone (`8`/`7`/`9...` -> `+7XXXXXXXXXX` or strict `+<10..15 digits>`), unique `phone_normalized` (`409 DUPLICATE_PHONE`), mandatory 152-ФЗ / GDPR consent in `consent_logs`, and `>= 128-bit` (192-bit) `share_token`. / Регистрация гостя с телефоном E.164 и фиксацией согласия ПДн. |
| **REQ-004** | Structured recipe CRUD validated against the fixed curated coffee modifier dictionary (`base`, `volume` `200/300/400 ml`, `milk`, `shots` `1..6`, `syrup`, `sugar`, `temperature`, `toppings`, `custom_notes <= 500`). / Структурированный рецепт по фиксированному словарю модификаторов. |
| **REQ-005** | Favorite (`is_favorite`) and single usual (`is_usual`, pre-checked for the first recipe, atomic `BEGIN IMMEDIATE` swap) flags with deterministic sort order (`is_usual DESC, is_favorite DESC, updated_at DESC, id ASC`). / Избранное, «Как обычно» и детерминированная сортировка. |
| **REQ-006** | 1-click "Repeat Usual" (`409 USUAL_RECIPE_NOT_SET` if unset) or recipe repeat with immutable `recipe_snapshot`, active `order_count`, and 10-second soft undo (`status='cancelled'`, `409 UNDO_WINDOW_EXPIRED` after 10 s). / Повтор в 1 клик и 10-секундная мягкая отмена. |
| **REQ-007** | Public read-only guest view `/my/:token` & `/api/public/share/:token` shared via local SVG QR code & copy link—strictly excluding `phone`, internal `notes`, order history, and internal IDs; instant token rotation (`404` on revoked token, `405` on mutations). / Read-only страница гостя `/my/:token`, QR и ротация ссылки. |
| **REQ-008** | Admin-only transactional hybrid Personal Data erasure (`DELETE /api/customers/:id`): hard-deletes customer & recipes, frees `phone_normalized`, invalidates `share_token`, sets `orders.customer_id = NULL` & strips PII from `recipe_snapshot_json`, unlinks `consent_logs.customer_id`, and logs `CLIENT_ERASURE` with salted HMAC-SHA256 `subject_hash`. / Гибридное удаление ПДн администратором (право на забвение). |
| **REQ-009** | Role-based PIN authentication (`Barista` & `Admin`) with `scrypt` salted hashes, HMAC-SHA256 signed `HttpOnly` cookie session (`<= 12h`), rejection of raw `x-role` (`401`), Admin RBAC (`403` for Barista), 3-cafe metadata editing, `Barista PIN` rotation, and `Consent Log` / `Audit Log` views. / Ролевая PIN-авторизация и администрирование точек. |
| **REQ-010** | Cross-cafe recent order history (up to 20 `active` orders across all 3 cafes with cafe name and immutable snapshot, excluding `cancelled`, supporting 1-click repeat). / История последних заказов гостя по всем 3 кофейням. |

**Non-Functional Targets:** `< 150 ms` p95 search & `< 250 ms` p95 repeat (`NFR-001`), tablet `768px`–`1366px` & mobile `360px`–`1440px` with `>= 44 px` touch targets and `>= 4.5:1` contrast (`NFR-002`), `scrypt` + signed `HttpOnly` cookies + parameterized SQL + XSS escaping (`NFR-003`), and `>= 80%` automated test coverage (`NFR-004`).

---

## Local Development / Локальный запуск

### Prerequisites / Требования
- **Node.js `24+`** (tested with `v24.15.0`, required for built-in `node:sqlite`)
- **npm**

### Install & Verify / Установка и проверки

Run all commands inside `projects/coffee-memory/`:

```powershell
# 1. Install dependencies (pure JS + Node 24 built-ins; no C++ build tools needed)
npm install

# 2. Strict TypeScript check
npm run typecheck

# 3. Run unit, DB, API, and UI tests with coverage (>= 80% threshold)
npm test

# 4. Run development server with hot-reload (default: http://localhost:3000)
npm run dev
```

Additional build and CI test commands:

```powershell
# Compile TypeScript to dist/
npm run build

# Run compiled production server (requires prior npm run build)
npm start

# Run tests with JSON and JUnit coverage/report outputs (reports/vitest.json, reports/junit.xml)
npm run test:ci
```

Default URLs in local development:
- **Tablet Barista / Admin UI:** `http://localhost:3000/`
- **Guest Share Page (read-only):** `http://localhost:3000/my/<share_token>`
- **Healthcheck Endpoint:** `http://localhost:3000/api/health`

Default demo PINs when `BARISTA_PIN` / `ADMIN_PIN` are not overridden:
- **Barista PIN:** `1234`
- **Admin PIN:** `9999`

---

## Docker Compose Quickstart / Запуск через Docker Compose

The container image uses a clean multi-stage `node:24-slim` build (no `python3`, `build-essential`, or `node-gyp`), mounts a persistent named volume `coffee_memory_data` at `/app/data` for SQLite WAL files, and configures a healthcheck against `http://localhost:3000/api/health`.

### Local Demo Run

From `projects/coffee-memory/`:

```powershell
docker compose up --build
```

Or run in detached mode:

```powershell
docker compose up -d --build
```

Verify container health:

```powershell
docker compose ps
```

Stop containers (preserving SQLite data in `coffee_memory_data`):

```powershell
docker compose down
```

### Production Run with Overridden Secrets (PowerShell / Bash)

> [!WARNING]
> **Security Notice / Предупреждение о безопасности:**
> Default PINs (`BARISTA_PIN=1234`, `ADMIN_PIN=9999`) are **for local demos only**. Before deploying to staging or production, **always override `BARISTA_PIN`, `ADMIN_PIN`, `SESSION_SECRET`, and `AUDIT_SALT`** with strong, unique secrets, and set `COOKIE_SECURE=true` when serving behind HTTPS. Never commit `.env` files or secrets to Git.

Generate strong 32-byte (64 hex chars) secrets with Node 24:

```powershell
node -e "console.log('SESSION_SECRET=' + require('node:crypto').randomBytes(32).toString('hex')); console.log('AUDIT_SALT=' + require('node:crypto').randomBytes(32).toString('hex'))"
```

Start with production overrides (PowerShell):

```powershell
$env:BARISTA_PIN = "482910"
$env:ADMIN_PIN = "73910428"
$env:SESSION_SECRET = "<64-char-hex-secret>"
$env:AUDIT_SALT = "<64-char-hex-salt>"
$env:COOKIE_SECURE = "true"
docker compose up -d --build
```

*(Note: `BARISTA_PIN` and `ADMIN_PIN` are hashed with `scrypt` and seeded into `staff_config` on initial database creation. To rotate the Barista PIN on an existing database, use the Admin UI or `POST /api/admin/barista-pin`.)*

---

## Environment Variables / Переменные окружения

| Variable | Default (Local / Docker) | Required in Prod | Description |
|---|---|---|---|
| `PORT` | `3000` | No | HTTP server port (`1..65535`). |
| `DB_PATH` | `./data/coffee-memory.db` (local) / `/app/data/coffee-memory.db` (Docker) | Yes | SQLite database file path (WAL mode, `foreign_keys=ON`). |
| `NODE_ENV` | `production` (Docker) | Recommended | Node runtime environment mode. |
| `BARISTA_PIN` | `1234` | **CHANGE IN PROD** | Initial Barista role PIN (`4..16` digits, `scrypt` hashed into `staff_config`). **Must be changed from `1234` in production.** |
| `ADMIN_PIN` | `9999` | **CHANGE IN PROD** | Initial Admin role PIN (`4..16` digits, `scrypt` hashed into `staff_config`). **Must be changed from `9999` in production.** |
| `SESSION_SECRET` | Auto-generated CSPRNG in SQLite `system_config` if unset | **SET EXPLICITLY** | HMAC-SHA256 signing secret for `cm_session` `HttpOnly` cookies. **Set a dedicated 32+ byte secret in production.** |
| `AUDIT_SALT` | Auto-generated CSPRNG in SQLite `system_config` if unset | **SET EXPLICITLY** | HMAC-SHA256 salt for anonymized `audit_logs.subject_hash` (`CLIENT_ERASURE`). **Set a dedicated 32+ byte salt in production.** |
| `COOKIE_MAX_AGE_SEC` | `43200` | No | Session TTL in seconds (strictly enforced `1..43200`, i.e. `<= 12h` per `REQ-009` / `NFR-003`). |
| `COOKIE_SECURE` | `false` | `true` over HTTPS | Sets the `Secure` attribute on `cm_session` cookies (keep `false` for local HTTP `http://localhost:3000`). |
| `SEED_DEMO_DATA` | `true` (dev) / `false` (`NODE_ENV=production`) | No | When `true`, seeds sample demo guests/recipes on initial empty database creation. |

---

## API Endpoint Overview / Обзор API

All protected routes require a valid HMAC-SHA256 signed `HttpOnly` cookie (`cm_session`). Unsigned headers such as raw `x-role` are always rejected with `401 Unauthorized`.

### Public & Health

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /api/health` | Public | Healthcheck & SQLite connectivity check (`{"ok":true,"db":"connected","cafes":3}`) |
| `GET /api/public/share/:token` | Public (`GET` only; `405` on mutations) | Read-only guest name & sorted recipes JSON (strictly excludes `phone`, `notes`, `orders`, internal IDs) |
| `GET /my/:token` | Public (`GET` only; `405` on mutations) | Server-rendered read-only guest recipe page (`404` if missing, rotated, or erased) |

### Authentication (`REQ-009`)

| Method & Path | Role | Purpose |
|---|---|---|
| `POST /api/auth/login` | Public | Authenticate with `{ pin, role? }` and set `cm_session` cookie |
| `POST /api/auth/logout` | Public | Clear `cm_session` cookie |
| `GET /api/auth/me` | `Barista` / `Admin` | Return active session (`{"authenticated":true,"role":...}`, or `401` if unauthenticated) |

### Cafes & Modifiers (`REQ-001`, `REQ-004`, `REQ-009`)

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /api/cafes` | `Barista` / `Admin` | List the 3 pre-seeded coffee shop locations |
| `PATCH /api/cafes/:id` | `Admin` only (`403` for Barista) | Update `name` / `address` of one of the 3 cafes |
| `GET /api/modifiers` | `Barista` / `Admin` | Return fixed curated modifier dictionary (`base`, `volume`, `milk`, `shots`, `syrup`, `sugar`, `temperature`, `toppings`, `custom_notes_max_length: 500`) |

### Customers, QR & PD Erasure (`REQ-002`, `REQ-003`, `REQ-007`, `REQ-008`)

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /api/customers?q=...` | `Barista` / `Admin` | Search guests by phone fragment/E.164 or name (`>= 2` chars, `< 150 ms` p95) |
| `POST /api/customers` | `Barista` / `Admin` | Register guest (`cafe_id`, E.164 phone, `consent_accepted: true` -> `consent_logs`, `409 DUPLICATE_PHONE`) |
| `GET /api/customers/:id` | `Barista` / `Admin` | Fetch guest profile, `order_count`, sorted recipes, and up to 20 recent active orders |
| `PATCH /api/customers/:id` | `Barista` / `Admin` | Update guest `name`, `phone`, or `notes` |
| `POST /api/customers/:id/rotate-share-token` | `Barista` / `Admin` | Generate new 192-bit `share_token`, immediately invalidating previous `/my/:token` (`404`) |
| `GET /api/customers/:id/qr.svg` | `Barista` / `Admin` | Generate local SVG QR code for guest `/my/:token` URL |
| `DELETE /api/customers/:id` | `Admin` only (`403` for Barista) | Execute atomic hybrid PD erasure (`CLIENT_ERASURE` in `audit_logs`, zero residual PII) |

### Recipes (`REQ-004`, `REQ-005`)

| Method & Path | Role | Purpose |
|---|---|---|
| `POST /api/customers/:id/recipes` | `Barista` / `Admin` | Create structured recipe (atomic `BEGIN IMMEDIATE` `is_usual` swap when `is_usual=true`) |
| `PATCH /api/recipes/:id` | `Barista` / `Admin` | Update recipe parameters, `is_favorite`, or `is_usual` |
| `DELETE /api/recipes/:id` | `Barista` / `Admin` | Delete recipe |

### Orders & 10-Second Soft Undo (`REQ-006`, `REQ-010`)

| Method & Path | Role | Purpose |
|---|---|---|
| `POST /api/customers/:id/usual-order` | `Barista` / `Admin` | 1-click repeat of `is_usual=true` recipe for `cafe_id` (`409 USUAL_RECIPE_NOT_SET` if unset) |
| `POST /api/orders` | `Barista` / `Admin` | 1-click repeat by `{ customer_id, cafe_id, recipe_id }` or `{ customer_id, cafe_id, source_order_id }` |
| `POST /api/orders/:id/undo` | `Barista` / `Admin` | Soft-cancel order within `10 sec` (`status='cancelled'`, `409 UNDO_WINDOW_EXPIRED` after 10 s) |
| `GET /api/customers/:id/orders` | `Barista` / `Admin` | Fetch up to 20 recent `active` orders across all 3 cafes and `total_active_count` |

### Admin Operations (`REQ-008`, `REQ-009`)

| Method & Path | Role | Purpose |
|---|---|---|
| `POST /api/admin/barista-pin` | `Admin` only (`403` for Barista) | Rotate `Barista PIN` (re-hashes with fresh `scrypt` salt) |
| `GET /api/admin/consent-logs` | `Admin` only (`403` for Barista) | View 152-ФЗ / GDPR `Consent Log` |
| `GET /api/admin/audit-logs` | `Admin` only (`403` for Barista) | View `Audit Log` (`CLIENT_ERASURE` + salted HMAC-SHA256 `subject_hash`) |
