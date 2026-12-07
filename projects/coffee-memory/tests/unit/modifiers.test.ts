import { describe, expect, it } from "vitest";
import { AppError } from "../../src/domain/errors.js";
import {
  buildRecipeSnapshot,
  MODIFIER_DICTIONARY,
  sanitizeRecipeSnapshot,
  validateRecipeCreateInput,
  validateRecipeUpdateInput,
} from "../../src/domain/modifiers.js";

describe("REQ-004 / REQ-008 Curated Modifier Dictionary & Snapshot Sanitization", () => {
  it("REQ-004 AC-004.1 exposes fixed curated modifier dictionary matching spec v2.0", () => {
    expect(MODIFIER_DICTIONARY.base).toEqual([
      "espresso",
      "americano",
      "cappuccino",
      "latte",
      "flat_white",
      "raf",
      "filter",
    ]);
    expect(MODIFIER_DICTIONARY.volume).toEqual(["200 ml", "300 ml", "400 ml"]);
    expect(MODIFIER_DICTIONARY.milk).toEqual([
      "regular",
      "oat",
      "almond",
      "coconut",
      "soy",
      "lactose_free",
      "none",
    ]);
    expect(MODIFIER_DICTIONARY.shots).toEqual({ min: 1, max: 6 });
    expect(MODIFIER_DICTIONARY.syrup).toEqual([
      "none",
      "vanilla",
      "caramel",
      "hazelnut",
      "salted_caramel",
      "lavender",
    ]);
    expect(MODIFIER_DICTIONARY.sugar).toEqual([
      "none",
      "1_spoon",
      "2_spoons",
      "3_spoons",
      "sweetener",
    ]);
    expect(MODIFIER_DICTIONARY.temperature).toEqual(["standard", "extra_hot", "warm", "iced"]);
    expect(MODIFIER_DICTIONARY.toppings).toEqual([
      "none",
      "cinnamon",
      "cocoa",
      "chocolate",
      "nutmeg",
    ]);
    expect(MODIFIER_DICTIONARY.custom_notes_max_length).toBe(500);
  });

  it("REQ-004 AC-004.1 validates valid recipe payload and applies defaults for optional fields", () => {
    const validated = validateRecipeCreateInput({
      name: "  Капучино на овсяном ",
      base: "cappuccino",
      volume: "300 ml",
      milk: "oat",
      shots: 2,
      sugar: "none",
      temperature: "standard",
    });

    expect(validated).toEqual({
      name: "Капучино на овсяном",
      base: "cappuccino",
      volume: "300 ml",
      milk: "oat",
      shots: 2,
      syrup: "none",
      sugar: "none",
      temperature: "standard",
      toppings: "none",
      custom_notes: "",
      is_favorite: false,
      is_usual: false,
    });
  });

  it("REQ-004 AC-004.1 accepts shots boundaries (1 and 6) and custom_notes length 500", () => {
    const notes500 = "а".repeat(500);
    const minShots = validateRecipeCreateInput({
      name: "Эспрессо",
      base: "espresso",
      volume: "200 ml",
      milk: "none",
      shots: 1,
      sugar: "none",
      temperature: "standard",
      syrup: "vanilla",
      toppings: "cinnamon",
      custom_notes: notes500,
      is_favorite: true,
      is_usual: true,
    });
    expect(minShots.shots).toBe(1);
    expect(minShots.custom_notes.length).toBe(500);

    const maxShots = validateRecipeCreateInput({
      name: "Латте x6",
      base: "latte",
      volume: "400 ml",
      milk: "regular",
      shots: 6,
      sugar: "sweetener",
      temperature: "iced",
    });
    expect(maxShots.shots).toBe(6);
  });

  it("REQ-004 AC-004.3 rejects missing required fields, non-curated modifiers, out-of-range shots, and custom_notes > 500 with 400", () => {
    let caughtMissing: unknown;
    try {
      validateRecipeCreateInput({});
    } catch (err) {
      caughtMissing = err;
    }
    expect(caughtMissing).toBeInstanceOf(AppError);
    const missingErr = caughtMissing as AppError;
    expect(missingErr.status).toBe(400);
    expect(missingErr.code).toBe("VALIDATION_ERROR");
    expect(missingErr.fieldErrors).toBeDefined();
    expect(Object.keys(missingErr.fieldErrors ?? {})).toEqual(
      expect.arrayContaining(["name", "base", "volume", "milk", "shots", "sugar", "temperature"]),
    );

    let caughtBadValues: unknown;
    try {
      validateRecipeCreateInput({
        name: "Bad Coffee",
        base: "matcha",
        volume: "500 ml",
        milk: "goat",
        shots: 7,
        syrup: "mint",
        sugar: "honey",
        temperature: "boiling",
        toppings: "oreo",
        custom_notes: "x".repeat(501),
      });
    } catch (err) {
      caughtBadValues = err;
    }
    expect(caughtBadValues).toBeInstanceOf(AppError);
    const badErr = caughtBadValues as AppError;
    expect(badErr.status).toBe(400);
    expect(Object.keys(badErr.fieldErrors ?? {})).toEqual(
      expect.arrayContaining([
        "base",
        "volume",
        "milk",
        "shots",
        "syrup",
        "sugar",
        "temperature",
        "toppings",
        "custom_notes",
      ]),
    );

    expect(() =>
      validateRecipeCreateInput({
        name: "Zero shots",
        base: "espresso",
        volume: "200 ml",
        milk: "none",
        shots: 0,
        sugar: "none",
        temperature: "standard",
      }),
    ).toThrow(AppError);
    expect(() =>
      validateRecipeCreateInput({
        name: "Float shots",
        base: "espresso",
        volume: "200 ml",
        milk: "none",
        shots: 2.5,
        sugar: "none",
        temperature: "standard",
      }),
    ).toThrow(AppError);
  });

  it("REQ-004 AC-004.2 AC-004.3 validates partial recipe updates and rejects invalid values", () => {
    const patch = validateRecipeUpdateInput({
      name: "  Обновлённый латте  ",
      base: "latte",
      volume: "400 ml",
      milk: "almond",
      shots: 3,
      syrup: "caramel",
      sugar: "2_spoons",
      temperature: "iced",
      toppings: "chocolate",
      custom_notes: "поменьше пены",
      is_favorite: true,
      is_usual: false,
    });
    expect(patch).toEqual({
      name: "Обновлённый латте",
      base: "latte",
      volume: "400 ml",
      milk: "almond",
      shots: 3,
      syrup: "caramel",
      sugar: "2_spoons",
      temperature: "iced",
      toppings: "chocolate",
      custom_notes: "поменьше пены",
      is_favorite: true,
      is_usual: false,
    });

    expect(() => validateRecipeCreateInput(null)).toThrow(AppError);
    expect(() => validateRecipeUpdateInput("not-an-object")).toThrow(AppError);
    expect(() => validateRecipeUpdateInput({})).toThrow(AppError);
    expect(() => validateRecipeUpdateInput({ milk: "invalid_milk" })).toThrow(AppError);
    expect(() => validateRecipeUpdateInput({ custom_notes: "x".repeat(501) })).toThrow(AppError);
    expect(() => validateRecipeUpdateInput({ custom_notes: 123 })).toThrow(AppError);
    expect(() => validateRecipeUpdateInput({ is_favorite: "yes" })).toThrow(AppError);
  });

  it("REQ-008 AC-008.1 sanitizeRecipeSnapshot strips name, custom_notes, and notes leaving only anonymized drink attributes", () => {
    const full = buildRecipeSnapshot({
      name: "Особый латте для Анны",
      base: "latte",
      volume: "300 ml",
      milk: "oat",
      shots: 2,
      syrup: "vanilla",
      sugar: "1_spoon",
      temperature: "warm",
      toppings: "cinnamon",
      custom_notes: "аллергия на фундук, ул. Покровка",
    });

    expect(full.name).toBe("Особый латте для Анны");
    expect(full.custom_notes).toBe("аллергия на фундук, ул. Покровка");

    const sanitized = sanitizeRecipeSnapshot({
      ...full,
      notes: "extra pii",
    } as unknown as typeof full);

    expect(sanitized).toEqual({
      base: "latte",
      volume: "300 ml",
      milk: "oat",
      shots: 2,
      syrup: "vanilla",
      sugar: "1_spoon",
      temperature: "warm",
      toppings: "cinnamon",
    });
    expect("name" in sanitized).toBe(false);
    expect("custom_notes" in sanitized).toBe(false);
    expect("notes" in sanitized).toBe(false);
  });
});
