import type { DatabaseSync } from "node:sqlite";
import { isSqliteUniqueError, withTransaction } from "../db/connection.js";
import { computeAuditSubjectHash, generateShareToken } from "../domain/crypto.js";
import {
  AppError,
  consentRequiredError,
  duplicatePhoneError,
  invalidCafeIdError,
  notFoundError,
  validationError,
} from "../domain/errors.js";
import { sanitizeRecipeSnapshot } from "../domain/modifiers.js";
import {
  extractSearchDigits,
  foldName,
  normalizePhone,
  tryNormalizePhone,
} from "../domain/phone.js";
import type {
  AuditLog,
  ConsentLog,
  Customer,
  CustomerSearchResult,
  CustomerWithStats,
  Recipe,
  StaffRole,
} from "../domain/types.js";
import { createCafeRepo } from "./cafeRepo.js";
import { mapRecipeRow, type RawRecipeRow } from "./recipeRepo.js";

/**
 * Customer repository handling registration with Consent Log, < 150ms search,
 * share_token rotation, and atomic hybrid PD erasure (REQ-002, REQ-003, REQ-007, REQ-008).
 */

interface RawCustomerRow {
  id: number;
  name: string;
  name_folded: string;
  phone_normalized: string;
  notes: string;
  share_token: string;
  created_at: string;
  updated_at: string;
}

interface RawSearchRow {
  id: number;
  name: string;
  phone_normalized: string;
  active_order_count: number;
  r_id: number | null;
  r_customer_id: number | null;
  r_name: string | null;
  r_base: string | null;
  r_volume: string | null;
  r_milk: string | null;
  r_shots: number | null;
  r_syrup: string | null;
  r_sugar: string | null;
  r_temperature: string | null;
  r_toppings: string | null;
  r_custom_notes: string | null;
  r_is_favorite: number | null;
  r_is_usual: number | null;
  r_created_at: string | null;
  r_updated_at: string | null;
}

function mapCustomerRow(row: RawCustomerRow): Customer {
  return {
    id: Number(row.id),
    name: String(row.name),
    name_folded: String(row.name_folded),
    phone_normalized: String(row.phone_normalized),
    notes: String(row.notes),
    share_token: String(row.share_token),
    created_at: String(row.created_at),
    updated_at: String(row.updated_at),
  };
}

function mapSearchRow(row: RawSearchRow): CustomerSearchResult {
  let usualRecipe: Recipe | null = null;
  if (row.r_id !== null) {
    usualRecipe = mapRecipeRow({
      id: row.r_id,
      customer_id: row.r_customer_id!,
      name: row.r_name!,
      base: row.r_base!,
      volume: row.r_volume!,
      milk: row.r_milk!,
      shots: row.r_shots!,
      syrup: row.r_syrup!,
      sugar: row.r_sugar!,
      temperature: row.r_temperature!,
      toppings: row.r_toppings!,
      custom_notes: row.r_custom_notes!,
      is_favorite: row.r_is_favorite!,
      is_usual: row.r_is_usual!,
      created_at: row.r_created_at!,
      updated_at: row.r_updated_at!,
    } as RawRecipeRow);
  }

  return {
    id: Number(row.id),
    name: String(row.name),
    phone_normalized: String(row.phone_normalized),
    usual_recipe: usualRecipe,
    active_order_count: Number(row.active_order_count),
  };
}

export interface CreateCustomerInput {
  name: string;
  phone: string;
  notes?: string;
  consent_accepted: boolean;
  consent_version?: string;
  cafe_id: number;
  actor_role: StaffRole;
}

export interface EraseCustomerInput {
  customerId: number;
  actorRole: StaffRole;
  cafeId?: number | null;
  auditSalt: string;
}

