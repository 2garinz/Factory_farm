import { createHmac, randomBytes, scryptSync, timingSafeEqual } from "node:crypto";
import { MAX_COOKIE_MAX_AGE_SEC } from "../config/env.js";
import type { StaffRole } from "./types.js";

/**
 * Cryptographic utilities using Node.js built-in node:crypto (REQ-003, REQ-007, REQ-008, REQ-009, NFR-003).
 */

export const SESSION_COOKIE_NAME = "cm_session";
const SCRYPT_PREFIX = "scrypt";
const SALT_BYTES = 16;
const KEY_LEN = 64;
const DEFAULT_SHARE_TOKEN_BYTES = 24;
const MIN_SHARE_TOKEN_BYTES = 16;

export interface SessionTokenPayload {
  role: StaffRole;
  iat: number;
  exp: number;
}

export function isValidPinFormat(pin: unknown): pin is string {
  return typeof pin === "string" && /^\d{4,16}$/.test(pin);
}

/**
 * Hash a PIN using scryptSync with a random 16-byte salt.
 */
export function hashPin(pin: string): string {
  if (typeof pin !== "string" || pin.length === 0) {
    throw new Error("PIN must be a non-empty string");
  }
  const saltHex = randomBytes(SALT_BYTES).toString("hex");
  const derivedHex = scryptSync(pin, saltHex, KEY_LEN).toString("hex");
  return `${SCRYPT_PREFIX}$${saltHex}$${derivedHex}`;
}

/**
 * Verify a PIN against a stored scrypt$<salt_hex>$<hash_hex> digest using timingSafeEqual.
 */
export function verifyPin(pin: string, storedHash: string): boolean {
  if (typeof pin !== "string" || typeof storedHash !== "string") {
    return false;
  }
  const parts = storedHash.split("$");
  if (parts.length !== 3 || parts[0] !== SCRYPT_PREFIX) {
    return false;
  }
  const [, saltHex, hashHex] = parts;
  if (!/^[0-9a-f]+$/i.test(saltHex) || !/^[0-9a-f]+$/i.test(hashHex) || hashHex.length % 2 !== 0) {
    return false;
  }

  const expectedBuf = Buffer.from(hashHex, "hex");
  const actualBuf = scryptSync(pin, saltHex, expectedBuf.length);
  if (actualBuf.length !== expectedBuf.length) {
    return false;
  }
  return timingSafeEqual(actualBuf, expectedBuf);
}

/**
 * Sign an HMAC-SHA256 session cookie token with TTL strictly bounded to <= 43200 seconds (12 hours).
 */
export function signSessionToken(
  role: StaffRole,
  secret: string,
  ttlSeconds: number,
  nowMs: number = Date.now(),
): { token: string; expiresAt: string; expiresAtMs: number } {
  if (!secret || secret.length === 0) {
    throw new Error("Session secret must be non-empty");
  }
  if (!Number.isInteger(ttlSeconds) || ttlSeconds < 1 || ttlSeconds > MAX_COOKIE_MAX_AGE_SEC) {
    throw new Error(`ttlSeconds must be an integer between 1 and ${MAX_COOKIE_MAX_AGE_SEC}`);
  }

  const exp = nowMs + ttlSeconds * 1000;
  const payload: SessionTokenPayload = { role, iat: nowMs, exp };
  const payloadB64 = Buffer.from(JSON.stringify(payload), "utf8").toString("base64url");
  const signature = createHmac("sha256", secret).update(payloadB64, "utf8").digest("base64url");

  return {
    token: `${payloadB64}.${signature}`,
    expiresAt: new Date(exp).toISOString(),
    expiresAtMs: exp,
  };
}

/**
 * Verify an HMAC-SHA256 session cookie token and check expiration.
 */
export function verifySessionToken(
  token: string | undefined | null,
  secret: string,
  nowMs: number = Date.now(),
): SessionTokenPayload | null {
  if (!token || typeof token !== "string" || !secret) {
    return null;
  }
  const dotIdx = token.indexOf(".");
  if (dotIdx <= 0 || dotIdx === token.length - 1 || token.indexOf(".", dotIdx + 1) !== -1) {
    return null;
  }

  const payloadB64 = token.slice(0, dotIdx);
  const sigB64 = token.slice(dotIdx + 1);
  const expectedSig = createHmac("sha256", secret).update(payloadB64, "utf8").digest("base64url");

  const actualBuf = Buffer.from(sigB64, "utf8");
  const expectedBuf = Buffer.from(expectedSig, "utf8");
  if (actualBuf.length !== expectedBuf.length || !timingSafeEqual(actualBuf, expectedBuf)) {
    return null;
  }

  try {
    const parsed = JSON.parse(Buffer.from(payloadB64, "base64url").toString("utf8")) as Partial<SessionTokenPayload>;
    if (
      (parsed.role !== "barista" && parsed.role !== "admin") ||
      typeof parsed.iat !== "number" ||
      typeof parsed.exp !== "number" ||
      !Number.isFinite(parsed.iat) ||
      !Number.isFinite(parsed.exp)
    ) {
      return null;
    }

    const ttlMs = parsed.exp - parsed.iat;
    if (ttlMs <= 0 || ttlMs > MAX_COOKIE_MAX_AGE_SEC * 1000) {
      return null;
    }

    if (nowMs >= parsed.exp) {
      return null;
    }

    return { role: parsed.role, iat: parsed.iat, exp: parsed.exp };
  } catch {
    return null;
  }
}

/**
 * Generate a CSPRNG URL-safe share token (>= 128 bits, default 192 bits = 32 chars).
 */
export function generateShareToken(byteLength: number = DEFAULT_SHARE_TOKEN_BYTES): string {
  if (!Number.isInteger(byteLength) || byteLength < MIN_SHARE_TOKEN_BYTES) {
    throw new Error(`share_token entropy must be at least ${MIN_SHARE_TOKEN_BYTES} bytes (128 bits)`);
  }
  return randomBytes(byteLength).toString("base64url");
}

/**
 * Compute one-way salted HMAC-SHA256 hash of a customer ID for PD erasure audit logging (REQ-008, NFR-003).
 */
export function computeAuditSubjectHash(customerId: number | string, auditSalt: string): string {
  if (!auditSalt || auditSalt.length === 0) {
    throw new Error("auditSalt must be non-empty");
  }
  return createHmac("sha256", auditSalt).update(String(customerId), "utf8").digest("hex");
}
