import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { verifyPin } from "../../src/domain/crypto.js";
import { getDatabasePragmas, isSqliteUniqueError, openDatabase, withTransaction } from "../../src/db/connection.js";
import { applySchema } from "../../src/db/schema.js";
import { bootstrapDatabase, INITIAL_CAFES, seedDatabase, seedDemoData } from "../../src/db/seed.js";

const tempDirs: string[] = [];

function createTempDbPath(): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cm-schema-"));
  tempDirs.push(dir);
  return path.join(dir, "test.db");
}

afterEach(() => {
  while (tempDirs.length > 0) {
    const dir = tempDirs.pop()!;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

describe("REQ-001 / REQ-005 / REQ-009 / NFR-003 SQLite Schema, Pragmas & Idempotent Seeding", () => {
  it("REQ-001 NFR-003 opens DatabaseSync with WAL, foreign_keys=ON, and busy_timeout=5000", () => {
    const dbPath = createTempDbPath();
    const db = openDatabase(dbPath);
    try {
      const pragmas = getDatabasePragmas(db);
      expect(pragmas.journalMode.toLowerCase()).toBe("wal");
      expect(pragmas.foreignKeys).toBe(1);
      expect(pragmas.busyTimeout).toBe(5000);
    } finally {
      db.close();
    }
  });

  it("REQ-001 REQ-009 AC-001.2 AC-009.3 AC-009.4 seeds 3 cafes, hashed PINs, and CSPRNG secrets idempotently without clobbering updates", () => {
    const dbPath = createTempDbPath();
    const { db, sessionSecret, auditSalt } = bootstrapDatabase(dbPath, {
      baristaPin: "1234",
      adminPin: "9999",
    });

    try {
      const cafes = db.prepare("SELECT id, slug, name, address FROM cafes ORDER BY id ASC").all() as Array<{
        id: number;
        slug: string;
        name: string;
        address: string;
      }>;
      expect(cafes).toHaveLength(3);
      expect(cafes.map((c) => c.name)).toEqual(INITIAL_CAFES.map((c) => c.name));

      const baristaRow = db
        .prepare("SELECT pin_hash FROM staff_config WHERE role = 'barista'")
        .get() as { pin_hash: string };
      const adminRow = db
        .prepare("SELECT pin_hash FROM staff_config WHERE role = 'admin'")
        .get() as { pin_hash: string };

      expect(baristaRow.pin_hash.startsWith("scrypt$")).toBe(true);
      expect(verifyPin("1234", baristaRow.pin_hash)).toBe(true);
      expect(verifyPin("9999", adminRow.pin_hash)).toBe(true);
      expect(sessionSecret).toMatch(/^[0-9a-f]{64}$/);
      expect(auditSalt).toMatch(/^[0-9a-f]{64}$/);

      // Rotate barista PIN & cafe metadata, then re-run seedDatabase idempotently.
      db.prepare("UPDATE staff_config SET pin_hash = 'scrypt$aa$bb' WHERE role = 'barista'").run();
      db.prepare("UPDATE cafes SET name = 'Updated Cafe 1' WHERE id = 1").run();

      const second = seedDatabase(db, { baristaPin: "1234", adminPin: "9999" });
      expect(second.sessionSecret).toBe(sessionSecret);
      expect(second.auditSalt).toBe(auditSalt);

      const baristaAfter = db
        .prepare("SELECT pin_hash FROM staff_config WHERE role = 'barista'")
        .get() as { pin_hash: string };
      const cafe1After = db.prepare("SELECT name FROM cafes WHERE id = 1").get() as { name: string };
      expect(baristaAfter.pin_hash).toBe("scrypt$aa$bb");
      expect(cafe1After.name).toBe("Updated Cafe 1");
    } finally {
      db.close();
    }
  });

  it("REQ-001 seeds sample demo guests/recipes/orders only when customers table is empty or requested", () => {
    const db = openDatabase(":memory:");
    try {
      applySchema(db);
      seedDatabase(db);
      const countBefore = (db.prepare("SELECT COUNT(*) AS cnt FROM customers").get() as { cnt: number }).cnt;
      expect(countBefore).toBe(0);

      expect(seedDemoData(db)).toBe(true);
      const countAfterFirst = (db.prepare("SELECT COUNT(*) AS cnt FROM customers").get() as { cnt: number }).cnt;
      expect(countAfterFirst).toBeGreaterThanOrEqual(2);

      expect(seedDemoData(db)).toBe(false);
      const countAfterSecond = (db.prepare("SELECT COUNT(*) AS cnt FROM customers").get() as { cnt: number }).cnt;
      expect(countAfterSecond).toBe(countAfterFirst);
    } finally {
      db.close();
    }
  });

  it("REQ-005 AC-005.1 enforces at most one is_usual=1 recipe per customer via partial unique index", () => {
    const db = openDatabase(":memory:");
    try {
      applySchema(db);
      seedDatabase(db);
      const now = new Date().toISOString();

      const res = db
        .prepare(
          "INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?, ?)",
        )
        .run("Анна", "анна", "+79991112233", "token_1234567890123456789012", now, now);
      const customerId = Number(res.lastInsertRowid);

      const insertRecipe = db.prepare(
        "INSERT INTO recipes (customer_id, name, base, volume, milk, shots, syrup, sugar, temperature, toppings, custom_notes, is_favorite, is_usual, created_at, updated_at) VALUES (?, ?, 'latte', '300 ml', 'oat', 2, 'none', 'none', 'standard', 'none', '', 0, ?, ?, ?)",
      );

      insertRecipe.run(customerId, "Usual 1", 1, now, now);
      insertRecipe.run(customerId, "Regular 2", 0, now, now);
      insertRecipe.run(customerId, "Regular 3", 0, now, now);

      expect(() => insertRecipe.run(customerId, "Duplicate Usual", 1, now, now)).toThrow();
    } finally {
      db.close();
    }
  });

  it("REQ-003 REQ-008 rolls back BEGIN IMMEDIATE transaction cleanly on failure", () => {
    const db = openDatabase(":memory:");
    try {
      applySchema(db);
      seedDatabase(db);

      expect(() =>
        withTransaction(db, () => {
          const now = new Date().toISOString();
          db.prepare(
            "INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?, ?)",
          ).run("Тест", "тест", "+79990001122", "tok_12345678901234567890", now, now);
          throw new Error("Simulated failure");
        }),
      ).toThrow("Simulated failure");

      const count = (db.prepare("SELECT COUNT(*) AS cnt FROM customers").get() as { cnt: number }).cnt;
      expect(count).toBe(0);
    } finally {
      db.close();
    }
  });

  it("REQ-005 supports nested SAVEPOINT inside withTransaction and detects SQLite UNIQUE errors", () => {
    const db = openDatabase(":memory:");
    try {
      applySchema(db);
      seedDatabase(db);
      const now = new Date().toISOString();

      withTransaction(db, () => {
        db.prepare(
          "INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?, ?)",
        ).run("Outer", "outer", "+79990001100", "tok_outer_1234567890123456", now, now);

        expect(() =>
          withTransaction(db, () => {
            db.prepare(
              "INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?, ?)",
            ).run("Inner", "inner", "+79990001101", "tok_inner_1234567890123456", now, now);
            throw new Error("Inner failure");
          }),
        ).toThrow("Inner failure");

        withTransaction(db, () => {
          db.prepare(
            "INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?, ?)",
          ).run("InnerOk", "innerok", "+79990001102", "tok_innerok_12345678901234", now, now);
        });
      });

      const names = (db.prepare("SELECT name FROM customers ORDER BY id ASC").all() as Array<{ name: string }>).map(
        (r) => r.name,
      );
      expect(names).toEqual(["Outer", "InnerOk"]);

      let uniqueErr: unknown;
      try {
        db.prepare(
          "INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?, ?)",
        ).run("Dup", "dup", "+79990001100", "tok_dup_123456789012345678", now, now);
      } catch (err) {
        uniqueErr = err;
      }
      expect(isSqliteUniqueError(uniqueErr)).toBe(true);
      expect(isSqliteUniqueError(new Error("other"))).toBe(false);
    } finally {
      db.close();
    }
  });
});
