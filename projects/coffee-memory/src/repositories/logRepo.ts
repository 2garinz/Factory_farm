import type { DatabaseSync } from "node:sqlite";
import type { AuditLogWithCafe, ConsentLogWithCafe, StaffRole } from "../domain/types.js";

/**
 * Read-only query repository for Consent Logs and PD Erasure Audit Logs (REQ-003, REQ-008, REQ-009).
 */

interface RawConsentLogRow {
  id: number;
  customer_id: number | null;
  consent_version: string;
  accepted: number;
  actor_role: string;
  cafe_id: number;
  cafe_name: string;
  created_at: string;
}

interface RawAuditLogRow {
  id: number;
  event: string;
  actor_role: string;
  cafe_id: number | null;
  cafe_name: string | null;
  subject_hash: string;
  created_at: string;
}

export interface LogRepo {
  listConsentLogs(limit?: number): ConsentLogWithCafe[];
  listAuditLogs(limit?: number): AuditLogWithCafe[];
}

export function createLogRepo(db: DatabaseSync): LogRepo {
  const selectConsentStmt = db.prepare(`
    SELECT cl.id, cl.customer_id, cl.consent_version, cl.accepted, cl.actor_role, cl.cafe_id, c.name AS cafe_name, cl.created_at
    FROM consent_logs cl
    JOIN cafes c ON c.id = cl.cafe_id
    ORDER BY cl.created_at DESC, cl.id DESC
    LIMIT ?
  `);

  const selectAuditStmt = db.prepare(`
    SELECT al.id, al.event, al.actor_role, al.cafe_id, c.name AS cafe_name, al.subject_hash, al.created_at
    FROM audit_logs al
    LEFT JOIN cafes c ON c.id = al.cafe_id
    ORDER BY al.created_at DESC, al.id DESC
    LIMIT ?
  `);

  return {
    listConsentLogs(limit = 100): ConsentLogWithCafe[] {
      const safeLimit = Math.max(1, Math.min(500, Math.floor(limit)));
      const rows = selectConsentStmt.all(safeLimit) as unknown as RawConsentLogRow[];
      return rows.map((row) => ({
        id: Number(row.id),
        customer_id: row.customer_id !== null ? Number(row.customer_id) : null,
        consent_version: String(row.consent_version),
        accepted: Boolean(Number(row.accepted)),
        actor_role: row.actor_role as StaffRole,
        cafe_id: Number(row.cafe_id),
        cafe_name: String(row.cafe_name),
        created_at: String(row.created_at),
      }));
    },

    listAuditLogs(limit = 100): AuditLogWithCafe[] {
      const safeLimit = Math.max(1, Math.min(500, Math.floor(limit)));
      const rows = selectAuditStmt.all(safeLimit) as unknown as RawAuditLogRow[];
      return rows.map((row) => {
        const createdAt = String(row.created_at);
        return {
          id: Number(row.id),
          event: String(row.event),
          actor_role: row.actor_role as StaffRole,
          cafe_id: row.cafe_id !== null ? Number(row.cafe_id) : null,
          cafe_name: row.cafe_name !== null ? String(row.cafe_name) : null,
          subject_hash: String(row.subject_hash),
          created_at: createdAt,
          erased_at_utc: createdAt,
        };
      });
    },
  };
}
