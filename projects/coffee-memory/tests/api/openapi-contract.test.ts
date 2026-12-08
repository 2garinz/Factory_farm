import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { parse as parseYaml } from "yaml";
import { createApp } from "../../src/app.js";
import { loadEnv } from "../../src/config/env.js";
import { openDatabase } from "../../src/db/connection.js";
import { applySchema } from "../../src/db/schema.js";
import { seedDatabase } from "../../src/db/seed.js";

/**
 * OpenAPI 3.1.0 contract parity & live Hono schema verification (REQ-001..REQ-010, NFR-003, NFR-004).
 */

interface JsonSchema {
  $ref?: string;
  type?: string | string[];
  const?: unknown;
  enum?: unknown[];
  required?: string[];
  properties?: Record<string, JsonSchema>;
  additionalProperties?: boolean | JsonSchema;
  items?: JsonSchema;
  oneOf?: JsonSchema[];
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
  pattern?: string;
  format?: string;
}

interface OpenApiDocument {
  openapi: string;
  info: { title: string; version: string };
  paths: Record<string, Record<string, Record<string, unknown>>>;
  components: {
    securitySchemes: Record<string, Record<string, unknown>>;
    schemas: Record<string, JsonSchema>;
    responses: Record<string, Record<string, unknown>>;
    parameters: Record<string, Record<string, unknown>>;
  };
}

const PROJECT_ROOT = path.resolve(import.meta.dirname, "..", "..");
const OPENAPI_PATH = path.join(PROJECT_ROOT, ".sdd", "openapi.yaml");
const ROUTES_DIR = path.join(PROJECT_ROOT, "src", "routes");

const openDbs: Array<ReturnType<typeof openDatabase>> = [];

afterEach(() => {
  while (openDbs.length > 0) {
    openDbs.pop()!.close();
  }
});

function createContractApp() {
  const db = openDatabase(":memory:");
  openDbs.push(db);
  applySchema(db);
  seedDatabase(db, {
    baristaPin: "1234",
    adminPin: "9999",
    sessionSecret: "contract-session-secret-0123456789abcdef",
    auditSalt: "contract-audit-salt-0123456789abcdef",
  });
  const env = loadEnv({
    BARISTA_PIN: "1234",
    ADMIN_PIN: "9999",
    SESSION_SECRET: "contract-session-secret-0123456789abcdef",
    AUDIT_SALT: "contract-audit-salt-0123456789abcdef",
    COOKIE_MAX_AGE_SEC: "43200",
  });
  return { app: createApp({ db, env }), db, env };
}

function honoPathToOpenApiPath(honoPath: string): string {
  return honoPath.replace(/:([A-Za-z0-9_]+)/g, "{$1}");
}

