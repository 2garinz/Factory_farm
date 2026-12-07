import { validationError } from "./errors.js";
import type {
  CoffeeBase,
  CoffeeMilk,
  CoffeeSugar,
  CoffeeSyrup,
  CoffeeTemperature,
  CoffeeTopping,
  CoffeeVolume,
  RecipeSnapshot,
  SanitizedRecipeSnapshot,
  ValidatedRecipeInput,
} from "./types.js";

/**
 * Fixed curated coffee modifier dictionary and validation rules (REQ-004, REQ-008).
 */
export const MODIFIER_DICTIONARY = {
  base: ["espresso", "americano", "cappuccino", "latte", "flat_white", "raf", "filter"] as const,
  volume: ["200 ml", "300 ml", "400 ml"] as const,
  milk: ["regular", "oat", "almond", "coconut", "soy", "lactose_free", "none"] as const,
  shots: { min: 1, max: 6 } as const,
  syrup: ["none", "vanilla", "caramel", "hazelnut", "salted_caramel", "lavender"] as const,
  sugar: ["none", "1_spoon", "2_spoons", "3_spoons", "sweetener"] as const,
  temperature: ["standard", "extra_hot", "warm", "iced"] as const,
  toppings: ["none", "cinnamon", "cocoa", "chocolate", "nutmeg"] as const,
  custom_notes_max_length: 500,
  name_max_length: 120,
} as const;

const BASE_SET = new Set<string>(MODIFIER_DICTIONARY.base);
const VOLUME_SET = new Set<string>(MODIFIER_DICTIONARY.volume);
const MILK_SET = new Set<string>(MODIFIER_DICTIONARY.milk);
const SYRUP_SET = new Set<string>(MODIFIER_DICTIONARY.syrup);
const SUGAR_SET = new Set<string>(MODIFIER_DICTIONARY.sugar);
const TEMPERATURE_SET = new Set<string>(MODIFIER_DICTIONARY.temperature);
const TOPPINGS_SET = new Set<string>(MODIFIER_DICTIONARY.toppings);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function validateEnum<T extends string>(
  value: unknown,
  allowed: Set<string>,
  fieldName: string,
  fieldErrors: Record<string, string>,
): T | undefined {
  if (typeof value !== "string" || !allowed.has(value)) {
    fieldErrors[fieldName] = `Invalid ${fieldName}; allowed values: ${Array.from(allowed).join(", ")}`;
    return undefined;
  }
  return value as T;
}

function validateShots(value: unknown, fieldErrors: Record<string, string>): number | undefined {
  if (
    typeof value !== "number" ||
    !Number.isInteger(value) ||
    value < MODIFIER_DICTIONARY.shots.min ||
    value > MODIFIER_DICTIONARY.shots.max
  ) {
    fieldErrors.shots = `shots must be an integer between ${MODIFIER_DICTIONARY.shots.min} and ${MODIFIER_DICTIONARY.shots.max}`;
    return undefined;
  }
  return value;
}

function validateName(value: unknown, fieldErrors: Record<string, string>): string | undefined {
  if (typeof value !== "string") {
    fieldErrors.name = "Recipe name is required";
    return undefined;
  }
  const trimmed = value.trim();
  if (trimmed.length === 0 || trimmed.length > MODIFIER_DICTIONARY.name_max_length) {
    fieldErrors.name = `Recipe name must be 1..${MODIFIER_DICTIONARY.name_max_length} characters`;
    return undefined;
  }
  return trimmed;
}

function validateCustomNotes(
  value: unknown,
  fieldErrors: Record<string, string>,
): string | undefined {
  if (value === undefined || value === null) {
    return "";
  }
  if (typeof value !== "string") {
    fieldErrors.custom_notes = "custom_notes must be a string";
    return undefined;
  }
  const trimmed = value.trim();
  if (trimmed.length > MODIFIER_DICTIONARY.custom_notes_max_length) {
    fieldErrors.custom_notes = `custom_notes must be <= ${MODIFIER_DICTIONARY.custom_notes_max_length} characters`;
    return undefined;
  }
  return trimmed;
}

