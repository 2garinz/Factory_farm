import type { DatabaseSync } from "node:sqlite";
import { withTransaction } from "../db/connection.js";
import {
  notFoundError,
  orderAlreadyCancelledError,
  usualRecipeNotSetError,
} from "../domain/errors.js";
import { buildRecipeSnapshot } from "../domain/modifiers.js";
import type {
  Order,
  OrderStatus,
  OrderWithCafe,
  RecipeSnapshot,
  SanitizedRecipeSnapshot,
} from "../domain/types.js";
import { assertWithinUndoWindow } from "../domain/undo.js";
import { createCafeRepo } from "./cafeRepo.js";
import { createRecipeRepo } from "./recipeRepo.js";

/**
 * Order repository supporting 1-click usual repeats, recipe/history repeats,
 * 10-second server-side soft undo, active-only counters, and top-20 cross-cafe history (REQ-006, REQ-010).
 */

interface RawOrderRow {
  id: number;
  customer_id: number | null;
  recipe_id: number | null;
  cafe_id: number;
  recipe_snapshot_json: string;
  status: string;
  is_usual_order: number;
  created_at: string;
  cancelled_at: string | null;
  cafe_name?: string;
}

function parseSnapshot(jsonStr: string): RecipeSnapshot | SanitizedRecipeSnapshot {
  return JSON.parse(jsonStr) as RecipeSnapshot | SanitizedRecipeSnapshot;
}

function mapOrderRow(row: RawOrderRow): Order {
  const jsonStr = String(row.recipe_snapshot_json);
  return {
    id: Number(row.id),
    customer_id: row.customer_id !== null ? Number(row.customer_id) : null,
    recipe_id: row.recipe_id !== null ? Number(row.recipe_id) : null,
    cafe_id: Number(row.cafe_id),
    recipe_snapshot_json: jsonStr,
    recipe_snapshot: parseSnapshot(jsonStr),
    status: row.status as OrderStatus,
    is_usual_order: Boolean(Number(row.is_usual_order)),
    created_at: String(row.created_at),
    cancelled_at: row.cancelled_at !== null ? String(row.cancelled_at) : null,
  };
}

function mapOrderWithCafeRow(row: RawOrderRow): OrderWithCafe {
  return {
    ...mapOrderRow(row),
    cafe_name: String(row.cafe_name ?? ""),
  };
}

export interface OrderMutationResult {
  order: OrderWithCafe;
  customerOrderCount: number;
}

export interface OrderRepo {
  findById(orderId: number): Order | null;
  findByIdWithCafe(orderId: number): OrderWithCafe | null;
  createFromRecipe(
    params: { customerId: number; cafeId: number; recipeId: number; isUsualOrder?: boolean },
    nowIso?: string,
  ): OrderMutationResult;
  createUsualOrder(params: { customerId: number; cafeId: number }, nowIso?: string): OrderMutationResult;
  createFromSourceOrder(
    params: { customerId: number; cafeId: number; sourceOrderId: number },
    nowIso?: string,
  ): OrderMutationResult;
  undoOrder(orderId: number, nowMs?: number): OrderMutationResult;
  countActiveByCustomerId(customerId: number): number;
  listRecentActiveByCustomerId(customerId: number, limit?: number): OrderWithCafe[];
}