function extractRoutesFromSourceFiles(): Set<string> {
  const discovered = new Set<string>();
  const routeFiles = fs.readdirSync(ROUTES_DIR).filter((f) => f.endsWith(".ts"));

  const directRouteRe = /routes\.(get|post|put|patch|delete)\(\s*["']([^"']+)["']/g;
  const mutatingOnRe = /routes\.on\(\s*\[\s*\.\.\.MUTATING_METHODS\s*\]\s*,\s*["']([^"']+)["']/g;

  for (const fileName of routeFiles) {
    const content = fs.readFileSync(path.join(ROUTES_DIR, fileName), "utf-8");

    for (const match of content.matchAll(directRouteRe)) {
      const method = match[1].toLowerCase();
      const rawPath = match[2];
      if (!rawPath.includes("*")) {
        discovered.add(`${method} ${honoPathToOpenApiPath(rawPath)}`);
      }
    }

    for (const match of content.matchAll(mutatingOnRe)) {
      const rawPath = match[1];
      if (rawPath.includes("*")) {
        continue;
      }
      for (const method of ["post", "put", "patch", "delete"]) {
        discovered.add(`${method} ${honoPathToOpenApiPath(rawPath)}`);
      }
    }
  }

  return discovered;
}

function resolveSchemaRef(ref: string, doc: OpenApiDocument): JsonSchema {
  const prefix = "#/components/schemas/";
  if (!ref.startsWith(prefix)) {
    throw new Error(`Unsupported $ref: ${ref}`);
  }
  const name = ref.slice(prefix.length);
  const target = doc.components.schemas[name];
  if (!target) {
    throw new Error(`Missing component schema: ${name}`);
  }
  return target;
}

function assertMatchesOpenApiSchema(
  value: unknown,
  schemaInput: JsonSchema,
  doc: OpenApiDocument,
  pointer = "$",
): void {
  const schema = schemaInput.$ref ? resolveSchemaRef(schemaInput.$ref, doc) : schemaInput;

  if (schema.oneOf) {
    const errors: string[] = [];
    for (const candidate of schema.oneOf) {
      try {
        assertMatchesOpenApiSchema(value, candidate, doc, pointer);
        return;
      } catch (err) {
        errors.push(err instanceof Error ? err.message : String(err));
      }
    }
    throw new Error(`${pointer} did not match any oneOf branch: ${errors.join(" | ")}`);
  }

  if (schema.const !== undefined) {
    expect(value, `${pointer} const mismatch`).toBe(schema.const);
  }

  if (schema.enum !== undefined) {
    expect(schema.enum, `${pointer} enum mismatch for ${JSON.stringify(value)}`).toContain(value);
  }

  if (schema.type !== undefined) {
    const allowedTypes = Array.isArray(schema.type) ? schema.type : [schema.type];
    const matchesAny = allowedTypes.some((t) => {
      if (t === "null") return value === null;
      if (t === "array") return Array.isArray(value);
      if (t === "object") return typeof value === "object" && value !== null && !Array.isArray(value);
      if (t === "integer") return typeof value === "number" && Number.isInteger(value);
      if (t === "number") return typeof value === "number" && Number.isFinite(value);
      if (t === "string") return typeof value === "string";
      if (t === "boolean") return typeof value === "boolean";
      return false;
    });
    expect(
      matchesAny,
      `${pointer} expected type ${JSON.stringify(allowedTypes)}, got ${typeof value} (${JSON.stringify(value)})`,
    ).toBe(true);
  }

  if (value === null) {
    return;
  }

  if (typeof value === "number") {
    if (schema.minimum !== undefined) {
      expect(value, `${pointer} < minimum`).toBeGreaterThanOrEqual(schema.minimum);
    }
    if (schema.maximum !== undefined) {
      expect(value, `${pointer} > maximum`).toBeLessThanOrEqual(schema.maximum);
    }
  }

  if (typeof value === "string") {
    if (schema.minLength !== undefined) {
      expect(value.length, `${pointer} < minLength`).toBeGreaterThanOrEqual(schema.minLength);
    }
    if (schema.maxLength !== undefined) {
      expect(value.length, `${pointer} > maxLength`).toBeLessThanOrEqual(schema.maxLength);
    }
    if (schema.pattern !== undefined) {
      expect(value, `${pointer} pattern mismatch`).toMatch(new RegExp(schema.pattern));
    }
    if (schema.format === "date-time") {
      expect(Number.isNaN(Date.parse(value)), `${pointer} invalid ISO date-time`).toBe(false);
    }
  }

  if (Array.isArray(value) && schema.items) {
    value.forEach((item, index) => {
      assertMatchesOpenApiSchema(item, schema.items!, doc, `${pointer}[${index}]`);
    });
    return;
  }

  if (typeof value === "object" && !Array.isArray(value)) {
    const obj = value as Record<string, unknown>;
    if (schema.required) {
      for (const reqKey of schema.required) {
        expect(reqKey in obj, `${pointer} missing required property "${reqKey}"`).toBe(true);
      }
    }
    if (schema.properties) {
      for (const [key, propSchema] of Object.entries(schema.properties)) {
        if (key in obj) {
          assertMatchesOpenApiSchema(obj[key], propSchema, doc, `${pointer}.${key}`);
        }
      }
    }
    if (schema.additionalProperties === false && schema.properties) {
      for (const key of Object.keys(obj)) {
        expect(
          key in schema.properties,
          `${pointer} unexpected additional property "${key}"`,
        ).toBe(true);
      }
    } else if (
      typeof schema.additionalProperties === "object" &&
      schema.additionalProperties !== null
    ) {
      for (const [key, propVal] of Object.entries(obj)) {
        if (!schema.properties || !(key in schema.properties)) {
          assertMatchesOpenApiSchema(
            propVal,
            schema.additionalProperties,
            doc,
            `${pointer}.${key}`,
          );
        }
      }
    }
  }
}

function getResponseJsonSchema(
  doc: OpenApiDocument,
  openApiPath: string,
  method: string,
  status: string,
): JsonSchema {
  const pathItem = doc.paths[openApiPath];
  expect(pathItem, `Missing OpenAPI path ${openApiPath}`).toBeDefined();
  const op = pathItem[method.toLowerCase()];
  expect(op, `Missing OpenAPI method ${method} ${openApiPath}`).toBeDefined();
  const responses = op.responses as Record<string, Record<string, unknown>>;
  let responseObj = responses[status];
  if (responseObj && typeof responseObj.$ref === "string") {
    const refName = responseObj.$ref.replace("#/components/responses/", "");
    responseObj = doc.components.responses[refName];
  }
  expect(responseObj, `Missing response ${status} for ${method} ${openApiPath}`).toBeDefined();
  const content = responseObj.content as Record<string, { schema: JsonSchema }>;
  return content["application/json"].schema;
}

describe("OpenAPI 3.1.0 Contract & Route Parity (REQ-001..REQ-010, NFR-003, NFR-004)", () => {
  it("REQ-001 REQ-009 NFR-003 parses .sdd/openapi.yaml as OpenAPI 3.1.0 with cm_session cookie securityScheme and ErrorEnvelope", () => {
    const raw = fs.readFileSync(OPENAPI_PATH, "utf-8");
    const doc = parseYaml(raw) as OpenApiDocument;

    expect(doc.openapi).toBe("3.1.0");
    expect(doc.info.title).toBe("Coffee Memory API");
    expect(doc.components.securitySchemes.cm_session).toEqual(
      expect.objectContaining({
        type: "apiKey",
        in: "cookie",
        name: "cm_session",
      }),
    );

    const errorSchema = doc.components.schemas.ErrorEnvelope;
    expect(errorSchema).toBeDefined();
    expect(errorSchema.properties?.error?.required).toEqual(["code", "message"]);
    expect(errorSchema.properties?.error?.properties?.fieldErrors).toBeDefined();
    expect(errorSchema.properties?.error?.properties?.details).toBeDefined();
  });

  it("REQ-001..REQ-010 ensures bidirectional parity between src/routes/*.ts, mounted Hono routes, and openapi.yaml paths", () => {
    const doc = parseYaml(fs.readFileSync(OPENAPI_PATH, "utf-8")) as OpenApiDocument;
    const sourceRoutes = extractRoutesFromSourceFiles();

    const { app } = createContractApp();
    const mountedApiOrShareRoutes = new Set<string>();
    for (const r of app.routes) {
      if (r.path.includes("*")) {
        continue;
      }
      if (r.path.startsWith("/api/") || r.path === "/my" || r.path.startsWith("/my/")) {
        mountedApiOrShareRoutes.add(`${r.method.toLowerCase()} ${honoPathToOpenApiPath(r.path)}`);
      }
    }

    const openApiOperations = new Set<string>();
    const httpMethods = new Set(["get", "post", "put", "patch", "delete"]);
    for (const [openApiPath, pathItem] of Object.entries(doc.paths)) {
      for (const method of Object.keys(pathItem)) {
        if (httpMethods.has(method.toLowerCase())) {
          openApiOperations.add(`${method.toLowerCase()} ${openApiPath}`);
        }
      }
    }

    for (const routeKey of sourceRoutes) {
      expect(
        openApiOperations.has(routeKey),
        `Route from src/routes/*.ts missing in openapi.yaml: ${routeKey}`,
      ).toBe(true);
    }

    for (const routeKey of mountedApiOrShareRoutes) {
      expect(
        openApiOperations.has(routeKey),
        `Mounted Hono route missing in openapi.yaml: ${routeKey}`,
      ).toBe(true);
    }

    for (const specOp of openApiOperations) {
      expect(
        sourceRoutes.has(specOp),
        `Operation in openapi.yaml not found in src/routes/*.ts: ${specOp}`,
      ).toBe(true);
    }
  });

  it("REQ-001..REQ-010 NFR-003 NFR-004 verifies live createApp responses for /api/health, auth, customers, recipes, orders, and /api/public/share/:token match OpenAPI schemas", async () => {
    const doc = parseYaml(fs.readFileSync(OPENAPI_PATH, "utf-8")) as OpenApiDocument;
    const { app } = createContractApp();

    // 1. GET /api/health
    const healthRes = await app.request("/api/health");
    expect(healthRes.status).toBe(200);
    const healthJson = await healthRes.json();
    expect(healthJson).toEqual({ ok: true, db: "connected", cafes: 3 });
    assertMatchesOpenApiSchema(
      healthJson,
      getResponseJsonSchema(doc, "/api/health", "get", "200"),
      doc,
      "GET /api/health",
    );

    // 2. Unauthenticated GET /api/auth/me -> 401 ErrorEnvelope
    const unauthMe = await app.request("/api/auth/me");
    expect(unauthMe.status).toBe(401);
    assertMatchesOpenApiSchema(
      await unauthMe.json(),
      getResponseJsonSchema(doc, "/api/auth/me", "get", "401"),
      doc,
      "GET /api/auth/me 401",
    );

    // 3. POST /api/auth/login -> 200 LoginResponse + cm_session cookie
    const loginRes = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ role: "barista", pin: "1234" }),
    });
    expect(loginRes.status).toBe(200);
    const setCookie = loginRes.headers.get("set-cookie") ?? "";
    const sessionMatch = setCookie.match(/cm_session=([^;]+)/);
    expect(sessionMatch).not.toBeNull();
    const cookieHeader = `cm_session=${sessionMatch![1]}`;
    assertMatchesOpenApiSchema(
      await loginRes.json(),
      getResponseJsonSchema(doc, "/api/auth/login", "post", "200"),
      doc,
      "POST /api/auth/login",
    );

    // 4. GET /api/cafes & GET /api/modifiers
    const cafesRes = await app.request("/api/cafes", { headers: { cookie: cookieHeader } });
    expect(cafesRes.status).toBe(200);
    assertMatchesOpenApiSchema(
      await cafesRes.json(),
      getResponseJsonSchema(doc, "/api/cafes", "get", "200"),
      doc,
      "GET /api/cafes",
    );

    const modRes = await app.request("/api/modifiers", { headers: { cookie: cookieHeader } });
    expect(modRes.status).toBe(200);
    assertMatchesOpenApiSchema(
      await modRes.json(),
      getResponseJsonSchema(doc, "/api/modifiers", "get", "200"),
      doc,
      "GET /api/modifiers",
    );

    // 5. POST /api/customers -> 201
    const createCustRes = await app.request("/api/customers", {
      method: "POST",
      headers: { "content-type": "application/json", cookie: cookieHeader },
      body: JSON.stringify({
        name: "Контракт Гость",
        phone: "+7 999 333-22-11",
        notes: "INTERNAL_PII_NOTE",
        consent_accepted: true,
        consent_version: "v1.0-152fz",
        cafe_id: 2,
      }),
    });
    expect(createCustRes.status).toBe(201);
    const createCustJson = (await createCustRes.json()) as {
      customer: { id: number; share_token: string };
    };
    assertMatchesOpenApiSchema(
      createCustJson,
      getResponseJsonSchema(doc, "/api/customers", "post", "201"),
      doc,
      "POST /api/customers",
    );

    const customerId = createCustJson.customer.id;
    const shareToken = createCustJson.customer.share_token;

    // 6. POST /api/customers/{id}/recipes -> 201
    const createRecRes = await app.request(`/api/customers/${customerId}/recipes`, {
      method: "POST",
      headers: { "content-type": "application/json", cookie: cookieHeader },
      body: JSON.stringify({
        name: "Овсяный флэт уайт",
        base: "flat_white",
        volume: "200 ml",
        milk: "oat",
        shots: 2,
        syrup: "none",
        sugar: "none",
        temperature: "standard",
        toppings: "cinnamon",
        custom_notes: "погорячее",
        is_favorite: true,
        is_usual: true,
      }),
    });
    expect(createRecRes.status).toBe(201);
    assertMatchesOpenApiSchema(
      await createRecRes.json(),
      getResponseJsonSchema(doc, "/api/customers/{id}/recipes", "post", "201"),
      doc,
      "POST /api/customers/{id}/recipes",
    );

    // 7. POST /api/customers/{id}/usual-order -> 201 & POST /api/orders/{id}/undo -> 200
    const orderRes = await app.request(`/api/customers/${customerId}/usual-order`, {
      method: "POST",
      headers: { "content-type": "application/json", cookie: cookieHeader },
      body: JSON.stringify({ cafe_id: 2 }),
    });
    expect(orderRes.status).toBe(201);
    const orderJson = (await orderRes.json()) as { order: { id: number } };
    assertMatchesOpenApiSchema(
      orderJson,
      getResponseJsonSchema(doc, "/api/customers/{id}/usual-order", "post", "201"),
      doc,
      "POST /api/customers/{id}/usual-order",
    );

    const undoRes = await app.request(`/api/orders/${orderJson.order.id}/undo`, {
      method: "POST",
      headers: { cookie: cookieHeader },
    });
    expect(undoRes.status).toBe(200);
    assertMatchesOpenApiSchema(
      await undoRes.json(),
      getResponseJsonSchema(doc, "/api/orders/{id}/undo", "post", "200"),
      doc,
      "POST /api/orders/{id}/undo",
    );

    // 8. GET /api/public/share/{token} -> 200 strictly allowlisted & 404 on unknown
    const shareRes = await app.request(`/api/public/share/${shareToken}`);
    expect(shareRes.status).toBe(200);
    const shareJson = await shareRes.json();
    assertMatchesOpenApiSchema(
      shareJson,
      getResponseJsonSchema(doc, "/api/public/share/{token}", "get", "200"),
      doc,
      "GET /api/public/share/{token}",
    );
    const rawShareText = JSON.stringify(shareJson);
    expect(rawShareText).not.toContain("79993332211");
    expect(rawShareText).not.toContain("INTERNAL_PII_NOTE");

    const missingShareRes = await app.request("/api/public/share/nonexistent-token");
    expect(missingShareRes.status).toBe(404);
    assertMatchesOpenApiSchema(
      await missingShareRes.json(),
      getResponseJsonSchema(doc, "/api/public/share/{token}", "get", "404"),
      doc,
      "GET /api/public/share/{token} 404",
    );

    const postShareRes = await app.request(`/api/public/share/${shareToken}`, { method: "POST" });
    expect(postShareRes.status).toBe(405);
    assertMatchesOpenApiSchema(
      await postShareRes.json(),
      getResponseJsonSchema(doc, "/api/public/share/{token}", "post", "405"),
      doc,
      "POST /api/public/share/{token} 405",
    );
  });
});
