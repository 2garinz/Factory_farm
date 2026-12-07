/**
 * Runtime environment configuration loader for Coffee Memory (REQ-009, NFR-003).
 */

export const DEFAULT_PORT = 3000;
export const DEFAULT_DB_PATH = "./data/coffee-memory.db";
export const DEFAULT_BARISTA_PIN = "1234";
export const DEFAULT_ADMIN_PIN = "9999";
export const DEFAULT_COOKIE_MAX_AGE_SEC = 43200;
export const MAX_COOKIE_MAX_AGE_SEC = 43200;

export interface EnvConfig {
  PORT: number;
  DB_PATH: string;
  BARISTA_PIN: string;
  ADMIN_PIN: string;
  SESSION_SECRET: string | undefined;
  AUDIT_SALT: string | undefined;
  COOKIE_MAX_AGE_SEC: number;
  COOKIE_SECURE: boolean;
}

function parseStrictInt(raw: string, fieldName: string): number {
  const trimmed = raw.trim();
  if (!/^-?\d+$/.test(trimmed)) {
    throw new Error(`${fieldName} must be an integer, got "${raw}"`);
  }
  const value = Number.parseInt(trimmed, 10);
  if (!Number.isSafeInteger(value)) {
    throw new Error(`${fieldName} is out of safe integer range`);
  }
  return value;
}

function optionalNonEmpty(raw: string | undefined): string | undefined {
  if (raw === undefined) {
    return undefined;
  }
  const trimmed = raw.trim();
  return trimmed.length > 0 ? trimmed : undefined;
}

/**
 * Load and validate runtime environment configuration.
 * Enforces COOKIE_MAX_AGE_SEC <= 43200 (12 hours) per REQ-009 / NFR-003.
 */
export function loadEnv(source: Record<string, string | undefined> = process.env): EnvConfig {
  const rawPort = optionalNonEmpty(source.PORT);
  const port = rawPort !== undefined ? parseStrictInt(rawPort, "PORT") : DEFAULT_PORT;
  if (port < 1 || port > 65535) {
    throw new Error(`PORT must be between 1 and 65535, got ${port}`);
  }

  const dbPath = optionalNonEmpty(source.DB_PATH) ?? DEFAULT_DB_PATH;
  const baristaPin = optionalNonEmpty(source.BARISTA_PIN) ?? DEFAULT_BARISTA_PIN;
  const adminPin = optionalNonEmpty(source.ADMIN_PIN) ?? DEFAULT_ADMIN_PIN;

  const rawMaxAge = optionalNonEmpty(source.COOKIE_MAX_AGE_SEC);
  const cookieMaxAgeSec =
    rawMaxAge !== undefined
      ? parseStrictInt(rawMaxAge, "COOKIE_MAX_AGE_SEC")
      : DEFAULT_COOKIE_MAX_AGE_SEC;
  if (cookieMaxAgeSec < 1 || cookieMaxAgeSec > MAX_COOKIE_MAX_AGE_SEC) {
    throw new Error(
      `COOKIE_MAX_AGE_SEC must be between 1 and ${MAX_COOKIE_MAX_AGE_SEC}, got ${cookieMaxAgeSec}`,
    );
  }

  const rawCookieSecure = optionalNonEmpty(source.COOKIE_SECURE);
  const cookieSecure = rawCookieSecure === "true" || rawCookieSecure === "1";

  return {
    PORT: port,
    DB_PATH: dbPath,
    BARISTA_PIN: baristaPin,
    ADMIN_PIN: adminPin,
    SESSION_SECRET: optionalNonEmpty(source.SESSION_SECRET),
    AUDIT_SALT: optionalNonEmpty(source.AUDIT_SALT),
    COOKIE_MAX_AGE_SEC: cookieMaxAgeSec,
    COOKIE_SECURE: cookieSecure,
  };
}
