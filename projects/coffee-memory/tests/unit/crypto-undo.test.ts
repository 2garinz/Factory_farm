import { describe, expect, it } from "vitest";
import {
  computeAuditSubjectHash,
  generateShareToken,
  hashPin,
  isValidPinFormat,
  SESSION_COOKIE_NAME,
  signSessionToken,
  verifyPin,
  verifySessionToken,
  AppError,
  duplicatePhoneError,
  forbiddenError,
  methodNotAllowedError,
  notFoundError,
  orderAlreadyCancelledError,
  unauthorizedError,
  undoWindowExpiredError,
  usualRecipeNotSetError,
  assertWithinUndoWindow,
  getUndoRemainingMs,
  isWithinUndoWindow,
  UNDO_WINDOW_MS,
} from "../../src/domain/index.js";

describe("REQ-003 / REQ-006 / REQ-007 / REQ-008 / REQ-009 / NFR-003 Crypto, Errors & 10s Undo", () => {
  it("REQ-009 AC-009.4 NFR-003 hashes PINs with scrypt + 16-byte salt and verifies safely", () => {
    const hash1 = hashPin("1234");
    const hash2 = hashPin("1234");

    expect(hash1).toMatch(/^scrypt\$[0-9a-f]{32}\$[0-9a-f]{128}$/);
    expect(hash1).not.toBe(hash2);
    expect(verifyPin("1234", hash1)).toBe(true);
    expect(verifyPin("1234", hash2)).toBe(true);
    expect(verifyPin("9999", hash1)).toBe(false);
    expect(verifyPin("1234", "invalid-format")).toBe(false);
    expect(verifyPin("1234", "scrypt$zz$aa")).toBe(false);
    expect(isValidPinFormat("1234")).toBe(true);
    expect(isValidPinFormat("123")).toBe(false);
    expect(isValidPinFormat("abcd")).toBe(false);
  });

  it("REQ-009 AC-009.1 NFR-003 signs and verifies HMAC-SHA256 session cookie tokens with <= 12h expiry", () => {
    expect(SESSION_COOKIE_NAME).toBe("cm_session");
    const secret = "test-session-secret-256-bits";
    const startMs = Date.UTC(2026, 11, 7, 10, 0, 0, 0);

    const signed = signSessionToken("barista", secret, 43200, startMs);
    expect(signed.token.split(".").length).toBe(2);

    const verifiedStart = verifySessionToken(signed.token, secret, startMs);
    expect(verifiedStart).not.toBeNull();
    expect(verifiedStart?.role).toBe("barista");

    const verifiedJustBeforeExpiry = verifySessionToken(
      signed.token,
      secret,
      startMs + 43200 * 1000 - 1,
    );
    expect(verifiedJustBeforeExpiry?.role).toBe("barista");

    expect(verifySessionToken(signed.token, secret, startMs + 43200 * 1000)).toBeNull();
    expect(verifySessionToken(signed.token, "wrong-secret", startMs)).toBeNull();
    expect(verifySessionToken(`${signed.token}tamper`, secret, startMs)).toBeNull();
    expect(verifySessionToken(undefined, secret, startMs)).toBeNull();
    expect(verifySessionToken("badtoken", secret, startMs)).toBeNull();

    expect(() => signSessionToken("admin", secret, 43201, startMs)).toThrow();
    expect(() => signSessionToken("admin", secret, 0, startMs)).toThrow();
  });

  it("REQ-003 REQ-007 AC-003.1 AC-007.4 NFR-003 generates >= 128-bit URL-safe CSPRNG share_token", () => {
    const t1 = generateShareToken();
    const t2 = generateShareToken();
    expect(t1.length).toBeGreaterThanOrEqual(22);
    expect(t1).toMatch(/^[A-Za-z0-9_-]+$/);
    expect(t1).not.toBe(t2);
    expect(() => generateShareToken(8)).toThrow();
  });

  it("REQ-008 AC-008.1 NFR-003 computes one-way salted HMAC-SHA256 subject_hash without plaintext ID", () => {
    const h1 = computeAuditSubjectHash("customer-42", "salt-one");
    const h2 = computeAuditSubjectHash("customer-42", "salt-one");
    const h3 = computeAuditSubjectHash("customer-42", "salt-two");
    const h4 = computeAuditSubjectHash("customer-43", "salt-one");

    expect(h1).toMatch(/^[0-9a-f]{64}$/);
    expect(h1).toBe(h2);
    expect(h1).not.toBe(h3);
    expect(h1).not.toBe(h4);
    expect(h1).not.toContain("customer-42");
  });

  it("REQ-006 AC-006.3 AC-006.4 enforces 10-second undo boundary (10,000 ms allowed vs 10,001 ms expired)", () => {
    expect(UNDO_WINDOW_MS).toBe(10_000);
    const createdAtMs = Date.UTC(2026, 11, 7, 12, 0, 0, 0);
    const createdAtIso = new Date(createdAtMs).toISOString();

    expect(isWithinUndoWindow(createdAtIso, createdAtMs)).toBe(true);
    expect(isWithinUndoWindow(createdAtIso, createdAtMs + 10_000)).toBe(true);
    expect(getUndoRemainingMs(createdAtIso, createdAtMs + 4_000)).toBe(6_000);
    expect(() => assertWithinUndoWindow(createdAtIso, createdAtMs + 10_000)).not.toThrow();

    expect(isWithinUndoWindow(createdAtIso, createdAtMs + 10_001)).toBe(false);
    expect(getUndoRemainingMs(createdAtIso, createdAtMs + 10_001)).toBe(0);

    let caught: unknown;
    try {
      assertWithinUndoWindow(createdAtIso, createdAtMs + 10_001);
    } catch (err) {
      caught = err;
    }
    expect(caught).toBeInstanceOf(AppError);
    const appErr = caught as AppError;
    expect(appErr.status).toBe(409);
    expect(appErr.code).toBe("UNDO_WINDOW_EXPIRED");
  });

  it("REQ-003 REQ-006 REQ-009 exposes typed AppError factories with expected HTTP statuses and codes", () => {
    expect(unauthorizedError().status).toBe(401);
    expect(forbiddenError().status).toBe(403);
    expect(notFoundError().status).toBe(404);
    expect(methodNotAllowedError().status).toBe(405);
    expect(orderAlreadyCancelledError().status).toBe(409);
    expect(usualRecipeNotSetError().status).toBe(409);
    expect(usualRecipeNotSetError().code).toBe("USUAL_RECIPE_NOT_SET");
    expect(undoWindowExpiredError().status).toBe(409);
    expect(undoWindowExpiredError().code).toBe("UNDO_WINDOW_EXPIRED");
    expect(forbiddenError().toJSON()).toEqual({
      error: "Insufficient permissions",
      code: "FORBIDDEN",
    });

    const dup = duplicatePhoneError(12, "Анна");
    expect(dup.status).toBe(409);
    expect(dup.code).toBe("DUPLICATE_PHONE");
    expect(dup.toJSON()).toEqual({
      error: "Customer with this phone already exists",
      code: "DUPLICATE_PHONE",
      existing_customer_id: 12,
      existing_customer_name: "Анна",
    });
  });
});