export interface CustomerRepo {
  createWithConsent(
    input: CreateCustomerInput,
    nowIso?: string,
  ): { customer: Customer; consentLog: ConsentLog };
  findById(id: number): Customer | null;
  findByPhone(rawOrNormalizedPhone: string): Customer | null;
  findByShareToken(shareToken: string): Customer | null;
  getByIdWithStats(id: number): CustomerWithStats | null;
  update(
    id: number,
    patch: { name?: unknown; phone?: unknown; notes?: unknown },
    nowIso?: string,
  ): Customer;
  rotateShareToken(
    id: number,
    nowIso?: string,
  ): { customer_id: number; share_token: string; updated_at: string };
  search(query: string, limit?: number): CustomerSearchResult[];
  eraseCustomerHybrid(params: EraseCustomerInput, nowIso?: string): AuditLog;
}

const SEARCH_SELECT_PREFIX = `
  SELECT
    c.id,
    c.name,
    c.phone_normalized,
    (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id AND o.status = 'active') AS active_order_count,
    r.id AS r_id,
    r.customer_id AS r_customer_id,
    r.name AS r_name,
    r.base AS r_base,
    r.volume AS r_volume,
    r.milk AS r_milk,
    r.shots AS r_shots,
    r.syrup AS r_syrup,
    r.sugar AS r_sugar,
    r.temperature AS r_temperature,
    r.toppings AS r_toppings,
    r.custom_notes AS r_custom_notes,
    r.is_favorite AS r_is_favorite,
    r.is_usual AS r_is_usual,
    r.created_at AS r_created_at,
    r.updated_at AS r_updated_at
  FROM customers c
  LEFT JOIN recipes r ON r.customer_id = c.id AND r.is_usual = 1
`;

