import { performance } from "node:perf_hooks";
import { describe, expect, it } from "vitest";
import { foldName } from "../../src/domain/phone.js";
import { openDatabase, withTransaction } from "../../src/db/connection.js";
import { applySchema } from "../../src/db/schema.js";
import { seedDatabase } from "../../src/db/seed.js";
import { createRepositories } from "../../src/repositories/index.js";

function p95(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const idx = Math.min(sorted.length - 1, Math.ceil(sorted.length * 0.95) - 1);
  return sorted[idx];
}

describe("NFR-001 / REQ-002 / REQ-006 Performance Benchmark (5,000 customers, 25,000+ recipes/orders)", () => {
  it("NFR-001 REQ-002 REQ-006 AC-002.1 achieves p95 search < 150 ms and p95 usual repeat < 250 ms", () => {
    const db = openDatabase(":memory:");
    try {
      applySchema(db);
      seedDatabase(db);
      const repos = createRepositories(db);

      const now = "2026-12-07T12:00:00.000Z";
      const targetCustomerIds: number[] = [];

      // Seed 5,000 customers, 10,000 recipes, and 15,000 orders (25,000 recipes+orders) in one transaction
      withTransaction(db, () => {
        const insertCustomer = db.prepare(
          "INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?, ?)",
        );
        const insertRecipe = db.prepare(
          "INSERT INTO recipes (customer_id, name, base, volume, milk, shots, syrup, sugar, temperature, toppings, custom_notes, is_favorite, is_usual, created_at, updated_at) VALUES (?, ?, 'cappuccino', '300 ml', 'oat', 2, 'none', 'none', 'standard', 'cinnamon', '', ?, ?, ?, ?)",
        );
        const insertOrder = db.prepare(
          "INSERT INTO orders (customer_id, recipe_id, cafe_id, recipe_snapshot_json, status, is_usual_order, created_at, cancelled_at) VALUES (?, ?, ?, ?, 'active', 1, ?, NULL)",
        );

        const snapshotJson = JSON.stringify({
          name: "Капучино на овсяном",
          base: "cappuccino",
          volume: "300 ml",
          milk: "oat",
          shots: 2,
          syrup: "none",
          sugar: "none",
          temperature: "standard",
          toppings: "cinnamon",
          custom_notes: "",
        });

        for (let i = 0; i < 5000; i += 1) {
          const suffix = String(1000000000 + i).slice(-9);
          const phone = `+79${suffix}`;
          const name = i % 100 === 0 ? `Алёна Смирнова ${i}` : `Гость Кофейни ${i}`;
          const custRes = insertCustomer.run(
            name,
            foldName(name),
            phone,
            `bench_tok_${String(i).padStart(20, "0")}`,
            now,
            now,
          );
          const customerId = Number(custRes.lastInsertRowid);
          targetCustomerIds.push(customerId);

          // 2 recipes per customer = 10,000 recipes
          const r1 = insertRecipe.run(customerId, "Капучино на овсяном", 1, 1, now, now);
          insertRecipe.run(customerId, "Американо", 0, 0, now, now);
          const recipeId = Number(r1.lastInsertRowid);

          // 3 orders per customer = 15,000 orders (total 25,000 recipes + orders)
          for (let o = 0; o < 3; o += 1) {
            insertOrder.run(customerId, recipeId, (o % 3) + 1, snapshotJson, now);
          }
        }
      });

      const custCount = (db.prepare("SELECT COUNT(*) AS cnt FROM customers").get() as { cnt: number }).cnt;
      const recipeCount = (db.prepare("SELECT COUNT(*) AS cnt FROM recipes").get() as { cnt: number }).cnt;
      const orderCount = (db.prepare("SELECT COUNT(*) AS cnt FROM orders").get() as { cnt: number }).cnt;
      expect(custCount).toBe(5000);
      expect(recipeCount).toBe(10000);
      expect(orderCount).toBe(15000);

      // Measure 40 searches mixing last-4 digits, E.164 phone, and Cyrillic folded name
      const queries = ["4567", "0999", "9000004200", "алена", "алёна смирнова 2500", "гость кофейни 499"];
      const searchLatenciesMs: number[] = [];
      for (let i = 0; i < 40; i += 1) {
        const q = queries[i % queries.length];
        const t0 = performance.now();
        const results = repos.customerRepo.search(q, 25);
        const dt = performance.now() - t0;
        searchLatenciesMs.push(dt);
        expect(results.length).toBeGreaterThan(0);
      }

      const searchP95 = p95(searchLatenciesMs);
      expect(searchP95).toBeLessThan(150);

      // Measure 30 1-click usual order repeats
      const repeatLatenciesMs: number[] = [];
      for (let i = 0; i < 30; i += 1) {
        const cid = targetCustomerIds[(i * 137) % targetCustomerIds.length];
        const t0 = performance.now();
        const created = repos.orderRepo.createUsualOrder({ customerId: cid, cafeId: (i % 3) + 1 });
        const dt = performance.now() - t0;
        repeatLatenciesMs.push(dt);
        expect(created.order.status).toBe("active");
      }

      const repeatP95 = p95(repeatLatenciesMs);
      expect(repeatP95).toBeLessThan(250);
    } finally {
      db.close();
    }
  });
});
