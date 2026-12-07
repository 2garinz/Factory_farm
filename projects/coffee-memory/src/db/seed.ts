import { randomBytes } from "node:crypto";
import type { DatabaseSync } from "node:sqlite";
import { loadEnv } from "../config/env.js";
import { generateShareToken, hashPin } from "../domain/crypto.js";
import { buildRecipeSnapshot } from "../domain/modifiers.js";
import { foldName } from "../domain/phone.js";
import { openDatabase, withTransaction } from "./connection.js";
import { applySchema } from "./schema.js";

/**
 * Idempotent database bootstrap and seeding (REQ-001, REQ-009, NFR-003).
 */

export interface InitialCafeSeed {
  id: number;
  slug: string;
  name: string;
  address: string;
}

export const INITIAL_CAFES: readonly InitialCafeSeed[] = [
  {
    id: 1,
    slug: "chistye-prudy",
    name: "Кофейня №1 — Чистые пруды",
    address: "Чистопрудный бульвар, 12",
  },
  {
    id: 2,
    slug: "pokrovka",
    name: "Кофейня №2 — Покровка",
    address: "ул. Покровка, 27",
  },
  {
    id: 3,
    slug: "maroseyka",
    name: "Кофейня №3 — Маросейка",
    address: "ул. Маросейка, 9/2",
  },
] as const;

export interface SeedOptions {
  baristaPin?: string;
  adminPin?: string;
  sessionSecret?: string;
  auditSalt?: string;
  includeDemoData?: boolean;
  nowIso?: string;
}

export interface SeedResult {
  sessionSecret: string;
  auditSalt: string;
}

function resolveOrPersistSystemSecret(
  db: DatabaseSync,
  key: "session_secret" | "audit_salt",
  explicitValue: string | undefined,
  nowIso: string,
): string {
  if (explicitValue && explicitValue.trim().length > 0) {
    const trimmed = explicitValue.trim();
    db.prepare(
      "INSERT OR IGNORE INTO system_config (key, value, updated_at) VALUES (?, ?, ?)",
    ).run(key, trimmed, nowIso);
    return trimmed;
  }

  const existing = db
    .prepare("SELECT value FROM system_config WHERE key = ?")
    .get(key) as { value: string } | undefined;
  if (existing && existing.value.length > 0) {
    return existing.value;
  }

  const generated = randomBytes(32).toString("hex");
  db.prepare(
    "INSERT OR IGNORE INTO system_config (key, value, updated_at) VALUES (?, ?, ?)",
  ).run(key, generated, nowIso);

  const persisted = db
    .prepare("SELECT value FROM system_config WHERE key = ?")
    .get(key) as { value: string };
  return persisted.value;
}

/**
 * Seed the 3 cafes, staff scrypt PIN hashes, and CSPRNG system secrets idempotently.
 * Optionally seeds sample demo guests/recipes/orders only when customers table is empty.
 */
export function seedDatabase(db: DatabaseSync, options: SeedOptions = {}): SeedResult {
  const env = loadEnv();
  const nowIso = options.nowIso ?? new Date().toISOString();
  const baristaPin = options.baristaPin ?? env.BARISTA_PIN;
  const adminPin = options.adminPin ?? env.ADMIN_PIN;
  const explicitSessionSecret = options.sessionSecret ?? env.SESSION_SECRET;
  const explicitAuditSalt = options.auditSalt ?? env.AUDIT_SALT;

  const secrets = withTransaction(db, () => {
    const insertCafe = db.prepare(
      "INSERT OR IGNORE INTO cafes (id, slug, name, address, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
    );
    for (const cafe of INITIAL_CAFES) {
      insertCafe.run(cafe.id, cafe.slug, cafe.name, cafe.address, nowIso, nowIso);
    }

    const insertStaff = db.prepare(
      "INSERT OR IGNORE INTO staff_config (role, pin_hash, updated_at) VALUES (?, ?, ?)",
    );
    const existingBarista = db
      .prepare("SELECT role FROM staff_config WHERE role = 'barista'")
      .get();
    if (!existingBarista) {
      insertStaff.run("barista", hashPin(baristaPin), nowIso);
    }
    const existingAdmin = db
      .prepare("SELECT role FROM staff_config WHERE role = 'admin'")
      .get();
    if (!existingAdmin) {
      insertStaff.run("admin", hashPin(adminPin), nowIso);
    }

    const sessionSecret = resolveOrPersistSystemSecret(
      db,
      "session_secret",
      explicitSessionSecret,
      nowIso,
    );
    const auditSalt = resolveOrPersistSystemSecret(
      db,
      "audit_salt",
      explicitAuditSalt,
      nowIso,
    );

    return { sessionSecret, auditSalt };
  });

  if (options.includeDemoData) {
    seedDemoData(db, nowIso);
  }

  return secrets;
}

