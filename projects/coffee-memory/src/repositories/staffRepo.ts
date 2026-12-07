import type { DatabaseSync } from "node:sqlite";
import type { StaffConfigRow, StaffRole, SystemConfigKey } from "../domain/types.js";

/**
 * Repository for role-based scrypt PIN hashes and persisted CSPRNG system secrets (REQ-009, NFR-003).
 */

interface RawStaffRow {
  role: string;
  pin_hash: string;
  updated_at: string;
}

export interface StaffRepo {
  getPinHash(role: StaffRole): string | null;
  setPinHash(role: StaffRole, pinHash: string, nowIso?: string): StaffConfigRow;
  getSystemConfig(key: SystemConfigKey): string | null;
  setSystemConfig(key: SystemConfigKey, value: string, nowIso?: string): void;
  getResolvedSecrets(env?: {
    SESSION_SECRET?: string;
    AUDIT_SALT?: string;
  }): { sessionSecret: string; auditSalt: string };
}

export function createStaffRepo(db: DatabaseSync): StaffRepo {
  const selectPinStmt = db.prepare("SELECT role, pin_hash, updated_at FROM staff_config WHERE role = ?");
  const upsertPinStmt = db.prepare(
    "INSERT INTO staff_config (role, pin_hash, updated_at) VALUES (?, ?, ?) ON CONFLICT(role) DO UPDATE SET pin_hash = excluded.pin_hash, updated_at = excluded.updated_at",
  );
  const selectSysStmt = db.prepare("SELECT value FROM system_config WHERE key = ?");
  const upsertSysStmt = db.prepare(
    "INSERT INTO system_config (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
  );

  function getSystemConfig(key: SystemConfigKey): string | null {
    const row = selectSysStmt.get(key) as { value: string } | undefined;
    return row ? String(row.value) : null;
  }

  return {
    getPinHash(role: StaffRole): string | null {
      const row = selectPinStmt.get(role) as RawStaffRow | undefined;
      return row ? String(row.pin_hash) : null;
    },

    setPinHash(
      role: StaffRole,
      pinHash: string,
      nowIso: string = new Date().toISOString(),
    ): StaffConfigRow {
      upsertPinStmt.run(role, pinHash, nowIso);
      const row = selectPinStmt.get(role) as unknown as RawStaffRow;
      return {
        role: row.role as StaffRole,
        pin_hash: String(row.pin_hash),
        updated_at: String(row.updated_at),
      };
    },

    getSystemConfig,

    setSystemConfig(
      key: SystemConfigKey,
      value: string,
      nowIso: string = new Date().toISOString(),
    ): void {
      upsertSysStmt.run(key, value, nowIso);
    },

    getResolvedSecrets(env?: { SESSION_SECRET?: string; AUDIT_SALT?: string }) {
      const sessionSecret = env?.SESSION_SECRET || getSystemConfig("session_secret");
      const auditSalt = env?.AUDIT_SALT || getSystemConfig("audit_salt");
      if (!sessionSecret || !auditSalt) {
        throw new Error("System secrets are not initialized; run seedDatabase() first");
      }
      return { sessionSecret, auditSalt };
    },
  };
}
