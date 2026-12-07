import type { DatabaseSync } from "node:sqlite";
import { withTransaction } from "../db/connection.js";
import { notFoundError } from "../domain/errors.js";
import { validateRecipeCreateInput, validateRecipeUpdateInput } from "../domain/modifiers.js";
import { sortRecipesDeterministic } from "../domain/sorting.js";
import type {
  CoffeeBase,
  CoffeeMilk,
  CoffeeSugar,
  CoffeeSyrup,
  CoffeeTemperature,
  CoffeeTopping,
  CoffeeVolume,
  Recipe,
} from "../domain/types.js";

/**
 * Repository for structured guest recipes, atomic is_usual swapping, and deterministic sorting (REQ-004, REQ-005).
 */

export interface RawRecipeRow {
  id: number;
  customer_id: number;
  name: string;
  base: string;
  volume: string;
  milk: string;
  shots: number;
  syrup: string;
  sugar: string;
  temperature: string;
  toppings: string;
  custom_notes: string;
  is_favorite: number;
  is_usual: number;
  created_at: string;
  updated_at: string;
}

export function mapRecipeRow(row: RawRecipeRow): Recipe {
  return {
    id: Number(row.id),
    customer_id: Number(row.customer_id),
    name: String(row.name),
    base: row.base as CoffeeBase,
    volume: row.volume as CoffeeVolume,
    milk: row.milk as CoffeeMilk,
    shots: Number(row.shots),
    syrup: row.syrup as CoffeeSyrup,
    sugar: row.sugar as CoffeeSugar,
    temperature: row.temperature as CoffeeTemperature,
    toppings: row.toppings as CoffeeTopping,
    custom_notes: String(row.custom_notes),
    is_favorite: Boolean(Number(row.is_favorite)),
    is_usual: Boolean(Number(row.is_usual)),
    created_at: String(row.created_at),
    updated_at: String(row.updated_at),
  };
}

export interface RecipeRepo {
  listByCustomerId(customerId: number): Recipe[];
  findById(recipeId: number): Recipe | null;
  findUsualByCustomerId(customerId: number): Recipe | null;
  create(customerId: number, input: unknown, nowIso?: string): Recipe;
  update(recipeId: number, patch: unknown, nowIso?: string): Recipe;
  delete(recipeId: number): void;
}

export function createRecipeRepo(db: DatabaseSync): RecipeRepo {
  const selectCustomerStmt = db.prepare("SELECT id FROM customers WHERE id = ?");
  const selectByIdStmt = db.prepare("SELECT * FROM recipes WHERE id = ?");
  const selectByCustomerStmt = db.prepare(
    "SELECT * FROM recipes WHERE customer_id = ? ORDER BY is_usual DESC, is_favorite DESC, updated_at DESC, id ASC",
  );
  const selectUsualStmt = db.prepare(
    "SELECT * FROM recipes WHERE customer_id = ? AND is_usual = 1 LIMIT 1",
  );
  const clearUsualStmt = db.prepare(
    "UPDATE recipes SET is_usual = 0 WHERE customer_id = ? AND is_usual = 1",
  );
  const clearOtherUsualStmt = db.prepare(
    "UPDATE recipes SET is_usual = 0 WHERE customer_id = ? AND is_usual = 1 AND id != ?",
  );
  const insertStmt = db.prepare(`
    INSERT INTO recipes (
      customer_id, name, base, volume, milk, shots, syrup, sugar,
      temperature, toppings, custom_notes, is_favorite, is_usual, created_at, updated_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
  `);
  const updateStmt = db.prepare(`
    UPDATE recipes SET
      name = ?, base = ?, volume = ?, milk = ?, shots = ?, syrup = ?,
      sugar = ?, temperature = ?, toppings = ?, custom_notes = ?,
      is_favorite = ?, is_usual = ?, updated_at = ?
    WHERE id = ?
  `);
  const deleteStmt = db.prepare("DELETE FROM recipes WHERE id = ?");

  function findById(recipeId: number): Recipe | null {
    if (!Number.isInteger(recipeId) || recipeId < 1) {
      return null;
    }
    const row = selectByIdStmt.get(recipeId) as RawRecipeRow | undefined;
    return row ? mapRecipeRow(row) : null;
  }

  return {
    listByCustomerId(customerId: number): Recipe[] {
      const rows = selectByCustomerStmt.all(customerId) as unknown as RawRecipeRow[];
      return sortRecipesDeterministic(rows.map(mapRecipeRow));
    },

    findById,

    findUsualByCustomerId(customerId: number): Recipe | null {
      const row = selectUsualStmt.get(customerId) as RawRecipeRow | undefined;
      return row ? mapRecipeRow(row) : null;
    },

    create(customerId: number, input: unknown, nowIso: string = new Date().toISOString()): Recipe {
      const validated = validateRecipeCreateInput(input);

      return withTransaction(db, () => {
        const cust = selectCustomerStmt.get(customerId);
        if (!cust) {
          throw notFoundError("Customer not found");
        }

        if (validated.is_usual) {
          clearUsualStmt.run(customerId);
        }

        const res = insertStmt.run(
          customerId,
          validated.name,
          validated.base,
          validated.volume,
          validated.milk,
          validated.shots,
          validated.syrup,
          validated.sugar,
          validated.temperature,
          validated.toppings,
          validated.custom_notes,
          validated.is_favorite ? 1 : 0,
          validated.is_usual ? 1 : 0,
          nowIso,
          nowIso,
        );

        const id = Number(res.lastInsertRowid);
        return findById(id)!;
      });
    },

    update(
      recipeId: number,
      patchInput: unknown,
      nowIso: string = new Date().toISOString(),
    ): Recipe {
      const patch = validateRecipeUpdateInput(patchInput);

      return withTransaction(db, () => {
        const existing = findById(recipeId);
        if (!existing) {
          throw notFoundError("Recipe not found");
        }

        const nextUsual = patch.is_usual !== undefined ? patch.is_usual : existing.is_usual;
        if (patch.is_usual === true) {
          clearOtherUsualStmt.run(existing.customer_id, existing.id);
        }

        updateStmt.run(
          patch.name ?? existing.name,
          patch.base ?? existing.base,
          patch.volume ?? existing.volume,
          patch.milk ?? existing.milk,
          patch.shots ?? existing.shots,
          patch.syrup ?? existing.syrup,
          patch.sugar ?? existing.sugar,
          patch.temperature ?? existing.temperature,
          patch.toppings ?? existing.toppings,
          patch.custom_notes ?? existing.custom_notes,
          (patch.is_favorite !== undefined ? patch.is_favorite : existing.is_favorite) ? 1 : 0,
          nextUsual ? 1 : 0,
          nowIso,
          recipeId,
        );

        return findById(recipeId)!;
      });
    },

    delete(recipeId: number): void {
      const res = deleteStmt.run(recipeId);
      if (Number(res.changes) === 0) {
        throw notFoundError("Recipe not found");
      }
    },
  };
}
