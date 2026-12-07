import type { Context } from "hono";
import { validationError } from "../domain/errors.js";

/**
 * Shared HTTP parameter and JSON body parsing helpers for Hono route handlers.
 */

export function parsePositiveIntParam(raw: string, fieldName = "id"): number {
  const trimmed = raw.trim();
  if (!/^[1-9]\d*$/.test(trimmed)) {
    throw validationError(`Invalid ${fieldName}`, {
      [fieldName]: `${fieldName} must be a positive integer`,
    });
  }
  const value = Number.parseInt(trimmed, 10);
  if (!Number.isSafeInteger(value) || value < 1) {
    throw validationError(`Invalid ${fieldName}`, {
      [fieldName]: `${fieldName} must be a positive integer`,
    });
  }
  return value;
}

export function parsePositiveIntField(value: unknown, fieldName: string): number {
  if (typeof value !== "number" || !Number.isInteger(value) || !Number.isSafeInteger(value) || value < 1) {
    throw validationError(`Invalid ${fieldName}`, {
      [fieldName]: `${fieldName} must be a positive integer`,
    });
  }
  return value;
}

export function parseOptionalLimitQuery(raw: string | undefined, defaultLimit = 100): number {
  if (raw === undefined || raw.trim() === "") {
    return defaultLimit;
  }
  if (!/^[1-9]\d*$/.test(raw.trim())) {
    throw validationError("Invalid limit query parameter", {
      limit: "limit must be a positive integer",
    });
  }
  return Number.parseInt(raw.trim(), 10);
}

function parseJsonRecord(text: string): Record<string, unknown> {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    throw validationError("Invalid JSON request body", { body: "Malformed JSON" });
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw validationError("Request body must be a JSON object", { body: "Expected JSON object" });
  }
  return parsed as Record<string, unknown>;
}

export async function readJsonObject(c: Context): Promise<Record<string, unknown>> {
  const text = await c.req.text();
  if (text.trim().length === 0) {
    throw validationError("Request body is required", { body: "Expected JSON object" });
  }
  return parseJsonRecord(text);
}

export async function readOptionalJsonObject(c: Context): Promise<Record<string, unknown>> {
  const text = await c.req.text();
  if (text.trim().length === 0) {
    return {};
  }
  return parseJsonRecord(text);
}
