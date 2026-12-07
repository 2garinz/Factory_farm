import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";

/**
 * Node 24 built-in node:sqlite connection and BEGIN IMMEDIATE transaction helpers (ADR-001).
 */

export interface DatabasePragmas {
  journalMode: string;
  foreignKeys: number;
  busyTimeout: number;
}

let savepointCounter = 0;

/**
 * Open a SQLite DatabaseSync connection configured with WAL, foreign_keys=ON, and busy_timeout=5000.
 */
export function openDatabase(dbPath: string): DatabaseSync {
  if (dbPath !== ":memory:" && !dbPath.startsWith("file:")) {
    const dir = path.dirname(path.resolve(dbPath));
    fs.mkdirSync(dir, { recursive: true });
  }

  const db = new DatabaseSync(dbPath, {
    enableForeignKeyConstraints: true,
    timeout: 5000,
  });

  db.exec("PRAGMA journal_mode = WAL;");
  db.exec("PRAGMA foreign_keys = ON;");
  db.exec("PRAGMA busy_timeout = 5000;");
  db.exec("PRAGMA synchronous = NORMAL;");

  return db;
}

/**
 * Inspect active SQLite PRAGMA settings for diagnostics and verification.
 */
export function getDatabasePragmas(db: DatabaseSync): DatabasePragmas {
  const jm = db.prepare("PRAGMA journal_mode;").get() as { journal_mode: string };
  const fk = db.prepare("PRAGMA foreign_keys;").get() as { foreign_keys: number };
  const bt = db.prepare("PRAGMA busy_timeout;").get() as { timeout: number };

  return {
    journalMode: String(jm.journal_mode),
    foreignKeys: Number(fk.foreign_keys),
    busyTimeout: Number(bt.timeout),
  };
}

/**
 * Execute work inside an atomic SQLite BEGIN IMMEDIATE transaction (or SAVEPOINT if nested).
 */
export function withTransaction<T>(db: DatabaseSync, fn: () => T): T {
  if (db.isTransaction) {
    savepointCounter += 1;
    const sp = `sp_${savepointCounter}`;
    db.exec(`SAVEPOINT ${sp};`);
    try {
      const result = fn();
      db.exec(`RELEASE SAVEPOINT ${sp};`);
      return result;
    } catch (err) {
      try {
        db.exec(`ROLLBACK TO SAVEPOINT ${sp};`);
        db.exec(`RELEASE SAVEPOINT ${sp};`);
      } catch {
        // Ignore rollback errors if outer transaction was already aborted.
      }
      throw err;
    }
  }

  db.exec("BEGIN IMMEDIATE;");
  try {
    const result = fn();
    db.exec("COMMIT;");
    return result;
  } catch (err) {
    try {
      db.exec("ROLLBACK;");
    } catch {
      // Ignore rollback errors if SQLite already auto-rolled back.
    }
    throw err;
  }
}

/**
 * Detect SQLite UNIQUE constraint violations in node:sqlite.
 */
export function isSqliteUniqueError(err: unknown): boolean {
  if (typeof err !== "object" || err === null) {
    return false;
  }
  const record = err as { code?: unknown; errcode?: unknown; message?: unknown };
  if (record.errcode === 2067) {
    return true;
  }
  return (
    record.code === "ERR_SQLITE_ERROR" &&
    typeof record.message === "string" &&
    record.message.includes("UNIQUE constraint failed")
  );
}