function validateOptionalBoolean(
  value: unknown,
  defaultValue: boolean,
  fieldName: string,
  fieldErrors: Record<string, string>,
): boolean {
  if (value === undefined) {
    return defaultValue;
  }
  if (typeof value !== "boolean") {
    fieldErrors[fieldName] = `${fieldName} must be a boolean`;
    return defaultValue;
  }
  return value;
}

/**
 * Validate a recipe creation payload against the fixed curated modifier dictionary (REQ-004).
 */
export function validateRecipeCreateInput(input: unknown): ValidatedRecipeInput {
  if (!isRecord(input)) {
    throw validationError("Invalid recipe payload", { body: "Expected JSON object" });
  }

  const fieldErrors: Record<string, string> = {};

  const name = validateName(input.name, fieldErrors);
  const base = validateEnum<CoffeeBase>(input.base, BASE_SET, "base", fieldErrors);
  const volume = validateEnum<CoffeeVolume>(input.volume, VOLUME_SET, "volume", fieldErrors);
  const milk = validateEnum<CoffeeMilk>(input.milk, MILK_SET, "milk", fieldErrors);
  const shots = validateShots(input.shots, fieldErrors);
  const sugar = validateEnum<CoffeeSugar>(input.sugar, SUGAR_SET, "sugar", fieldErrors);
  const temperature = validateEnum<CoffeeTemperature>(
    input.temperature,
    TEMPERATURE_SET,
    "temperature",
    fieldErrors,
  );

  const syrup =
    input.syrup === undefined
      ? ("none" as CoffeeSyrup)
      : validateEnum<CoffeeSyrup>(input.syrup, SYRUP_SET, "syrup", fieldErrors);
  const toppings =
    input.toppings === undefined
      ? ("none" as CoffeeTopping)
      : validateEnum<CoffeeTopping>(input.toppings, TOPPINGS_SET, "toppings", fieldErrors);
  const custom_notes = validateCustomNotes(input.custom_notes, fieldErrors);
  const is_favorite = validateOptionalBoolean(input.is_favorite, false, "is_favorite", fieldErrors);
  const is_usual = validateOptionalBoolean(input.is_usual, false, "is_usual", fieldErrors);

  if (Object.keys(fieldErrors).length > 0) {
    throw validationError("Recipe validation failed", fieldErrors);
  }

  return {
    name: name!,
    base: base!,
    volume: volume!,
    milk: milk!,
    shots: shots!,
    syrup: syrup ?? "none",
    sugar: sugar!,
    temperature: temperature!,
    toppings: toppings ?? "none",
    custom_notes: custom_notes ?? "",
    is_favorite,
    is_usual,
  };
}

/**
 * Validate a partial recipe update payload against the fixed curated modifier dictionary (REQ-004, REQ-005).
 */
