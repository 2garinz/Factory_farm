import type { DatabaseSync } from "node:sqlite";

/**
 * Canonical SQLite DDL matching 03-design.md Section 4 (REQ-001..REQ-010, NFR-001, NFR-003).
 */
export const SCHEMA_SQL = `
CREATE TABLE IF NOT EXISTS cafes (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  address TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  name_folded TEXT NOT NULL,
  phone_normalized TEXT NOT NULL,
  notes TEXT NOT NULL DEFAULT '',
  share_token TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_phone_normalized
  ON customers(phone_normalized);

CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_share_token
  ON customers(share_token);

CREATE INDEX IF NOT EXISTS idx_customers_name_folded
  ON customers(name_folded);

CREATE TABLE IF NOT EXISTS recipes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  base TEXT NOT NULL CHECK (base IN ('espresso', 'americano', 'cappuccino', 'latte', 'flat_white', 'raf', 'filter')),
  volume TEXT NOT NULL CHECK (volume IN ('200 ml', '300 ml', '400 ml')),
  milk TEXT NOT NULL CHECK (milk IN ('regular', 'oat', 'almond', 'coconut', 'soy', 'lactose_free', 'none')),
  shots INTEGER NOT NULL CHECK (shots BETWEEN 1 AND 6),
  syrup TEXT NOT NULL DEFAULT 'none' CHECK (syrup IN ('none', 'vanilla', 'caramel', 'hazelnut', 'salted_caramel', 'lavender')),
  sugar TEXT NOT NULL CHECK (sugar IN ('none', '1_spoon', '2_spoons', '3_spoons', 'sweetener')),
  temperature TEXT NOT NULL CHECK (temperature IN ('standard', 'extra_hot', 'warm', 'iced')),
  toppings TEXT NOT NULL DEFAULT 'none' CHECK (toppings IN ('none', 'cinnamon', 'cocoa', 'chocolate', 'nutmeg')),
  custom_notes TEXT NOT NULL DEFAULT '',
  is_favorite INTEGER NOT NULL DEFAULT 0 CHECK (is_favorite IN (0, 1)),
  is_usual INTEGER NOT NULL DEFAULT 0 CHECK (is_usual IN (0, 1)),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_recipes_one_usual_per_customer
  ON recipes(customer_id)
  WHERE is_usual = 1;

CREATE INDEX IF NOT EXISTS idx_recipes_customer_sort
  ON recipes(customer_id, is_usual DESC, is_favorite DESC, updated_at DESC, id ASC);

CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
  recipe_id INTEGER REFERENCES recipes(id) ON DELETE SET NULL,
  cafe_id INTEGER NOT NULL REFERENCES cafes(id) ON DELETE RESTRICT,
  recipe_snapshot_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled')),
  is_usual_order INTEGER NOT NULL DEFAULT 0 CHECK (is_usual_order IN (0, 1)),
  created_at TEXT NOT NULL,
  cancelled_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_orders_customer_active
  ON orders(customer_id, status, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_orders_cafe_status
  ON orders(cafe_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS consent_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
  consent_version TEXT NOT NULL,
  accepted INTEGER NOT NULL CHECK (accepted = 1),
  actor_role TEXT NOT NULL CHECK (actor_role IN ('barista', 'admin')),
  cafe_id INTEGER NOT NULL REFERENCES cafes(id) ON DELETE RESTRICT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_consent_logs_customer
  ON consent_logs(customer_id);

CREATE TABLE IF NOT EXISTS audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event TEXT NOT NULL,
  actor_role TEXT NOT NULL CHECK (actor_role IN ('barista', 'admin')),
  cafe_id INTEGER REFERENCES cafes(id) ON DELETE RESTRICT,
  subject_hash TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS staff_config (
  role TEXT PRIMARY KEY CHECK (role IN ('barista', 'admin')),
  pin_hash TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS system_config (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
`;

/**
 * Apply schema DDL idempotently on an open DatabaseSync instance.
 */
export function applySchema(db: DatabaseSync): void {
  db.exec(SCHEMA_SQL);
}
