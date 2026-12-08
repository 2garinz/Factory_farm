import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { performance } from "node:perf_hooks";
import type { DatabaseSync } from "node:sqlite";
import { serve, type ServerType } from "@hono/node-server";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { createApp } from "../../src/app.js";
import { loadEnv, type EnvConfig } from "../../src/config/env.js";
import { bootstrapDatabase } from "../../src/db/seed.js";
import { sortRecipesDeterministic } from "../../src/domain/sorting.js";

/**
 * Full-stack TCP HTTP E2E suite against real @hono/node-server and on-disk SQLite DB
 * (REQ-001..REQ-010, NFR-001..NFR-004).
 */

interface HttpResponse<T = unknown> {
  status: number;
  headers: Headers;
  text: string;
  json: T;
}

class RealCookieJar {
  private readonly cookies = new Map<string, string>();
  public readonly lastSetCookies: string[] = [];

  applyResponse(headers: Headers): void {
    const rawList =
      typeof headers.getSetCookie === "function"
        ? headers.getSetCookie()
        : headers.get("set-cookie")
          ? [headers.get("set-cookie")!]
          : [];

    if (rawList.length > 0) {
      this.lastSetCookies.length = 0;
      this.lastSetCookies.push(...rawList);
    }

    for (const raw of rawList) {
      const parts = raw.split(";").map((part) => part.trim());
      const nameValue = parts[0];
      if (!nameValue) continue;
      const eqIdx = nameValue.indexOf("=");
      if (eqIdx <= 0) continue;
      const name = nameValue.slice(0, eqIdx).trim();
      const value = nameValue.slice(eqIdx + 1).trim();

      const maxAgeAttr = parts.find((p) => /^max-age=/i.test(p));
      const isCleared =
        value === "" || (maxAgeAttr !== undefined && Number(maxAgeAttr.split("=")[1]) <= 0);
      if (isCleared) {
        this.cookies.delete(name);
      } else {
        this.cookies.set(name, value);
      }
    }
  }

  headerValue(): string | undefined {
    if (this.cookies.size === 0) {
      return undefined;
    }
    return Array.from(this.cookies.entries())
      .map(([name, value]) => `${name}=${value}`)
      .join("; ");
  }

  get(name: string): string | undefined {
    return this.cookies.get(name);
  }
}

async function httpRequest<T = unknown>(
  baseUrl: string,
  pathname: string,
  options: {
    method?: string;
    jar?: RealCookieJar;
    headers?: Record<string, string>;
    body?: unknown;
  } = {},
): Promise<HttpResponse<T>> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {
    ...(options.headers ?? {}),
  };

  if (options.jar) {
    const cookieHeader = options.jar.headerValue();
    if (cookieHeader) {
      headers.cookie = cookieHeader;
    }
  }

  let bodyStr: string | undefined;
  if (options.body !== undefined) {
    if (typeof options.body === "string") {
      bodyStr = options.body;
    } else {
      bodyStr = JSON.stringify(options.body);
      if (!headers["content-type"]) {
        headers["content-type"] = "application/json";
      }
    }
  }

  const res = await fetch(`${baseUrl}${pathname}`, {
    method,
    headers,
    body: bodyStr,
    redirect: "manual",
  });

  if (options.jar) {
    options.jar.applyResponse(res.headers);
  }

  const text = await res.text();
  let parsed = null as T;
  if (text.length > 0) {
    try {
      parsed = JSON.parse(text) as T;
    } catch {
      parsed = null as T;
    }
  }

  return {
    status: res.status,
    headers: res.headers,
    text,
    json: parsed,
  };
}

async function startRealHttpServer(options: {
  dbPath: string;
  nowMs?: () => number;
}): Promise<{
  server: ServerType;
  db: DatabaseSync;
  baseUrl: string;
  env: EnvConfig;
}> {
  const env = loadEnv({
    DB_PATH: options.dbPath,
    BARISTA_PIN: "1234",
    ADMIN_PIN: "9999",
    SESSION_SECRET: "e2e-session-secret-0123456789abcdef0123456789",
    AUDIT_SALT: "e2e-audit-salt-0123456789abcdef0123456789",
    COOKIE_MAX_AGE_SEC: "43200",
    COOKIE_SECURE: "false",
  });

  const { db } = bootstrapDatabase(options.dbPath, {
    baristaPin: env.BARISTA_PIN,
    adminPin: env.ADMIN_PIN,
    sessionSecret: env.SESSION_SECRET,
    auditSalt: env.AUDIT_SALT,
    includeDemoData: false,
  });

  const app = createApp({
    db,
    env,
    nowMs: options.nowMs,
  });

  let server!: ServerType;
  const baseUrl = await new Promise<string>((resolve, reject) => {
    server = serve(
      {
        fetch: app.fetch,
        hostname: "127.0.0.1",
        port: 0,
      },
      (info) => {
        resolve(`http://127.0.0.1:${info.port}`);
      },
    );
    server.on("error", reject);
  });

  return { server, db, baseUrl, env };
}

async function stopRealHttpServer(server: ServerType | undefined, db: DatabaseSync | undefined): Promise<void> {
  if (server) {
    if ("closeAllConnections" in server && typeof server.closeAllConnections === "function") {
      server.closeAllConnections();
    }
    await new Promise<void>((resolve) => {
      server.close(() => resolve());
    });
  }
  if (db && db.isOpen) {
    db.close();
  }
}

