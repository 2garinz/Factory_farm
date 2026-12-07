import { invalidPhoneError } from "./errors.js";

/**
 * E.164 phone normalization and Cyrillic-safe name folding (REQ-002, REQ-003).
 */

/**
 * Normalize raw phone input to canonical E.164:
 * - Strips spaces, parentheses, and hyphens.
 * - 11 digits starting with 8 or 7 -> +7XXXXXXXXXX
 * - 10 digits starting with 9 -> +79XXXXXXXXX
 * - Other international numbers -> strict +<10..15 digits> (first digit 1..9)
 * Throws 400 INVALID_PHONE otherwise.
 */
export function normalizePhone(raw: string): string {
  if (typeof raw !== "string") {
    throw invalidPhoneError("Phone number is required");
  }

  const cleaned = raw.replace(/[\s()-]/g, "").trim();
  if (cleaned.length === 0) {
    throw invalidPhoneError("Phone number is required");
  }

  if (cleaned.startsWith("+")) {
    if (!/^\+[1-9]\d{9,14}$/.test(cleaned)) {
      throw invalidPhoneError();
    }
    return cleaned;
  }

  if (!/^\d+$/.test(cleaned)) {
    throw invalidPhoneError();
  }

  if (cleaned.length === 11 && (cleaned.startsWith("8") || cleaned.startsWith("7"))) {
    return `+7${cleaned.slice(1)}`;
  }

  if (cleaned.length === 10 && cleaned.startsWith("9")) {
    return `+7${cleaned}`;
  }

  throw invalidPhoneError();
}

/**
 * Attempt E.164 normalization without throwing; returns null if input is not a full valid phone.
 */
export function tryNormalizePhone(raw: string): string | null {
  try {
    return normalizePhone(raw);
  } catch {
    return null;
  }
}

/**
 * Extract raw digits from a phone search fragment (e.g. last 4 digits or formatted partial input).
 */
export function extractSearchDigits(raw: string): string {
  if (typeof raw !== "string") {
    return "";
  }
  return raw.replace(/\D/g, "");
}

/**
 * Fold Cyrillic and Latin names for deterministic case-insensitive substring search (REQ-002, NFR-001).
 * Maps Cyrillic ё/Ё -> е, lowercases, and trims whitespace.
 */
export function foldName(name: string): string {
  if (typeof name !== "string") {
    return "";
  }
  return name.trim().toLowerCase().replace(/ё/g, "е");
}