export function createCustomerRepo(db: DatabaseSync): CustomerRepo {
  const cafeRepo = createCafeRepo(db);

  const selectByIdStmt = db.prepare("SELECT * FROM customers WHERE id = ?");
  const selectByPhoneStmt = db.prepare("SELECT * FROM customers WHERE phone_normalized = ?");
  const selectByShareTokenStmt = db.prepare("SELECT * FROM customers WHERE share_token = ?");
  const countActiveOrdersStmt = db.prepare(
    "SELECT COUNT(*) AS cnt FROM orders WHERE customer_id = ? AND status = 'active'",
  );

  const insertCustomerStmt = db.prepare(`
    INSERT INTO customers (name, name_folded, phone_normalized, notes, share_token, created_at, updated_at)
    VALUES (?, ?, ?, ?, ?, ?, ?)
  `);
  const insertConsentStmt = db.prepare(`
    INSERT INTO consent_logs (customer_id, consent_version, accepted, actor_role, cafe_id, created_at)
    VALUES (?, ?, 1, ?, ?, ?)
  `);

  const updateCustomerStmt = db.prepare(`
    UPDATE customers
    SET name = ?, name_folded = ?, phone_normalized = ?, notes = ?, updated_at = ?
    WHERE id = ?
  `);
  const updateShareTokenStmt = db.prepare(
    "UPDATE customers SET share_token = ?, updated_at = ? WHERE id = ?",
  );

  const searchExactPhoneStmt = db.prepare(
    `${SEARCH_SELECT_PREFIX} WHERE c.phone_normalized = ? ORDER BY c.id ASC LIMIT ?`,
  );
  const searchDigitsAndNameStmt = db.prepare(
    `${SEARCH_SELECT_PREFIX} WHERE instr(c.phone_normalized, ?) > 0 OR instr(c.phone_normalized, ?) > 0 OR instr(c.name_folded, ?) > 0 ORDER BY c.name_folded ASC, c.id ASC LIMIT ?`,
  );
  const searchDigitsOnlyStmt = db.prepare(
    `${SEARCH_SELECT_PREFIX} WHERE instr(c.phone_normalized, ?) > 0 OR instr(c.phone_normalized, ?) > 0 ORDER BY c.name_folded ASC, c.id ASC LIMIT ?`,
  );
  const searchNameOnlyStmt = db.prepare(
    `${SEARCH_SELECT_PREFIX} WHERE instr(c.name_folded, ?) > 0 ORDER BY c.name_folded ASC, c.id ASC LIMIT ?`,
  );

  const selectOrdersForErasureStmt = db.prepare(
    "SELECT id, recipe_snapshot_json FROM orders WHERE customer_id = ?",
  );
  const updateOrderSnapshotStmt = db.prepare(
    "UPDATE orders SET recipe_snapshot_json = ? WHERE id = ?",
  );
  const unlinkConsentStmt = db.prepare(
    "UPDATE consent_logs SET customer_id = NULL WHERE customer_id = ?",
  );
  const deleteCustomerStmt = db.prepare("DELETE FROM customers WHERE id = ?");
  const insertAuditStmt = db.prepare(`
    INSERT INTO audit_logs (event, actor_role, cafe_id, subject_hash, created_at)
    VALUES ('CLIENT_ERASURE', ?, ?, ?, ?)
  `);

  function findById(id: number): Customer | null {
    if (!Number.isInteger(id) || id < 1) {
      return null;
    }
    const row = selectByIdStmt.get(id) as RawCustomerRow | undefined;
    return row ? mapCustomerRow(row) : null;
  }

  function findByPhone(rawOrNormalizedPhone: string): Customer | null {
    const normalized = tryNormalizePhone(rawOrNormalizedPhone) ?? rawOrNormalizedPhone;
    const row = selectByPhoneStmt.get(normalized) as RawCustomerRow | undefined;
    return row ? mapCustomerRow(row) : null;
  }

  return {
    createWithConsent(
      input: CreateCustomerInput,
      nowIso: string = new Date().toISOString(),
    ): { customer: Customer; consentLog: ConsentLog } {
      const fieldErrors: Record<string, string> = {};
      let errorCode: "VALIDATION_ERROR" | "INVALID_CAFE_ID" | "INVALID_PHONE" | "CONSENT_REQUIRED" =
        "VALIDATION_ERROR";

      try {
        cafeRepo.requireExists(input.cafe_id);
      } catch (err) {
        if (err instanceof AppError) {
          fieldErrors.cafe_id = err.message;
          errorCode = "INVALID_CAFE_ID";
        } else {
          throw err;
        }
      }

      const trimmedName = typeof input.name === "string" ? input.name.trim() : "";
      if (trimmedName.length === 0 || trimmedName.length > 120) {
        fieldErrors.name = "Customer name must be 1..120 characters";
      }

      let phoneNormalized = "";
      try {
        phoneNormalized = normalizePhone(input.phone);
      } catch (err) {
        if (err instanceof AppError) {
          fieldErrors.phone = err.message;
          if (errorCode === "VALIDATION_ERROR") {
            errorCode = "INVALID_PHONE";
          }
        } else {
          throw err;
        }
      }

      const trimmedNotes =
        input.notes === undefined || input.notes === null
          ? ""
          : typeof input.notes === "string"
            ? input.notes.trim()
            : "__INVALID__";
      if (trimmedNotes === "__INVALID__" || trimmedNotes.length > 500) {
        fieldErrors.notes = "notes must be <= 500 characters";
      }

      if (input.consent_accepted !== true) {
        fieldErrors.consent_accepted = "Personal data processing consent is required";
        if (errorCode === "VALIDATION_ERROR") {
          errorCode = "CONSENT_REQUIRED";
        }
      }

      const consentVersion =
        typeof input.consent_version === "string" && input.consent_version.trim().length > 0
          ? input.consent_version.trim()
          : "v1.0-152fz";

      if (Object.keys(fieldErrors).length > 0) {
        throw new AppError(
          400,
          errorCode,
          fieldErrors[Object.keys(fieldErrors)[0]] ?? "Validation failed",
          fieldErrors,
        );
      }

      return withTransaction(db, () => {
        const existing = selectByPhoneStmt.get(phoneNormalized) as RawCustomerRow | undefined;
        if (existing) {
          throw duplicatePhoneError(Number(existing.id), String(existing.name));
        }

        const shareToken = generateShareToken();
        const nameFolded = foldName(trimmedName);

        let customerId: number;
        try {
          const res = insertCustomerStmt.run(
            trimmedName,
            nameFolded,
            phoneNormalized,
            trimmedNotes,
            shareToken,
            nowIso,
            nowIso,
          );
          customerId = Number(res.lastInsertRowid);
        } catch (err) {
          if (isSqliteUniqueError(err)) {
            const raceRow = selectByPhoneStmt.get(phoneNormalized) as RawCustomerRow | undefined;
            if (raceRow) {
              throw duplicatePhoneError(Number(raceRow.id), String(raceRow.name));
            }
          }
          throw err;
        }

        const consentRes = insertConsentStmt.run(
          customerId,
          consentVersion,
          input.actor_role,
          input.cafe_id,
          nowIso,
        );
        const consentId = Number(consentRes.lastInsertRowid);

        const customer = findById(customerId)!;
        const consentLog: ConsentLog = {
          id: consentId,
          customer_id: customerId,
          consent_version: consentVersion,
          accepted: true,
          actor_role: input.actor_role,
          cafe_id: input.cafe_id,
          created_at: nowIso,
        };

        return { customer, consentLog };
      });
    },

    findById,

    findByPhone,

    findByShareToken(shareToken: string): Customer | null {
      if (typeof shareToken !== "string" || shareToken.trim().length === 0) {
        return null;
      }
      const row = selectByShareTokenStmt.get(shareToken.trim()) as RawCustomerRow | undefined;
      return row ? mapCustomerRow(row) : null;
    },

    getByIdWithStats(id: number): CustomerWithStats | null {
      const customer = findById(id);
      if (!customer) {
        return null;
      }
      const cntRow = countActiveOrdersStmt.get(id) as { cnt: number };
      return {
        ...customer,
        order_count: Number(cntRow.cnt),
      };
    },

    update(
      id: number,
      patch: { name?: unknown; phone?: unknown; notes?: unknown },
      nowIso: string = new Date().toISOString(),
    ): Customer {
      return withTransaction(db, () => {
        const existing = findById(id);
        if (!existing) {
          throw notFoundError("Customer not found");
        }

        const fieldErrors: Record<string, string> = {};
        let nextName = existing.name;
        let nextPhone = existing.phone_normalized;
        let nextNotes = existing.notes;
        let hasChange = false;

        if (patch.name !== undefined) {
          if (typeof patch.name !== "string" || patch.name.trim().length === 0 || patch.name.trim().length > 120) {
            fieldErrors.name = "Customer name must be 1..120 characters";
          } else {
            nextName = patch.name.trim();
            hasChange = true;
          }
        }

        if (patch.phone !== undefined) {
          if (typeof patch.phone !== "string") {
            fieldErrors.phone = "Phone must be a string";
          } else {
            try {
              nextPhone = normalizePhone(patch.phone);
              hasChange = true;
            } catch (err) {
              fieldErrors.phone = err instanceof Error ? err.message : "Invalid phone";
            }
          }
        }

        if (patch.notes !== undefined) {
          if (typeof patch.notes !== "string" || patch.notes.trim().length > 500) {
            fieldErrors.notes = "notes must be <= 500 characters";
          } else {
            nextNotes = patch.notes.trim();
            hasChange = true;
          }
        }

        if (Object.keys(fieldErrors).length > 0) {
          const code = fieldErrors.phone && Object.keys(fieldErrors).length === 1
            ? "INVALID_PHONE"
            : "VALIDATION_ERROR";
          throw validationError("Customer update validation failed", fieldErrors, code);
        }

        if (!hasChange) {
          throw validationError("At least one customer field must be provided", {
            body: "No updatable fields provided",
          });
        }

        if (nextPhone !== existing.phone_normalized) {
          const conflict = selectByPhoneStmt.get(nextPhone) as RawCustomerRow | undefined;
          if (conflict && Number(conflict.id) !== id) {
            throw duplicatePhoneError(Number(conflict.id), String(conflict.name));
          }
        }

        updateCustomerStmt.run(
          nextName,
          foldName(nextName),
          nextPhone,
          nextNotes,
          nowIso,
          id,
        );

        return findById(id)!;
      });
    },

    rotateShareToken(
      id: number,
      nowIso: string = new Date().toISOString(),
    ): { customer_id: number; share_token: string; updated_at: string } {
      return withTransaction(db, () => {
        const existing = findById(id);
        if (!existing) {
          throw notFoundError("Customer not found");
        }
        const nextToken = generateShareToken();
        updateShareTokenStmt.run(nextToken, nowIso, id);
        return {
          customer_id: id,
          share_token: nextToken,
          updated_at: nowIso,
        };
      });
    },

    search(query: string, limit = 25): CustomerSearchResult[] {
      if (typeof query !== "string") {
        return [];
      }
      const trimmed = query.trim();
      if (trimmed.length < 2) {
        return [];
      }

      const safeLimit = Math.max(1, Math.min(100, Math.floor(limit)));
      const normalizedPhone = tryNormalizePhone(trimmed);
      if (normalizedPhone !== null) {
        const rows = searchExactPhoneStmt.all(normalizedPhone, safeLimit) as unknown as RawSearchRow[];
        return rows.map(mapSearchRow);
      }

      const digits = extractSearchDigits(trimmed);
      const folded = foldName(trimmed);

      if (digits.length >= 4) {
        const altDigits = digits.startsWith("8") ? `7${digits.slice(1)}` : digits;
        const rows =
          folded.length >= 2
            ? (searchDigitsAndNameStmt.all(digits, altDigits, folded, safeLimit) as unknown as RawSearchRow[])
            : (searchDigitsOnlyStmt.all(digits, altDigits, safeLimit) as unknown as RawSearchRow[]);
        return rows.map(mapSearchRow);
      }

      const rows = searchNameOnlyStmt.all(folded, safeLimit) as unknown as RawSearchRow[];
      return rows.map(mapSearchRow);
    },

    eraseCustomerHybrid(
      params: EraseCustomerInput,
      nowIso: string = new Date().toISOString(),
    ): AuditLog {
      if (params.cafeId !== undefined && params.cafeId !== null) {
        cafeRepo.requireExists(params.cafeId);
      } else if (params.cafeId === null && params.cafeId !== undefined) {
        // Explicit null allowed when no cafe context is provided.
      }

      return withTransaction(db, () => {
        const existing = selectByIdStmt.get(params.customerId) as RawCustomerRow | undefined;
        if (!existing) {
          throw notFoundError("Customer not found");
        }

        const orderRows = selectOrdersForErasureStmt.all(params.customerId) as unknown as Array<{
          id: number;
          recipe_snapshot_json: string;
        }>;
        for (const orderRow of orderRows) {
          const sanitized = sanitizeRecipeSnapshot(String(orderRow.recipe_snapshot_json));
          updateOrderSnapshotStmt.run(JSON.stringify(sanitized), Number(orderRow.id));
        }

        unlinkConsentStmt.run(params.customerId);
        deleteCustomerStmt.run(params.customerId);

        const subjectHash = computeAuditSubjectHash(params.customerId, params.auditSalt);
        const cafeIdForLog = params.cafeId ?? null;
        if (cafeIdForLog !== null && typeof cafeIdForLog !== "number") {
          throw invalidCafeIdError();
        }

        const auditRes = insertAuditStmt.run(
          params.actorRole,
          cafeIdForLog,
          subjectHash,
          nowIso,
        );

        return {
          id: Number(auditRes.lastInsertRowid),
          event: "CLIENT_ERASURE",
          actor_role: params.actorRole,
          cafe_id: cafeIdForLog,
          subject_hash: subjectHash,
          created_at: nowIso,
          erased_at_utc: nowIso,
        };
      });
    },
  };
}
