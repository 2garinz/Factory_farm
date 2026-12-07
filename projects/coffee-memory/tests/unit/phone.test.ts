import { describe, expect, it } from "vitest";
import { AppError } from "../../src/domain/errors.js";
import {
  extractSearchDigits,
  foldName,
  normalizePhone,
  tryNormalizePhone,
} from "../../src/domain/phone.js";

describe("REQ-002 / REQ-003 Phone Normalization & Cyrillic Name Folding", () => {
  it("REQ-002 REQ-003 AC-002.2 AC-003.1 normalizes 11-digit phones starting with 8 or 7 to +7XXXXXXXXXX", () => {
    expect(normalizePhone("8 (999) 123-45-67")).toBe("+79991234567");
    expect(normalizePhone("89991234567")).toBe("+79991234567");
    expect(normalizePhone("7 999 123 45 67")).toBe("+79991234567");
    expect(normalizePhone("79991234567")).toBe("+79991234567");
  });

  it("REQ-002 REQ-003 AC-002.2 AC-003.1 normalizes 10-digit phones starting with 9 to +79XXXXXXXXX", () => {
    expect(normalizePhone("9991234567")).toBe("+79991234567");
    expect(normalizePhone("(999) 123-45-67")).toBe("+79991234567");
  });

  it("REQ-002 REQ-003 AC-002.2 AC-003.1 accepts strict E.164 international numbers (+10..15 digits)", () => {
    expect(normalizePhone("+7 (999) 123-45-67")).toBe("+79991234567");
    expect(normalizePhone("+447911123456")).toBe("+447911123456");
    expect(normalizePhone("+44 7911 123456")).toBe("+447911123456");
    expect(normalizePhone("+1234567890")).toBe("+1234567890");
    expect(normalizePhone("+123456789012345")).toBe("+123456789012345");
  });

  it("REQ-003 AC-003.2 rejects empty, non-E.164, malformed, or out-of-range phone numbers with 400 INVALID_PHONE", () => {
    const invalidInputs = [
      "",
      "   ",
      "4567",
      "8999123456",
      "1234567890",
      "447911123456",
      "+799912345",
      "+1234567890123456",
      "+0123456789",
      "+7 (999) 123-45-6a",
      "abc",
    ];

    for (const raw of invalidInputs) {
      let caught: unknown;
      try {
        normalizePhone(raw);
      } catch (err) {
        caught = err;
      }
      expect(caught).toBeInstanceOf(AppError);
      const appErr = caught as AppError;
      expect(appErr.status).toBe(400);
      expect(appErr.code).toBe("INVALID_PHONE");
    }
  });

  it("REQ-002 AC-002.2 tryNormalizePhone returns canonical E.164 or null without throwing", () => {
    expect(tryNormalizePhone("8 (999) 123-45-67")).toBe("+79991234567");
    expect(tryNormalizePhone("4567")).toBeNull();
    expect(tryNormalizePhone("Анна")).toBeNull();
  });

  it("REQ-002 extractSearchDigits strips non-digits for partial phone matching", () => {
    expect(extractSearchDigits("4567")).toBe("4567");
    expect(extractSearchDigits(" (999) 123-45 ")).toBe("99912345");
    expect(extractSearchDigits("Анна")).toBe("");
  });

  it("REQ-002 foldName trims, lowercases Cyrillic/Latin, and maps ё/Ё to е", () => {
    expect(foldName("  Алёна Ёжикова  ")).toBe("алена ежикова");
    expect(foldName("АННА СМИРНОВА")).toBe("анна смирнова");
    expect(foldName("  John Doe ")).toBe("john doe");
  });
});