describe("Coffee Memory Full-Stack E2E (Real TCP HTTP + Disk SQLite)", () => {
  let tmpDir: string;
  let dbPath: string;
  let server: ServerType;
  let db: DatabaseSync;
  let baseUrl: string;

  let sharedCustomerId = 0;
  let sharedShareToken = "";
  let rotatedShareToken = "";

  beforeAll(async () => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "cm-e2e-"));
    dbPath = path.join(tmpDir, "coffee-memory-e2e.db");
    const started = await startRealHttpServer({ dbPath });
    server = started.server;
    db = started.db;
    baseUrl = started.baseUrl;
  });

  afterAll(async () => {
    await stopRealHttpServer(server, db);
    if (tmpDir && fs.existsSync(tmpDir)) {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  it("REQ-009 NFR-003 AC-009.1 AC-009.2 AC-009.3 AC-009.4 enforces PIN cookie auth, rejects raw x-role, enforces RBAC, edits cafe #2, and rotates Barista PIN", async () => {
    // Unauthenticated GET /api/auth/me & GET /api/customers -> 401
    const unauthMe = await httpRequest<{ error: { code: string } }>(baseUrl, "/api/auth/me");
    expect(unauthMe.status).toBe(401);
    expect(unauthMe.json.error.code).toBe("UNAUTHORIZED");

    const unauthCustomers = await httpRequest<{ error: { code: string } }>(
      baseUrl,
      "/api/customers?q=4567",
    );
    expect(unauthCustomers.status).toBe(401);
    expect(unauthCustomers.json.error.code).toBe("UNAUTHORIZED");

    // Raw forged header x-role: admin without cookie -> 401
    for (const [method, endpoint] of [
      ["GET", "/api/auth/me"],
      ["GET", "/api/customers"],
      ["PATCH", "/api/cafes/1"],
      ["POST", "/api/admin/barista-pin"],
      ["DELETE", "/api/customers/1"],
      ["GET", "/api/admin/audit-logs"],
      ["GET", "/api/admin/consent-logs"],
    ] as const) {
      const forgedRes = await httpRequest<{ error: { code: string } }>(baseUrl, endpoint, {
        method,
        headers: { "x-role": "admin" },
        body: method === "GET" || method === "DELETE" ? undefined : {},
      });
      expect(forgedRes.status, `${method} ${endpoint} must reject forged x-role`).toBe(401);
      expect(forgedRes.json.error.code).toBe("UNAUTHORIZED");
    }

    // Login as Barista (1234) -> HttpOnly cookie received -> GET /api/auth/me -> 200
    const baristaJar = new RealCookieJar();
    const baristaLogin = await httpRequest<{ role: string; expiresAt: string }>(
      baseUrl,
      "/api/auth/login",
      {
        method: "POST",
        jar: baristaJar,
        body: { role: "barista", pin: "1234" },
      },
    );
    expect(baristaLogin.status).toBe(200);
    expect(baristaLogin.json.role).toBe("barista");
    expect(baristaJar.get("cm_session")).toBeTruthy();

    const setCookieStr = baristaJar.lastSetCookies.join("; ");
    expect(setCookieStr).toContain("HttpOnly");
    expect(setCookieStr).toContain("SameSite=Lax");
    expect(setCookieStr).toContain("Path=/");
    const maxAgeMatch = setCookieStr.match(/Max-Age=(\d+)/i);
    expect(maxAgeMatch).not.toBeNull();
    expect(Number(maxAgeMatch![1])).toBeLessThanOrEqual(43200);

    const baristaMe = await httpRequest<{ authenticated: boolean; role: string }>(
      baseUrl,
      "/api/auth/me",
      { jar: baristaJar },
    );
    expect(baristaMe.status).toBe(200);
    expect(baristaMe.json).toEqual({ authenticated: true, role: "barista" });

    // Barista receives 403 on Admin-only endpoints
    const baristaPatchCafe = await httpRequest(baseUrl, "/api/cafes/1", {
      method: "PATCH",
      jar: baristaJar,
      body: { name: "Unauthorized Edit" },
    });
    expect(baristaPatchCafe.status).toBe(403);

    const baristaRotatePin = await httpRequest(baseUrl, "/api/admin/barista-pin", {
      method: "POST",
      jar: baristaJar,
      body: { pin: "5678" },
    });
    expect(baristaRotatePin.status).toBe(403);

    const baristaDeleteCustomer = await httpRequest(baseUrl, "/api/customers/1", {
      method: "DELETE",
      jar: baristaJar,
    });
    expect(baristaDeleteCustomer.status).toBe(403);

    const baristaConsentLogs = await httpRequest(baseUrl, "/api/admin/consent-logs", {
      jar: baristaJar,
    });
    expect(baristaConsentLogs.status).toBe(403);

    const baristaAuditLogs = await httpRequest(baseUrl, "/api/admin/audit-logs", {
      jar: baristaJar,
    });
    expect(baristaAuditLogs.status).toBe(403);

    // Login as Admin (9999) -> edit cafe metadata PATCH /api/cafes/2 -> 200 persisted
    const adminJar = new RealCookieJar();
    const adminLogin = await httpRequest<{ role: string }>(baseUrl, "/api/auth/login", {
      method: "POST",
      jar: adminJar,
      body: { role: "admin", pin: "9999" },
    });
    expect(adminLogin.status).toBe(200);
    expect(adminLogin.json.role).toBe("admin");

    const patchCafe2 = await httpRequest<{
      cafe: { id: number; name: string; address: string };
    }>(baseUrl, "/api/cafes/2", {
      method: "PATCH",
      jar: adminJar,
      body: {
        name: "Кофейня №2 — Покровка (обновлено)",
        address: "ул. Покровка, 27А",
      },
    });
    expect(patchCafe2.status).toBe(200);
    expect(patchCafe2.json.cafe.name).toBe("Кофейня №2 — Покровка (обновлено)");
    expect(patchCafe2.json.cafe.address).toBe("ул. Покровка, 27А");

    const listCafes = await httpRequest<{
      cafes: Array<{ id: number; name: string; address: string }>;
    }>(baseUrl, "/api/cafes", { jar: adminJar });
    expect(listCafes.status).toBe(200);
    expect(listCafes.json.cafes).toHaveLength(3);
    expect(listCafes.json.cafes.find((c) => c.id === 2)?.name).toBe(
      "Кофейня №2 — Покровка (обновлено)",
    );

    // MVP disallows adding or deleting cafes (405)
    expect(
      (
        await httpRequest(baseUrl, "/api/cafes", {
          method: "POST",
          jar: adminJar,
          body: { name: "Cafe 4" },
        })
      ).status,
    ).toBe(405);
    expect(
      (await httpRequest(baseUrl, "/api/cafes/1", { method: "DELETE", jar: adminJar })).status,
    ).toBe(405);

    // Rotate Barista PIN -> old PIN (1234) fails 401, new PIN (5678) succeeds 200
    const rotatePinRes = await httpRequest<{ ok: boolean }>(baseUrl, "/api/admin/barista-pin", {
      method: "POST",
      jar: adminJar,
      body: { pin: "5678" },
    });
    expect(rotatePinRes.status).toBe(200);
    expect(rotatePinRes.json).toEqual({ ok: true });

    const oldPinAttempt = await httpRequest<{ error: { code: string } }>(
      baseUrl,
      "/api/auth/login",
      {
        method: "POST",
        body: { role: "barista", pin: "1234" },
      },
    );
    expect(oldPinAttempt.status).toBe(401);
    expect(oldPinAttempt.json.error.code).toBe("INVALID_CREDENTIALS");

    const rotatedBaristaJar = new RealCookieJar();
    const newPinAttempt = await httpRequest<{ role: string }>(baseUrl, "/api/auth/login", {
      method: "POST",
      jar: rotatedBaristaJar,
      body: { role: "barista", pin: "5678" },
    });
    expect(newPinAttempt.status).toBe(200);
    expect(newPinAttempt.json.role).toBe("barista");

    const rotatedMe = await httpRequest<{ authenticated: boolean; role: string }>(
      baseUrl,
      "/api/auth/me",
      { jar: rotatedBaristaJar },
    );
    expect(rotatedMe.status).toBe(200);
    expect(rotatedMe.json).toEqual({ authenticated: true, role: "barista" });

    // Logout clears session cookie
    const logoutRes = await httpRequest<{ ok: boolean }>(baseUrl, "/api/auth/logout", {
      method: "POST",
      jar: rotatedBaristaJar,
    });
    expect(logoutRes.status).toBe(200);
    expect(logoutRes.json).toEqual({ ok: true });
    expect((await httpRequest(baseUrl, "/api/auth/me", { jar: rotatedBaristaJar })).status).toBe(
      401,
    );

    // Restore Barista PIN back to "1234" for independent subsequent journeys
    const restorePinRes = await httpRequest<{ ok: boolean }>(baseUrl, "/api/admin/barista-pin", {
      method: "POST",
      jar: adminJar,
      body: { pin: "1234" },
    });
    expect(restorePinRes.status).toBe(200);
  });

  it("REQ-001 REQ-002 REQ-003 REQ-004 REQ-005 REQ-006 REQ-010 NFR-001 AC-001.1..AC-006.5 AC-010.1..AC-010.3 completes multi-cafe registration, recipes, atomic usual swap, fast search, 1-click order, and 10s soft undo", async () => {
    const baristaJar = new RealCookieJar();
    const login = await httpRequest(baseUrl, "/api/auth/login", {
      method: "POST",
      jar: baristaJar,
      body: { role: "barista", pin: "1234" },
    });
    expect(login.status).toBe(200);

    // AC-001.3: invalid cafe_id rejected with 400 INVALID_CAFE_ID
    const invalidCafeReg = await httpRequest<{ error: { code: string } }>(
      baseUrl,
      "/api/customers",
      {
        method: "POST",
        jar: baristaJar,
        body: {
          name: "Невалидная точка",
          phone: "+79990009988",
          consent_accepted: true,
          cafe_id: 99,
        },
      },
    );
    expect(invalidCafeReg.status).toBe(400);
    expect(invalidCafeReg.json.error.code).toBe("INVALID_CAFE_ID");

    // REQ-003 AC-003.1: Register customer with PD consent at Cafe #1
    const regRes = await httpRequest<{
      customer: {
        id: number;
        name: string;
        phone_normalized: string;
        notes: string;
        share_token: string;
      };
      consentLog: {
        id: number;
        customer_id: number;
        cafe_id: number;
        actor_role: string;
        accepted: boolean;
      };
    }>(baseUrl, "/api/customers", {
      method: "POST",
      jar: baristaJar,
      body: {
        name: "Алёна Смирнова",
        phone: "8 (999) 123-45-67",
        notes: "Внутренняя заметка: любит столик у окна",
        consent_accepted: true,
        consent_version: "v1.0-152fz",
        cafe_id: 1,
      },
    });
    expect(regRes.status).toBe(201);
    expect(regRes.json.customer.phone_normalized).toBe("+79991234567");
    expect(regRes.json.customer.share_token.length).toBeGreaterThanOrEqual(22);
    expect(regRes.json.consentLog.cafe_id).toBe(1);
    expect(regRes.json.consentLog.actor_role).toBe("barista");
    expect(regRes.json.consentLog.accepted).toBe(true);

    sharedCustomerId = regRes.json.customer.id;
    sharedShareToken = regRes.json.customer.share_token;

    // AC-003.3: Duplicate phone -> 409 DUPLICATE_PHONE
    const dupRes = await httpRequest<{
      error: {
        code: string;
        details: { existing_customer_id: number; existing_customer_name: string };
      };
    }>(baseUrl, "/api/customers", {
      method: "POST",
      jar: baristaJar,
      body: {
        name: "Дубль Алёны",
        phone: "9991234567",
        consent_accepted: true,
        cafe_id: 2,
      },
    });
    expect(dupRes.status).toBe(409);
    expect(dupRes.json.error.code).toBe("DUPLICATE_PHONE");
    expect(dupRes.json.error.details.existing_customer_id).toBe(sharedCustomerId);

    // AC-004.3: Invalid curated modifier / shots -> 400 VALIDATION_ERROR
    const badRecipeRes = await httpRequest<{ error: { code: string } }>(
      baseUrl,
      `/api/customers/${sharedCustomerId}/recipes`,
      {
        method: "POST",
        jar: baristaJar,
        body: {
          name: "Невалидный",
          base: "matcha",
          volume: "500 ml",
          milk: "oat",
          shots: 7,
          sugar: "none",
          temperature: "standard",
        },
      },
    );
    expect(badRecipeRes.status).toBe(400);
    expect(badRecipeRes.json.error.code).toBe("VALIDATION_ERROR");

    // REQ-004 / REQ-005: Create 1st recipe (oat cappuccino without sugar, explicit is_usual: true)
    const r1Res = await httpRequest<{
      recipe: { id: number; name: string; milk: string; sugar: string; is_usual: boolean };
      recipes: Array<{ id: number; is_usual: boolean; is_favorite: boolean }>;
    }>(baseUrl, `/api/customers/${sharedCustomerId}/recipes`, {
      method: "POST",
      jar: baristaJar,
      body: {
        name: "Овсяный капучино",
        base: "cappuccino",
        volume: "300 ml",
        milk: "oat",
        shots: 2,
        syrup: "none",
        sugar: "none",
        temperature: "standard",
        toppings: "none",
        custom_notes: "без сахара, пышная пенка",
        is_favorite: false,
        is_usual: true,
      },
    });
    expect(r1Res.status).toBe(201);
    expect(r1Res.json.recipe.is_usual).toBe(true);
    const r1Id = r1Res.json.recipe.id;

    // Create 2nd recipe (double espresso with cinnamon, is_favorite: true)
    const r2Res = await httpRequest<{
      recipe: { id: number; name: string; is_usual: boolean; is_favorite: boolean };
      recipes: Array<{ id: number; is_usual: boolean; is_favorite: boolean }>;
    }>(baseUrl, `/api/customers/${sharedCustomerId}/recipes`, {
      method: "POST",
      jar: baristaJar,
      body: {
        name: "Двойной эспрессо с корицей",
        base: "espresso",
        volume: "200 ml",
        milk: "none",
        shots: 2,
        syrup: "none",
        sugar: "none",
        temperature: "standard",
        toppings: "cinnamon",
        custom_notes: "щепотка корицы",
        is_favorite: true,
        is_usual: false,
      },
    });
    expect(r2Res.status).toBe(201);
    const r2Id = r2Res.json.recipe.id;

    // Create 3rd regular recipe so sorting across usual, favorite, and regular is fully exercised
    const r3Res = await httpRequest<{
      recipe: { id: number };
      recipes: Array<{ id: number; is_usual: boolean; is_favorite: boolean }>;
    }>(baseUrl, `/api/customers/${sharedCustomerId}/recipes`, {
      method: "POST",
      jar: baristaJar,
      body: {
        name: "Классический фильтр",
        base: "filter",
        volume: "300 ml",
        milk: "none",
        shots: 1,
        sugar: "none",
        temperature: "standard",
        is_favorite: false,
        is_usual: false,
      },
    });
    expect(r3Res.status).toBe(201);
    const r3Id = r3Res.json.recipe.id;
    expect(r3Res.json.recipes.map((r) => r.id)).toEqual([r1Id, r2Id, r3Id]);

    // AC-005.1 / AC-005.2: Atomic swap when toggling is_usual: true on 2nd recipe + deterministic sort
    const swapRes = await httpRequest<{
      recipe: { id: number; is_usual: boolean };
      recipes: Array<{ id: number; is_usual: boolean; is_favorite: boolean; updated_at: string }>;
    }>(baseUrl, `/api/recipes/${r2Id}`, {
      method: "PATCH",
      jar: baristaJar,
      body: { is_usual: true },
    });
    expect(swapRes.status).toBe(200);
    expect(swapRes.json.recipe.is_usual).toBe(true);
    expect(swapRes.json.recipes.filter((r) => r.is_usual).map((r) => r.id)).toEqual([r2Id]);
    expect(swapRes.json.recipes[0].id).toBe(r2Id);
    expect(swapRes.json.recipes.map((r) => r.id)).toEqual(
      sortRecipesDeterministic(swapRes.json.recipes).map((r) => r.id),
    );

    // AC-002.1 / AC-002.2 / NFR-001: Search from Cafe #2 by last 4 digits and Cyrillic folded name (< 150ms)
    const t0Digits = performance.now();
    const searchDigits = await httpRequest<{
      items: Array<{
        id: number;
        name: string;
        phone_normalized: string;
        usual_recipe: { id: number; name: string; is_usual: boolean } | null;
        active_order_count: number;
      }>;
      elapsedMs: number;
    }>(baseUrl, "/api/customers?q=4567", { jar: baristaJar });
    const digitsRttMs = performance.now() - t0Digits;
    expect(searchDigits.status).toBe(200);
    expect(digitsRttMs).toBeLessThan(150);
    expect(searchDigits.json.elapsedMs).toBeLessThan(150);
    expect(searchDigits.json.items.map((c) => c.id)).toEqual([sharedCustomerId]);
    expect(searchDigits.json.items[0].usual_recipe?.id).toBe(r2Id);
    expect(searchDigits.json.items[0].usual_recipe?.name).toBe("Двойной эспрессо с корицей");

    const t0Name = performance.now();
    const searchName = await httpRequest<{
      items: Array<{
        id: number;
        usual_recipe: { id: number; name: string } | null;
      }>;
      elapsedMs: number;
    }>(baseUrl, `/api/customers?q=${encodeURIComponent("алена")}`, { jar: baristaJar });
    const nameRttMs = performance.now() - t0Name;
    expect(searchName.status).toBe(200);
    expect(nameRttMs).toBeLessThan(150);
    expect(searchName.json.elapsedMs).toBeLessThan(150);
    expect(searchName.json.items.map((c) => c.id)).toEqual([sharedCustomerId]);
    expect(searchName.json.items[0].usual_recipe?.id).toBe(r2Id);

    const searchNameYo = await httpRequest<{
      items: Array<{ id: number }>;
      elapsedMs: number;
    }>(baseUrl, `/api/customers?q=${encodeURIComponent("алёна")}`, { jar: baristaJar });
    expect(searchNameYo.status).toBe(200);
    expect(searchNameYo.json.elapsedMs).toBeLessThan(150);
    expect(searchNameYo.json.items.map((c) => c.id)).toEqual([sharedCustomerId]);

    // AC-002.3: 0-match query returns empty array cleanly
    const searchMiss = await httpRequest<{ items: unknown[] }>(
      baseUrl,
      `/api/customers?q=${encodeURIComponent("НесуществующийГость")}`,
      { jar: baristaJar },
    );
    expect(searchMiss.status).toBe(200);
    expect(searchMiss.json.items).toEqual([]);

    // AC-001.2: Unified profile loaded without duplicate when accessed from Cafe #2
    const profileRes = await httpRequest<{
      customer: { id: number; order_count: number };
      recipes: Array<{ id: number; is_usual: boolean; is_favorite: boolean; updated_at: string }>;
    }>(baseUrl, `/api/customers/${sharedCustomerId}`, { jar: baristaJar });
    expect(profileRes.status).toBe(200);
    expect(profileRes.json.customer.id).toBe(sharedCustomerId);
    expect(profileRes.json.recipes[0].id).toBe(r2Id);
    expect(profileRes.json.recipes.map((r) => r.id)).toEqual(
      sortRecipesDeterministic(profileRes.json.recipes).map((r) => r.id),
    );

    // AC-006.1 / AC-010.1: 1-click usual order from Cafe #2
    const usualOrderRes = await httpRequest<{
      order: {
        id: number;
        cafe_id: number;
        cafe_name: string;
        status: string;
        is_usual_order: boolean;
        recipe_snapshot: { name: string };
      };
      customerOrderCount: number;
    }>(baseUrl, `/api/customers/${sharedCustomerId}/usual-order`, {
      method: "POST",
      jar: baristaJar,
      body: { cafe_id: 2 },
    });
    expect(usualOrderRes.status).toBe(201);
    expect(usualOrderRes.json.order.status).toBe("active");
    expect(usualOrderRes.json.order.cafe_id).toBe(2);
    expect(usualOrderRes.json.order.cafe_name).toContain("Покровка");
    expect(usualOrderRes.json.order.is_usual_order).toBe(true);
    expect(usualOrderRes.json.order.recipe_snapshot.name).toBe("Двойной эспрессо с корицей");
    expect(usualOrderRes.json.customerOrderCount).toBe(1);

    // AC-006.2 / AC-004.2 / AC-010.2: Order specific non-usual recipe r1 at Cafe #1, then mutate r1 and verify snapshot immutability
    const r1OrderRes = await httpRequest<{
      order: { id: number; cafe_id: number; recipe_snapshot: { milk: string } };
      customerOrderCount: number;
    }>(baseUrl, "/api/orders", {
      method: "POST",
      jar: baristaJar,
      body: { customer_id: sharedCustomerId, cafe_id: 1, recipe_id: r1Id },
    });
    expect(r1OrderRes.status).toBe(201);
    expect(r1OrderRes.json.customerOrderCount).toBe(2);
    expect(r1OrderRes.json.order.recipe_snapshot.milk).toBe("oat");

    await httpRequest(baseUrl, `/api/recipes/${r1Id}`, {
      method: "PATCH",
      jar: baristaJar,
      body: { milk: "almond" },
    });

    // AC-010.3: Repeat historical order from Cafe #1 while serving at Cafe #3
    const repeatHistoryRes = await httpRequest<{
      order: { id: number; cafe_id: number; recipe_snapshot: { milk: string } };
      customerOrderCount: number;
    }>(baseUrl, "/api/orders", {
      method: "POST",
      jar: baristaJar,
      body: {
        customer_id: sharedCustomerId,
        cafe_id: 3,
        source_order_id: r1OrderRes.json.order.id,
      },
    });
    expect(repeatHistoryRes.status).toBe(201);
    expect(repeatHistoryRes.json.order.cafe_id).toBe(3);
    expect(repeatHistoryRes.json.order.recipe_snapshot.milk).toBe("oat");
    expect(repeatHistoryRes.json.customerOrderCount).toBe(3);

    // Check cross-cafe order history includes Cafe #3, Cafe #2, and Cafe #1, with preserved "oat" snapshot on r1Order
    const historyRes = await httpRequest<{
      items: Array<{
        id: number;
        cafe_id: number;
        cafe_name: string;
        status: string;
        recipe_snapshot: { milk: string };
      }>;
    }>(baseUrl, `/api/customers/${sharedCustomerId}/orders`, { jar: baristaJar });
    expect(historyRes.status).toBe(200);
    expect(historyRes.json.items).toHaveLength(3);
    expect(historyRes.json.items.some((o) => o.cafe_id === 2)).toBe(true);
    expect(historyRes.json.items.some((o) => o.cafe_id === 1)).toBe(true);
    expect(historyRes.json.items.some((o) => o.cafe_id === 3)).toBe(true);
    expect(historyRes.json.items.find((o) => o.id === r1OrderRes.json.order.id)?.recipe_snapshot.milk).toBe(
      "oat",
    );

    // AC-006.3: Place another order and execute 10s undo within window -> status: cancelled, customerOrderCount decremented
    const extraOrderRes = await httpRequest<{
      order: { id: number; status: string };
      customerOrderCount: number;
    }>(baseUrl, `/api/customers/${sharedCustomerId}/usual-order`, {
      method: "POST",
      jar: baristaJar,
      body: { cafe_id: 2 },
    });
    expect(extraOrderRes.status).toBe(201);
    expect(extraOrderRes.json.customerOrderCount).toBe(4);

    const undoRes = await httpRequest<{
      order: { id: number; status: string; cancelled_at: string | null };
      customerOrderCount: number;
    }>(baseUrl, `/api/orders/${extraOrderRes.json.order.id}/undo`, {
      method: "POST",
      jar: baristaJar,
    });
    expect(undoRes.status).toBe(200);
    expect(undoRes.json.order.status).toBe("cancelled");
    expect(undoRes.json.order.cancelled_at).not.toBeNull();
    expect(undoRes.json.customerOrderCount).toBe(3);

    // Cancelled order is excluded from active history
    const historyAfterUndo = await httpRequest<{
      items: Array<{ id: number; status: string }>;
    }>(baseUrl, `/api/customers/${sharedCustomerId}/orders`, { jar: baristaJar });
    expect(historyAfterUndo.status).toBe(200);
    expect(historyAfterUndo.json.items.map((o) => o.id)).not.toContain(
      extraOrderRes.json.order.id,
    );
    expect(historyAfterUndo.json.items).toHaveLength(3);

    // AC-006.5 / AC-005.3: Unset is_usual -> favorite r2 stays #1 by is_favorite DESC, usual-order returns 409 USUAL_RECIPE_NOT_SET
    const unsetUsualRes = await httpRequest<{
      recipes: Array<{ id: number; is_usual: boolean; is_favorite: boolean; updated_at: string }>;
    }>(baseUrl, `/api/recipes/${r2Id}`, {
      method: "PATCH",
      jar: baristaJar,
      body: { is_usual: false },
    });
    expect(unsetUsualRes.status).toBe(200);
    expect(unsetUsualRes.json.recipes[0].id).toBe(r2Id);
    expect(unsetUsualRes.json.recipes.map((r) => r.id)).toEqual(
      sortRecipesDeterministic(unsetUsualRes.json.recipes).map((r) => r.id),
    );

    const usualFailUnset = await httpRequest<{ error: { code: string } }>(
      baseUrl,
      `/api/customers/${sharedCustomerId}/usual-order`,
      {
        method: "POST",
        jar: baristaJar,
        body: { cafe_id: 2 },
      },
    );
    expect(usualFailUnset.status).toBe(409);
    expect(usualFailUnset.json.error.code).toBe("USUAL_RECIPE_NOT_SET");

    // Delete 3rd recipe, temporarily mark r1 usual then delete r1 -> USUAL_RECIPE_NOT_SET again
    const delR3 = await httpRequest<{ deleted: boolean }>(baseUrl, `/api/recipes/${r3Id}`, {
      method: "DELETE",
      jar: baristaJar,
    });
    expect(delR3.status).toBe(200);
    expect(delR3.json).toEqual({ deleted: true });

    await httpRequest(baseUrl, `/api/recipes/${r1Id}`, {
      method: "PATCH",
      jar: baristaJar,
      body: { is_usual: true },
    });
    const delR1 = await httpRequest<{ deleted: boolean }>(baseUrl, `/api/recipes/${r1Id}`, {
      method: "DELETE",
      jar: baristaJar,
    });
    expect(delR1.status).toBe(200);

    const usualFailDeleted = await httpRequest<{ error: { code: string } }>(
      baseUrl,
      `/api/customers/${sharedCustomerId}/usual-order`,
      {
        method: "POST",
        jar: baristaJar,
        body: { cafe_id: 2 },
      },
    );
    expect(usualFailDeleted.status).toBe(409);
    expect(usualFailDeleted.json.error.code).toBe("USUAL_RECIPE_NOT_SET");

    // Re-mark r2 as usual so Test 3 verifies badges & sorting on /my/:token
    await httpRequest(baseUrl, `/api/recipes/${r2Id}`, {
      method: "PATCH",
      jar: baristaJar,
      body: { is_usual: true },
    });
  });

  it("REQ-006 AC-006.4 rejects undo with 409 UNDO_WINDOW_EXPIRED once 10s window elapses over real TCP HTTP", async () => {
    const clockTmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "cm-e2e-clock-"));
    let currentMs = Date.UTC(2026, 11, 7, 14, 0, 0, 0);
    let clockServer: ServerType | undefined;
    let clockDb: DatabaseSync | undefined;

    try {
      const started = await startRealHttpServer({
        dbPath: path.join(clockTmpDir, "clock.db"),
        nowMs: () => currentMs,
      });
      clockServer = started.server;
      clockDb = started.db;
      const clockUrl = started.baseUrl;

      const jar = new RealCookieJar();
      await httpRequest(clockUrl, "/api/auth/login", {
        method: "POST",
        jar,
        body: { role: "barista", pin: "1234" },
      });

      const cust = await httpRequest<{ customer: { id: number } }>(clockUrl, "/api/customers", {
        method: "POST",
        jar,
        body: {
          name: "Таймер Гость",
          phone: "+79994443322",
          consent_accepted: true,
          cafe_id: 1,
        },
      });
      await httpRequest(clockUrl, `/api/customers/${cust.json.customer.id}/recipes`, {
        method: "POST",
        jar,
        body: {
          name: "Латте",
          base: "latte",
          volume: "300 ml",
          milk: "regular",
          shots: 1,
          sugar: "none",
          temperature: "standard",
          is_usual: true,
        },
      });

      const orderRes = await httpRequest<{ order: { id: number } }>(
        clockUrl,
        `/api/customers/${cust.json.customer.id}/usual-order`,
        {
          method: "POST",
          jar,
          body: { cafe_id: 1 },
        },
      );
      expect(orderRes.status).toBe(201);

      currentMs += 10_001;

      const expiredUndoRes = await httpRequest<{ error: { code: string } }>(
        clockUrl,
        `/api/orders/${orderRes.json.order.id}/undo`,
        {
          method: "POST",
          jar,
        },
      );
      expect(expiredUndoRes.status).toBe(409);
      expect(expiredUndoRes.json.error.code).toBe("UNDO_WINDOW_EXPIRED");
    } finally {
      await stopRealHttpServer(clockServer, clockDb);
      fs.rmSync(clockTmpDir, { recursive: true, force: true });
    }
  });

  it("REQ-007 NFR-003 AC-007.1 AC-007.2 AC-007.3 AC-007.4 serves QR SVG, read-only public share JSON/HTML without PII leaks, rejects POST with 405, and rotates token", async () => {
    const baristaJar = new RealCookieJar();
    const login = await httpRequest(baseUrl, "/api/auth/login", {
      method: "POST",
      jar: baristaJar,
      body: { role: "barista", pin: "1234" },
    });
    expect(login.status).toBe(200);

    // Add a regular second recipe so public view verifies deterministic multi-recipe sorting
    const secondPublicRecipe = await httpRequest(baseUrl, `/api/customers/${sharedCustomerId}/recipes`, {
      method: "POST",
      jar: baristaJar,
      body: {
        name: "Утренний американо",
        base: "americano",
        volume: "200 ml",
        milk: "none",
        shots: 1,
        sugar: "none",
        temperature: "standard",
        is_favorite: false,
        is_usual: false,
      },
    });
    expect(secondPublicRecipe.status).toBe(201);

    // Fetch GET /api/customers/:id/qr.svg -> valid SVG (image/svg+xml)
    const qrRes = await httpRequest(baseUrl, `/api/customers/${sharedCustomerId}/qr.svg`, {
      jar: baristaJar,
    });
    expect(qrRes.status).toBe(200);
    expect(qrRes.headers.get("content-type")).toContain("image/svg+xml");
    expect(qrRes.headers.get("cache-control")).toContain("no-store");
    expect(qrRes.text).toContain("<svg");
    expect(qrRes.text).toContain("</svg>");

    // Fetch GET /api/public/share/:token (unauthenticated) -> strict allowlist, zero PII or IDs
    const publicJsonRes = await httpRequest<{
      customer_name: string;
      recipes: Array<Record<string, unknown>>;
    }>(baseUrl, `/api/public/share/${sharedShareToken}`);
    expect(publicJsonRes.status).toBe(200);
    expect(Object.keys(publicJsonRes.json).sort()).toEqual(["customer_name", "recipes"]);
    expect(publicJsonRes.json.customer_name).toBe("Алёна Смирнова");
    expect(publicJsonRes.json.recipes).toHaveLength(2);
    expect(publicJsonRes.json.recipes.map((r) => r.name)).toEqual([
      "Двойной эспрессо с корицей",
      "Утренний американо",
    ]);

    for (const recipe of publicJsonRes.json.recipes) {
      expect(recipe.id).toBeUndefined();
      expect(recipe.customer_id).toBeUndefined();
      expect(recipe.updated_at).toBeUndefined();
      expect(recipe.created_at).toBeUndefined();
    }
    expect(publicJsonRes.text).not.toContain("+79991234567");
    expect(publicJsonRes.text).not.toContain("9991234567");
    expect(publicJsonRes.text).not.toContain("у окна");
    expect(publicJsonRes.text).not.toContain('"orders"');
    expect(publicJsonRes.text).not.toContain(sharedShareToken);

    // Fetch GET /my/:token (HTML 200) -> guest name + recipes present, ZERO phone/notes/orders/id
    const publicHtmlRes = await httpRequest(baseUrl, `/my/${sharedShareToken}`);
    expect(publicHtmlRes.status).toBe(200);
    expect(publicHtmlRes.headers.get("content-type")).toContain("text/html");
    expect(publicHtmlRes.text).toContain("Алёна Смирнова");
    expect(publicHtmlRes.text).toContain("Двойной эспрессо с корицей");
    expect(publicHtmlRes.text).toContain("Утренний американо");
    expect(publicHtmlRes.text.indexOf("Двойной эспрессо с корицей")).toBeLessThan(
      publicHtmlRes.text.indexOf("Утренний американо"),
    );
    expect(publicHtmlRes.text).toContain('data-readonly="true"');
    expect(publicHtmlRes.text).not.toContain("+79991234567");
    expect(publicHtmlRes.text).not.toContain("9991234567");
    expect(publicHtmlRes.text).not.toContain("у окна");
    expect(publicHtmlRes.text).not.toContain("Кофейня №2");
    expect(publicHtmlRes.text).not.toContain("<form");
    expect(publicHtmlRes.text).not.toContain("<input");

    // Attempt mutating methods (POST, PUT, PATCH, DELETE) on /api/public/share/:token and /my/:token -> 405
    for (const method of ["POST", "PUT", "PATCH", "DELETE"] as const) {
      const apiMut = await httpRequest(baseUrl, `/api/public/share/${sharedShareToken}`, {
        method,
        body: { name: "Injected" },
      });
      expect(apiMut.status, `${method} /api/public/share/:token must return 405`).toBe(405);

      const htmlMut = await httpRequest(baseUrl, `/my/${sharedShareToken}`, {
        method,
        body: { name: "Injected" },
      });
      expect(htmlMut.status, `${method} /my/:token must return 405`).toBe(405);
    }

    // Unknown/XSS-shaped token returns 404 without reflecting script tag
    const unknownPublic = await httpRequest(baseUrl, "/my/missing-token-%3Cscript%3E");
    expect(unknownPublic.status).toBe(404);
    expect(unknownPublic.text).not.toContain("<script>");

    // Rotate share token -> old token immediately 404, new token returns 200
    const rotateRes = await httpRequest<{
      customer_id: number;
      share_token: string;
      share_url: string;
    }>(baseUrl, `/api/customers/${sharedCustomerId}/rotate-share-token`, {
      method: "POST",
      jar: baristaJar,
    });
    expect(rotateRes.status).toBe(200);
    expect(rotateRes.json.customer_id).toBe(sharedCustomerId);
    expect(rotateRes.json.share_token).not.toBe(sharedShareToken);
    expect(rotateRes.json.share_token.length).toBeGreaterThanOrEqual(22);
    rotatedShareToken = rotateRes.json.share_token;

    expect((await httpRequest(baseUrl, `/api/public/share/${sharedShareToken}`)).status).toBe(404);
    expect((await httpRequest(baseUrl, `/my/${sharedShareToken}`)).status).toBe(404);

    expect((await httpRequest(baseUrl, `/api/public/share/${rotatedShareToken}`)).status).toBe(200);
    expect((await httpRequest(baseUrl, `/my/${rotatedShareToken}`)).status).toBe(200);
  });

  it("REQ-003 REQ-008 NFR-003 AC-003.2 AC-003.4 AC-008.1 AC-008.2 enforces PD consent, executes Admin hybrid erasure, strips order PII, frees phone, and leaves zero PII in logs", async () => {
    const baristaJar = new RealCookieJar();
    await httpRequest(baseUrl, "/api/auth/login", {
      method: "POST",
      jar: baristaJar,
      body: { role: "barista", pin: "1234" },
    });

    const adminJar = new RealCookieJar();
    await httpRequest(baseUrl, "/api/auth/login", {
      method: "POST",
      jar: adminJar,
      body: { role: "admin", pin: "9999" },
    });

    // Attempt registration without consent_accepted: true -> 400 CONSENT_REQUIRED
    const noConsentRes = await httpRequest<{ error: { code: string } }>(
      baseUrl,
      "/api/customers",
      {
        method: "POST",
        jar: baristaJar,
        body: {
          name: "Без Согласия",
          phone: "+79997778899",
          consent_accepted: false,
          cafe_id: 1,
        },
      },
    );
    expect(noConsentRes.status).toBe(400);
    expect(noConsentRes.json.error.code).toBe("CONSENT_REQUIRED");

    // Admin executes DELETE /api/customers/:id?cafe_id=2 -> 200 { auditLog }
    const eraseRes = await httpRequest<{
      auditLog: {
        id: number;
        event: string;
        actor_role: string;
        cafe_id: number | null;
        subject_hash: string;
        erased_at_utc: string;
      };
    }>(baseUrl, `/api/customers/${sharedCustomerId}?cafe_id=2`, {
      method: "DELETE",
      jar: adminJar,
    });
    expect(eraseRes.status).toBe(200);
    expect(eraseRes.json.auditLog.event).toBe("CLIENT_ERASURE");
    expect(eraseRes.json.auditLog.actor_role).toBe("admin");
    expect(eraseRes.json.auditLog.cafe_id).toBe(2);
    expect(eraseRes.json.auditLog.subject_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(eraseRes.json.auditLog.erased_at_utc).toBeTruthy();

    // Customer, recipes, and share link are gone (404 / empty search)
    expect(
      (await httpRequest(baseUrl, `/api/customers/${sharedCustomerId}`, { jar: baristaJar })).status,
    ).toBe(404);
    expect((await httpRequest(baseUrl, `/api/public/share/${rotatedShareToken}`)).status).toBe(404);
    expect((await httpRequest(baseUrl, `/my/${rotatedShareToken}`)).status).toBe(404);

    const searchAfterErase = await httpRequest<{ items: unknown[] }>(
      baseUrl,
      "/api/customers?q=4567",
      { jar: baristaJar },
    );
    expect(searchAfterErase.status).toBe(200);
    expect(searchAfterErase.json.items).toEqual([]);

    // Verify directly in disk SQLite DB: recipes gone, active orders anonymized without PII
    const remainingRecipes = (
      db.prepare("SELECT COUNT(*) AS cnt FROM recipes WHERE customer_id = ?").get(sharedCustomerId) as {
        cnt: number;
      }
    ).cnt;
    expect(remainingRecipes).toBe(0);

    const anonymizedOrders = db
      .prepare("SELECT customer_id, recipe_id, recipe_snapshot_json FROM orders WHERE status = 'active'")
      .all() as Array<{
      customer_id: number | null;
      recipe_id: number | null;
      recipe_snapshot_json: string;
    }>;
    expect(anonymizedOrders.length).toBeGreaterThanOrEqual(2);
    for (const row of anonymizedOrders) {
      expect(row.customer_id).toBeNull();
      expect(row.recipe_id).toBeNull();
      expect(row.recipe_snapshot_json).not.toContain("Двойной эспрессо");
      expect(row.recipe_snapshot_json).not.toContain("щепотка корицы");
      expect(row.recipe_snapshot_json).not.toContain("Алёна");
    }

    // Verify GET /api/admin/audit-logs & GET /api/admin/consent-logs contain zero leftover PII
    const auditLogsRes = await httpRequest<{
      items: Array<{ event: string; subject_hash: string }>;
    }>(baseUrl, "/api/admin/audit-logs", { jar: adminJar });
    expect(auditLogsRes.status).toBe(200);
    expect(auditLogsRes.json.items.some((a) => a.event === "CLIENT_ERASURE")).toBe(true);
    expect(
      auditLogsRes.json.items.some((a) => a.subject_hash === eraseRes.json.auditLog.subject_hash),
    ).toBe(true);

    const consentLogsRes = await httpRequest<{
      items: Array<{ customer_id: number | null; cafe_id: number }>;
    }>(baseUrl, "/api/admin/consent-logs", { jar: adminJar });
    expect(consentLogsRes.status).toBe(200);
    expect(consentLogsRes.json.items.length).toBeGreaterThanOrEqual(1);
    expect(consentLogsRes.json.items.every((c) => c.customer_id === null)).toBe(true);

    const combinedLogsPayload = `${auditLogsRes.text}\n${consentLogsRes.text}`;
    for (const pii of [
      "Алёна Смирнова",
      "+79991234567",
      "9991234567",
      "у окна",
      sharedShareToken,
      rotatedShareToken,
    ]) {
      expect(combinedLogsPayload).not.toContain(pii);
    }

    // AC-003.4: Original phone freed for re-registration -> 201
    const reregRes = await httpRequest<{
      customer: { id: number; phone_normalized: string; share_token: string };
    }>(baseUrl, "/api/customers", {
      method: "POST",
      jar: baristaJar,
      body: {
        name: "Новый Гость На Тот Же Номер",
        phone: "8 (999) 123-45-67",
        consent_accepted: true,
        cafe_id: 3,
      },
    });
    expect(reregRes.status).toBe(201);
    expect(reregRes.json.customer.id).not.toBe(sharedCustomerId);
    expect(reregRes.json.customer.phone_normalized).toBe("+79991234567");
    expect(reregRes.json.customer.share_token).not.toBe(rotatedShareToken);
  });

  it("REQ-001 NFR-004 serves GET /api/health and static frontend assets over real TCP HTTP", async () => {
    const healthRes = await httpRequest<{ ok: boolean; db: string; cafes: number }>(
      baseUrl,
      "/api/health",
    );
    expect(healthRes.status).toBe(200);
    expect(healthRes.json).toEqual({ ok: true, db: "connected", cafes: 3 });

    const rootRes = await httpRequest(baseUrl, "/");
    expect(rootRes.status).toBe(200);
    expect(rootRes.headers.get("content-type")).toContain("text/html");
    expect(rootRes.text.length).toBeGreaterThan(100);
    expect(rootRes.text).toContain("Coffee Memory");

    const cssRes = await httpRequest(baseUrl, "/styles.css");
    expect(cssRes.status).toBe(200);
    expect(cssRes.headers.get("content-type")).toContain("text/css");
    expect(cssRes.text.length).toBeGreaterThan(100);
    expect(cssRes.text).toContain("44px");

    const appJsRes = await httpRequest(baseUrl, "/app.js");
    expect(appJsRes.status).toBe(200);
    expect(appJsRes.headers.get("content-type")).toContain("application/javascript");
    expect(appJsRes.text.length).toBeGreaterThan(100);
    expect(appJsRes.text).toContain("bootTabletApp");

    const myJsRes = await httpRequest(baseUrl, "/my.js");
    expect(myJsRes.status).toBe(200);
    expect(myJsRes.headers.get("content-type")).toContain("application/javascript");
    expect(myJsRes.text.length).toBeGreaterThan(100);
    expect(myJsRes.text).toContain("bootCustomerView");

    const myHtmlRes = await httpRequest(baseUrl, "/my");
    expect(myHtmlRes.status).toBe(200);
    expect(myHtmlRes.headers.get("content-type")).toContain("text/html");
    expect(myHtmlRes.text.length).toBeGreaterThan(50);
  });
});