export function createOrderRepo(db: DatabaseSync): OrderRepo {
  const cafeRepo = createCafeRepo(db);
  const recipeRepo = createRecipeRepo(db);

  const selectCustomerExistsStmt = db.prepare("SELECT id FROM customers WHERE id = ?");
  const selectByIdStmt = db.prepare("SELECT * FROM orders WHERE id = ?");
  const selectByIdWithCafeStmt = db.prepare(`
    SELECT o.*, c.name AS cafe_name
    FROM orders o
    JOIN cafes c ON c.id = o.cafe_id
    WHERE o.id = ?
  `);
  const insertOrderStmt = db.prepare(`
    INSERT INTO orders (customer_id, recipe_id, cafe_id, recipe_snapshot_json, status, is_usual_order, created_at, cancelled_at)
    VALUES (?, ?, ?, ?, 'active', ?, ?, NULL)
  `);
  const cancelOrderStmt = db.prepare(
    "UPDATE orders SET status = 'cancelled', cancelled_at = ? WHERE id = ?",
  );
  const countActiveStmt = db.prepare(
    "SELECT COUNT(*) AS cnt FROM orders WHERE customer_id = ? AND status = 'active'",
  );
  const selectRecentActiveStmt = db.prepare(`
    SELECT o.*, c.name AS cafe_name
    FROM orders o
    JOIN cafes c ON c.id = o.cafe_id
    WHERE o.customer_id = ? AND o.status = 'active'
    ORDER BY o.created_at DESC, o.id DESC
    LIMIT ?
  `);

  function findById(orderId: number): Order | null {
    if (!Number.isInteger(orderId) || orderId < 1) {
      return null;
    }
    const row = selectByIdStmt.get(orderId) as RawOrderRow | undefined;
    return row ? mapOrderRow(row) : null;
  }

  function findByIdWithCafe(orderId: number): OrderWithCafe | null {
    if (!Number.isInteger(orderId) || orderId < 1) {
      return null;
    }
    const row = selectByIdWithCafeStmt.get(orderId) as RawOrderRow | undefined;
    return row ? mapOrderWithCafeRow(row) : null;
  }

  function countActiveByCustomerId(customerId: number): number {
    const row = countActiveStmt.get(customerId) as { cnt: number };
    return Number(row.cnt);
  }

  function insertOrderInternal(
    customerId: number,
    recipeId: number | null,
    cafeId: number,
    snapshot: RecipeSnapshot,
    isUsualOrder: boolean,
    nowIso: string,
  ): OrderMutationResult {
    const snapshotJson = JSON.stringify(buildRecipeSnapshot(snapshot));
    const res = insertOrderStmt.run(
      customerId,
      recipeId,
      cafeId,
      snapshotJson,
      isUsualOrder ? 1 : 0,
      nowIso,
    );
    const orderId = Number(res.lastInsertRowid);
    return {
      order: findByIdWithCafe(orderId)!,
      customerOrderCount: countActiveByCustomerId(customerId),
    };
  }

  return {
    findById,
    findByIdWithCafe,
    countActiveByCustomerId,

    createFromRecipe(
      params: { customerId: number; cafeId: number; recipeId: number; isUsualOrder?: boolean },
      nowIso: string = new Date().toISOString(),
    ): OrderMutationResult {
      return withTransaction(db, () => {
        cafeRepo.requireExists(params.cafeId);
        if (!selectCustomerExistsStmt.get(params.customerId)) {
          throw notFoundError("Customer not found");
        }
        const recipe = recipeRepo.findById(params.recipeId);
        if (!recipe || recipe.customer_id !== params.customerId) {
          throw notFoundError("Recipe not found");
        }

        return insertOrderInternal(
          params.customerId,
          recipe.id,
          params.cafeId,
          recipe,
          Boolean(params.isUsualOrder),
          nowIso,
        );
      });
    },

    createUsualOrder(
      params: { customerId: number; cafeId: number },
      nowIso: string = new Date().toISOString(),
    ): OrderMutationResult {
      return withTransaction(db, () => {
        cafeRepo.requireExists(params.cafeId);
        if (!selectCustomerExistsStmt.get(params.customerId)) {
          throw notFoundError("Customer not found");
        }
        const usualRecipe = recipeRepo.findUsualByCustomerId(params.customerId);
        if (!usualRecipe) {
          throw usualRecipeNotSetError();
        }

        return insertOrderInternal(
          params.customerId,
          usualRecipe.id,
          params.cafeId,
          usualRecipe,
          true,
          nowIso,
        );
      });
    },

    createFromSourceOrder(
      params: { customerId: number; cafeId: number; sourceOrderId: number },
      nowIso: string = new Date().toISOString(),
    ): OrderMutationResult {
      return withTransaction(db, () => {
        cafeRepo.requireExists(params.cafeId);
        if (!selectCustomerExistsStmt.get(params.customerId)) {
          throw notFoundError("Customer not found");
        }
        const sourceOrder = findById(params.sourceOrderId);
        if (
          !sourceOrder ||
          sourceOrder.customer_id !== params.customerId ||
          sourceOrder.status !== "active"
        ) {
          throw notFoundError("Source order not found");
        }

        const snap = sourceOrder.recipe_snapshot as RecipeSnapshot;
        const normalizedSnapshot: RecipeSnapshot = {
          name: snap.name ?? "Повтор напитка",
          base: snap.base,
          volume: snap.volume,
          milk: snap.milk,
          shots: snap.shots,
          syrup: snap.syrup,
          sugar: snap.sugar,
          temperature: snap.temperature,
          toppings: snap.toppings,
          custom_notes: snap.custom_notes ?? "",
        };

        return insertOrderInternal(
          params.customerId,
          sourceOrder.recipe_id,
          params.cafeId,
          normalizedSnapshot,
          false,
          nowIso,
        );
      });
    },

    undoOrder(orderId: number, nowMs: number = Date.now()): OrderMutationResult {
      return withTransaction(db, () => {
        const existing = findById(orderId);
        if (!existing) {
          throw notFoundError("Order not found");
        }
        if (existing.status === "cancelled") {
          throw orderAlreadyCancelledError();
        }

        assertWithinUndoWindow(existing.created_at, nowMs);

        const cancelledAtIso = new Date(nowMs).toISOString();
        cancelOrderStmt.run(cancelledAtIso, orderId);

        const updated = findByIdWithCafe(orderId)!;
        const customerOrderCount =
          updated.customer_id !== null ? countActiveByCustomerId(updated.customer_id) : 0;

        return {
          order: updated,
          customerOrderCount,
        };
      });
    },

    listRecentActiveByCustomerId(customerId: number, limit = 20): OrderWithCafe[] {
      const safeLimit = Math.max(1, Math.min(100, Math.floor(limit)));
      const rows = selectRecentActiveStmt.all(customerId, safeLimit) as unknown as RawOrderRow[];
      return rows.map(mapOrderWithCafeRow);
    },
  };
}