/**
 * Seed sample demo guests, recipes, consent logs, and orders ONLY if the customers table is empty.
 */
export function seedDemoData(db: DatabaseSync, nowIso: string = new Date().toISOString()): boolean {
  return withTransaction(db, () => {
    const row = db.prepare("SELECT COUNT(*) AS cnt FROM customers").get() as { cnt: number };
    if (Number(row.cnt) > 0) {
      return false;
    }

    const insertCustomer = db.prepare(
      "INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
    );
    const insertConsent = db.prepare(
      "INSERT INTO consent_logs (customer_id, consent_version, accepted, actor_role, cafe_id, created_at) VALUES (?, 'v1.0-152fz', 1, 'barista', ?, ?)",
    );
    const insertRecipe = db.prepare(
      "INSERT INTO recipes (customer_id, name, base, volume, milk, shots, syrup, sugar, temperature, toppings, custom_notes, is_favorite, is_usual, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    );
    const insertOrder = db.prepare(
      "INSERT INTO orders (customer_id, recipe_id, cafe_id, recipe_snapshot_json, status, is_usual_order, created_at, cancelled_at) VALUES (?, ?, ?, ?, 'active', ?, ?, NULL)",
    );

    const demoGuests = [
      {
        name: "Екатерина Волкова",
        phone: "+79010000001",
        notes: "Предпочитает без сахара и с тёплой пенкой",
        cafeId: 1,
        recipe: {
          name: "Капучино на овсяном",
          base: "cappuccino" as const,
          volume: "300 ml" as const,
          milk: "oat" as const,
          shots: 2,
          syrup: "none" as const,
          sugar: "none" as const,
          temperature: "warm" as const,
          toppings: "cinnamon" as const,
          custom_notes: "немного корицы сверху",
        },
      },
      {
        name: "Дмитрий Соколов",
        phone: "+79010000002",
        notes: "Всегда торопится утром",
        cafeId: 2,
        recipe: {
          name: "Двойной флэт уайт",
          base: "flat_white" as const,
          volume: "200 ml" as const,
          milk: "regular" as const,
          shots: 2,
          syrup: "none" as const,
          sugar: "none" as const,
          temperature: "standard" as const,
          toppings: "none" as const,
          custom_notes: "",
        },
      },
      {
        name: "Алёна Морозова",
        phone: "+79010000003",
        notes: "",
        cafeId: 3,
        recipe: {
          name: "Лавандовый раф",
          base: "raf" as const,
          volume: "400 ml" as const,
          milk: "lactose_free" as const,
          shots: 1,
          syrup: "lavender" as const,
          sugar: "1_spoon" as const,
          temperature: "extra_hot" as const,
          toppings: "none" as const,
          custom_notes: "поменьше пены",
        },
      },
    ];

    for (const guest of demoGuests) {
      const custRes = insertCustomer.run(
        guest.name,
        foldName(guest.name),
        guest.phone,
        guest.notes,
        generateShareToken(),
        nowIso,
        nowIso,
      );
      const customerId = Number(custRes.lastInsertRowid);
      insertConsent.run(customerId, guest.cafeId, nowIso);

      const rec = guest.recipe;
      const recRes = insertRecipe.run(
        customerId,
        rec.name,
        rec.base,
        rec.volume,
        rec.milk,
        rec.shots,
        rec.syrup,
        rec.sugar,
        rec.temperature,
        rec.toppings,
        rec.custom_notes,
        1,
        1,
        nowIso,
        nowIso,
      );
      const recipeId = Number(recRes.lastInsertRowid);
      const snapshotJson = JSON.stringify(buildRecipeSnapshot(rec));
      insertOrder.run(customerId, recipeId, guest.cafeId, snapshotJson, 1, nowIso);
    }

    return true;
  });
}

/**
 * Convenience helper to open SQLite DB, apply schema DDL, and run idempotent seeding.
 */
export function bootstrapDatabase(
  dbPath: string,
  options: SeedOptions = {},
): { db: DatabaseSync; sessionSecret: string; auditSalt: string } {
  const db = openDatabase(dbPath);
  applySchema(db);
  const secrets = seedDatabase(db, options);
  return { db, ...secrets };
}