export function validateRecipeUpdateInput(input: unknown): Partial<ValidatedRecipeInput> {
  if (!isRecord(input)) {
    throw validationError("Invalid recipe update payload", { body: "Expected JSON object" });
  }

  const fieldErrors: Record<string, string> = {};
  const patch: Partial<ValidatedRecipeInput> = {};

  if ("name" in input && input.name !== undefined) {
    const name = validateName(input.name, fieldErrors);
    if (name !== undefined) patch.name = name;
  }
  if ("base" in input && input.base !== undefined) {
    const base = validateEnum<CoffeeBase>(input.base, BASE_SET, "base", fieldErrors);
    if (base !== undefined) patch.base = base;
  }
  if ("volume" in input && input.volume !== undefined) {
    const volume = validateEnum<CoffeeVolume>(input.volume, VOLUME_SET, "volume", fieldErrors);
    if (volume !== undefined) patch.volume = volume;
  }
  if ("milk" in input && input.milk !== undefined) {
    const milk = validateEnum<CoffeeMilk>(input.milk, MILK_SET, "milk", fieldErrors);
    if (milk !== undefined) patch.milk = milk;
  }
  if ("shots" in input && input.shots !== undefined) {
    const shots = validateShots(input.shots, fieldErrors);
    if (shots !== undefined) patch.shots = shots;
  }
  if ("syrup" in input && input.syrup !== undefined) {
    const syrup = validateEnum<CoffeeSyrup>(input.syrup, SYRUP_SET, "syrup", fieldErrors);
    if (syrup !== undefined) patch.syrup = syrup;
  }
  if ("sugar" in input && input.sugar !== undefined) {
    const sugar = validateEnum<CoffeeSugar>(input.sugar, SUGAR_SET, "sugar", fieldErrors);
    if (sugar !== undefined) patch.sugar = sugar;
  }
  if ("temperature" in input && input.temperature !== undefined) {
    const temperature = validateEnum<CoffeeTemperature>(
      input.temperature,
      TEMPERATURE_SET,
      "temperature",
      fieldErrors,
    );
    if (temperature !== undefined) patch.temperature = temperature;
  }
  if ("toppings" in input && input.toppings !== undefined) {
    const toppings = validateEnum<CoffeeTopping>(
      input.toppings,
      TOPPINGS_SET,
      "toppings",
      fieldErrors,
    );
    if (toppings !== undefined) patch.toppings = toppings;
  }
  if ("custom_notes" in input && input.custom_notes !== undefined) {
    const customNotes = validateCustomNotes(input.custom_notes, fieldErrors);
    if (customNotes !== undefined) patch.custom_notes = customNotes;
  }
  if ("is_favorite" in input && input.is_favorite !== undefined) {
    patch.is_favorite = validateOptionalBoolean(input.is_favorite, false, "is_favorite", fieldErrors);
  }
  if ("is_usual" in input && input.is_usual !== undefined) {
    patch.is_usual = validateOptionalBoolean(input.is_usual, false, "is_usual", fieldErrors);
  }

  if (Object.keys(fieldErrors).length > 0) {
    throw validationError("Recipe update validation failed", fieldErrors);
  }

  if (Object.keys(patch).length === 0) {
    throw validationError("At least one updatable recipe field must be provided", {
      body: "No updatable fields provided",
    });
  }

  return patch;
}

/**
 * Build an immutable order recipe snapshot preserving drink parameters at order creation time (REQ-006, REQ-010).
 */
export function buildRecipeSnapshot(recipe: RecipeSnapshot): RecipeSnapshot {
  return {
    name: recipe.name,
    base: recipe.base,
    volume: recipe.volume,
    milk: recipe.milk,
    shots: recipe.shots,
    syrup: recipe.syrup,
    sugar: recipe.sugar,
    temperature: recipe.temperature,
    toppings: recipe.toppings,
    custom_notes: recipe.custom_notes ?? "",
  };
}

/**
 * Strip all potential PII (name, custom_notes, notes, unknown keys) from an order snapshot during REQ-008 erasure.
 */
export function sanitizeRecipeSnapshot(
  raw: RecipeSnapshot | SanitizedRecipeSnapshot | string,
): SanitizedRecipeSnapshot {
  const parsed: Record<string, unknown> =
    typeof raw === "string"
      ? (JSON.parse(raw) as Record<string, unknown>)
      : (raw as unknown as Record<string, unknown>);

  return {
    base: parsed.base as CoffeeBase,
    volume: parsed.volume as CoffeeVolume,
    milk: parsed.milk as CoffeeMilk,
    shots: Number(parsed.shots),
    syrup: (parsed.syrup as CoffeeSyrup) ?? "none",
    sugar: parsed.sugar as CoffeeSugar,
    temperature: parsed.temperature as CoffeeTemperature,
    toppings: (parsed.toppings as CoffeeTopping) ?? "none",
  };
}
