import type { DatabaseSync } from "node:sqlite";
import { invalidCafeIdError, notFoundError, validationError } from "../domain/errors.js";
import type { Cafe } from "../domain/types.js";

/**
 * Repository for the 3 pre-seeded cafes (REQ-001, REQ-009).
 */

interface RawCafeRow {
  id: number;
  slug: string;
  name: string;
  address: string;
  created_at: string;
  updated_at: string;
}

function mapCafeRow(row: RawCafeRow): Cafe {
  return {
    id: Number(row.id),
    slug: String(row.slug),
    name: String(row.name),
    address: String(row.address),
    created_at: String(row.created_at),
    updated_at: String(row.updated_at),
  };
}

export interface CafeRepo {
  list(): Cafe[];
  findById(id: number): Cafe | null;
  requireExists(id: unknown): Cafe;
  updateMetadata(id: number, patch: { name?: unknown; address?: unknown }, nowIso?: string): Cafe;
}

export function createCafeRepo(db: DatabaseSync): CafeRepo {
  const selectAllStmt = db.prepare(
    "SELECT id, slug, name, address, created_at, updated_at FROM cafes ORDER BY id ASC",
  );
  const selectByIdStmt = db.prepare(
    "SELECT id, slug, name, address, created_at, updated_at FROM cafes WHERE id = ?",
  );
  const updateStmt = db.prepare(
    "UPDATE cafes SET name = ?, address = ?, updated_at = ? WHERE id = ?",
  );

  function findById(id: number): Cafe | null {
    if (!Number.isInteger(id) || id < 1) {
      return null;
    }
    const row = selectByIdStmt.get(id) as RawCafeRow | undefined;
    return row ? mapCafeRow(row) : null;
  }

  return {
    list(): Cafe[] {
      const rows = selectAllStmt.all() as unknown as RawCafeRow[];
      return rows.map(mapCafeRow);
    },

    findById,

    requireExists(id: unknown): Cafe {
      if (typeof id !== "number" || !Number.isInteger(id) || id < 1) {
        throw invalidCafeIdError();
      }
      const cafe = findById(id);
      if (!cafe) {
        throw invalidCafeIdError();
      }
      return cafe;
    },

    updateMetadata(
      id: number,
      patch: { name?: unknown; address?: unknown },
      nowIso: string = new Date().toISOString(),
    ): Cafe {
      const existing = findById(id);
      if (!existing) {
        throw notFoundError("Cafe not found");
      }

      const fieldErrors: Record<string, string> = {};
      let nextName = existing.name;
      let nextAddress = existing.address;
      let hasChange = false;

      if (patch.name !== undefined) {
        if (typeof patch.name !== "string") {
          fieldErrors.name = "Cafe name must be a string";
        } else {
          const trimmed = patch.name.trim();
          if (trimmed.length === 0 || trimmed.length > 120) {
            fieldErrors.name = "Cafe name must be 1..120 characters";
          } else {
            nextName = trimmed;
            hasChange = true;
          }
        }
      }

      if (patch.address !== undefined) {
        if (typeof patch.address !== "string") {
          fieldErrors.address = "Cafe address must be a string";
        } else {
          const trimmed = patch.address.trim();
          if (trimmed.length === 0 || trimmed.length > 240) {
            fieldErrors.address = "Cafe address must be 1..240 characters";
          } else {
            nextAddress = trimmed;
            hasChange = true;
          }
        }
      }

      if (Object.keys(fieldErrors).length > 0) {
        throw validationError("Cafe metadata validation failed", fieldErrors);
      }

      if (!hasChange) {
        throw validationError("Provide at least name or address to update", {
          body: "No updatable fields provided",
        });
      }

      updateStmt.run(nextName, nextAddress, nowIso, id);
      return findById(id)!;
    },
  };
}
