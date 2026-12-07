import { afterEach, describe, expect, it } from "vitest";
import { loadEnv, type EnvConfig } from "../../src/config/env.js";
import { openDatabase } from "../../src/db/connection.js";
import { applySchema } from "../../src/db/schema.js";
import { seedDatabase } from "../../src/db/seed.js";
import { createApp } from "../../src/app.js";

interface TestContext {
  app: ReturnType<typeof createApp>;
  db: ReturnType<typeof openDatabase>;
  env: EnvConfig;
  nowMs: () => number;
  setNowMs: (ms: number) => void;
}

const openDbs: Array<ReturnType<typeof openDatabase>> = [];

function createTestContext(initialNowMs = Date.UTC(2026, 11, 7, 10, 0, 0, 0)): TestContext {
  let currentNowMs = initialNowMs;
  const db = openDatabase(":memory:");
  openDbs.push(db);
  applySchema(db);
  seedDatabase(db, {
    baristaPin: "1234",
    adminPin: "9999",
    sessionSecret: "test-session-secret-0123456789abcdef",
    auditSalt: "test-audit-salt-0123456789abcdef",
    nowIso: new Date(currentNowMs).toISOString(),
  });
  const env = loadEnv({
    BARISTA_PIN: "1234",
    ADMIN_PIN: "9999",
    SESSION_SECRET: "test-session-secret-0123456789abcdef",
    AUDIT_SALT: "test-audit-salt-0123456789abcdef",
    COOKIE_MAX_AGE_SEC: "43200",
  });
  const app = createApp({
    db,
    env,
    nowMs: () => currentNowMs,
  });
  return {
    app,
    db,
    env,
    nowMs: () => currentNowMs,
    setNowMs: (ms: number) => {
      currentNowMs = ms;
    },
  };
}

function extractSessionCookie(res: Response): string {
  const setCookie = res.headers.get("set-cookie");
  if (!setCookie) {
    throw new Error("Missing Set-Cookie header");
  }
  const match = setCookie.match(/cm_session=([^;]+)/);
  if (!match) {
    throw new Error(`cm_session cookie not found in Set-Cookie: ${setCookie}`);
  }
  return `cm_session=${match[1]}`;
}

async function loginAs(
  app: ReturnType<typeof createApp>,
  pin: string,
): Promise<{ cookie: string; setCookieHeader: string; body: { role: string; expiresAt: string } }> {
  const res = await app.request("/api/auth/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ pin }),
  });
  expect(res.status).toBe(200);
  const setCookieHeader = res.headers.get("set-cookie") ?? "";
  const cookie = extractSessionCookie(res);
  const body = (await res.json()) as { role: string; expiresAt: string };
  return { cookie, setCookieHeader, body };
}

afterEach(() => {
  while (openDbs.length > 0) {
    openDbs.pop()!.close();
  }
});

describe("REQ-001 / REQ-002 / REQ-003 / REQ-007 / REQ-008 / REQ-009 Auth, Cafes, Customers, QR & PD Erasure API", () => {
  it("REQ-009 AC-009.1 NFR-003 rejects unauthenticated requests and raw x-role header with 401, verifies signed HttpOnly cookie <= 12h, and supports logout", async () => {
    const { app, setNowMs, nowMs } = createTestContext();

    // Unauthenticated /api/auth/me returns 401 UNAUTHORIZED
    const meAnon = await app.request("/api/auth/me");
    expect(meAnon.status).toBe(401);
    expect(((await meAnon.json()) as { error: { code: string } }).error.code).toBe("UNAUTHORIZED");

    // Raw x-role header without valid cookie MUST be ignored -> 401 on /api/auth/me and all protected routes
    const meSpoof = await app.request("/api/auth/me", {
      headers: { "x-role": "admin" },
    });
    expect(meSpoof.status).toBe(401);
    expect(((await meSpoof.json()) as { error: { code: string } }).error.code).toBe("UNAUTHORIZED");

    for (const [method, path] of [
      ["GET", "/api/cafes"],
      ["PATCH", "/api/cafes/1"],
      ["GET", "/api/customers?q=анна"],
      ["POST", "/api/customers"],
      ["DELETE", "/api/customers/1"],
      ["POST", "/api/admin/barista-pin"],
      ["GET", "/api/admin/consent-logs"],
      ["GET", "/api/admin/audit-logs"],
    ] as const) {
      const res = await app.request(path, {
        method,
        headers: { "x-role": "admin", "content-type": "application/json" },
        body: method === "GET" || method === "DELETE" ? undefined : "{}",
      });
      expect(res.status, `${method} ${path} should reject raw x-role`).toBe(401);
      const errJson = (await res.json()) as { error: { code: string } };
      expect(errJson.error.code).toBe("UNAUTHORIZED");
    }

    // Invalid PIN returns 401; missing PIN returns 400
    const badLogin = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ pin: "0000" }),
    });
    expect(badLogin.status).toBe(401);
    expect(((await badLogin.json()) as { error: { code: string } }).error.code).toBe(
      "INVALID_CREDENTIALS",
    );

    const emptyLogin = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({}),
    });
    expect(emptyLogin.status).toBe(400);

    // Malformed / non-object JSON returns 400 VALIDATION_ERROR cleanly
    const malformedJson = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: "{bad-json",
    });
    expect(malformedJson.status).toBe(400);

    const arrayJson = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: "[]",
    });
    expect(arrayJson.status).toBe(400);

    // Role-hinted login validation (invalid role -> 400, role/PIN mismatch -> 401, valid role+PIN -> 200)
    const badRoleLogin = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ role: "owner", pin: "9999" }),
    });
    expect(badRoleLogin.status).toBe(400);

    const roleMismatchLogin = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ role: "admin", pin: "1234" }),
    });
    expect(roleMismatchLogin.status).toBe(401);

    const explicitRoleLogin = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ role: "admin", pin: "9999" }),
    });
    expect(explicitRoleLogin.status).toBe(200);
    expect(((await explicitRoleLogin.json()) as { role: string }).role).toBe("admin");

    // Valid Barista login sets HttpOnly, SameSite=Lax, Path=/, Max-Age <= 43200 cookie
    const login = await loginAs(app, "1234");
    expect(login.body.role).toBe("barista");
    expect(Date.parse(login.body.expiresAt)).toBe(nowMs() + 43200 * 1000);
    expect(login.setCookieHeader).toContain("HttpOnly");
    expect(login.setCookieHeader).toContain("SameSite=Lax");
    expect(login.setCookieHeader).toContain("Path=/");
    const maxAgeMatch = login.setCookieHeader.match(/Max-Age=(\d+)/i);
    expect(maxAgeMatch).not.toBeNull();
    expect(Number(maxAgeMatch![1])).toBeLessThanOrEqual(43200);

    // Authenticated /api/auth/me
    const meAuth = await app.request("/api/auth/me", {
      headers: { cookie: login.cookie },
    });
    expect(meAuth.status).toBe(200);
    expect(await meAuth.json()).toEqual({ authenticated: true, role: "barista" });

    // Tampered cookie -> 401
    const tamperedRes = await app.request("/api/cafes", {
      headers: { cookie: `${login.cookie}tamper` },
    });
    expect(tamperedRes.status).toBe(401);

    // Expired cookie (> 12h) -> 401
    setNowMs(nowMs() + 43200 * 1000);
    const expiredRes = await app.request("/api/cafes", {
      headers: { cookie: login.cookie },
    });
    expect(expiredRes.status).toBe(401);

    // Logout clears cookie and returns { ok: true }; subsequent /api/auth/me returns 401
    const logoutRes = await app.request("/api/auth/logout", {
      method: "POST",
      headers: { cookie: login.cookie },
    });
    expect(logoutRes.status).toBe(200);
    expect(await logoutRes.json()).toEqual({ ok: true });
    expect(logoutRes.headers.get("set-cookie")).toContain("cm_session=");

    const meAfterLogout = await app.request("/api/auth/me");
    expect(meAfterLogout.status).toBe(401);
  });

  it("REQ-001 REQ-009 AC-009.2 AC-009.3 AC-009.4 enforces Barista vs Admin RBAC, updates cafe metadata, and rotates Barista PIN", async () => {
    const { app } = createTestContext();
    const barista = await loginAs(app, "1234");
    const admin = await loginAs(app, "9999");

    // Barista can list cafes
    const cafesRes = await app.request("/api/cafes", {
      headers: { cookie: barista.cookie },
    });
    expect(cafesRes.status).toBe(200);
    const cafesBody = (await cafesRes.json()) as { cafes: Array<{ id: number; name: string }> };
    expect(cafesBody.cafes).toHaveLength(3);

    // Barista receives 403 on all Admin-only endpoints (AC-009.2)
    for (const [method, path, body] of [
      ["PATCH", "/api/cafes/1", { name: "Blocked" }],
      ["POST", "/api/admin/barista-pin", { pin: "5678" }],
      ["GET", "/api/admin/consent-logs", undefined],
      ["GET", "/api/admin/audit-logs", undefined],
    ] as const) {
      const res = await app.request(path, {
        method,
        headers: {
          cookie: barista.cookie,
          ...(body ? { "content-type": "application/json" } : {}),
        },
        body: body ? JSON.stringify(body) : undefined,
      });
      expect(res.status, `Barista ${method} ${path} should be 403`).toBe(403);
    }

    // Admin edits cafe metadata (AC-009.3)
    const patchCafe = await app.request("/api/cafes/2", {
      method: "PATCH",
      headers: { cookie: admin.cookie, "content-type": "application/json" },
      body: JSON.stringify({ name: "Кофейня №2 — Покровка Lite", address: "ул. Покровка, 29" }),
    });
    expect(patchCafe.status).toBe(200);
    const patchedBody = (await patchCafe.json()) as { cafe: { id: number; name: string; address: string } };
    expect(patchedBody.cafe.name).toBe("Кофейня №2 — Покровка Lite");
    expect(patchedBody.cafe.address).toBe("ул. Покровка, 29");

    // Unknown cafe -> 404, invalid ID -> 400, adding/deleting cafes -> 405
    expect(
      (
        await app.request("/api/cafes/99", {
          method: "PATCH",
          headers: { cookie: admin.cookie, "content-type": "application/json" },
          body: JSON.stringify({ name: "Missing" }),
        })
      ).status,
    ).toBe(404);
    expect(
      (
        await app.request("/api/cafes/abc", {
          method: "PATCH",
          headers: { cookie: admin.cookie, "content-type": "application/json" },
          body: JSON.stringify({ name: "Bad" }),
        })
      ).status,
    ).toBe(400);
    expect(
      (
        await app.request("/api/cafes", {
          method: "POST",
          headers: { cookie: admin.cookie, "content-type": "application/json" },
          body: JSON.stringify({ name: "4th Cafe" }),
        })
      ).status,
    ).toBe(405);
    expect(
      (
        await app.request("/api/cafes/1", {
          method: "DELETE",
          headers: { cookie: admin.cookie },
        })
      ).status,
    ).toBe(405);

    // Admin rotates Barista PIN (AC-009.4)
    const badPinRotate = await app.request("/api/admin/barista-pin", {
      method: "POST",
      headers: { cookie: admin.cookie, "content-type": "application/json" },
      body: JSON.stringify({ pin: "12a" }),
    });
    expect(badPinRotate.status).toBe(400);

    const rotateRes = await app.request("/api/admin/barista-pin", {
      method: "POST",
      headers: { cookie: admin.cookie, "content-type": "application/json" },
      body: JSON.stringify({ pin: "5678" }),
    });
    expect(rotateRes.status).toBe(200);
    expect(await rotateRes.json()).toEqual({ ok: true });

    // Old PIN rejected, new PIN accepted
    const oldPinLogin = await app.request("/api/auth/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ pin: "1234" }),
    });
    expect(oldPinLogin.status).toBe(401);

    const newPinLogin = await loginAs(app, "5678");
    expect(newPinLogin.body.role).toBe("barista");
  });

  it("REQ-001 REQ-002 REQ-003 REQ-007 AC-001.2 AC-001.3 AC-002.1..AC-002.3 AC-003.1..AC-003.3 AC-007.4 registers, searches, updates, rotates token, and generates SVG QR", async () => {
    const { app } = createTestContext();
    const barista = await loginAs(app, "1234");

    // AC-001.3 / AC-003.2: invalid cafe_id, phone, or missing consent -> 400
    const missingConsent = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Анна",
        phone: "8 (999) 123-45-67",
        consent_accepted: false,
        cafe_id: 1,
      }),
    });
    expect(missingConsent.status).toBe(400);
    expect(((await missingConsent.json()) as { error: { code: string } }).error.code).toBe(
      "CONSENT_REQUIRED",
    );

    const badCafe = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Анна",
        phone: "8 (999) 123-45-67",
        consent_accepted: true,
        cafe_id: 99,
      }),
    });
    expect(badCafe.status).toBe(400);
    expect(((await badCafe.json()) as { error: { code: string } }).error.code).toBe(
      "INVALID_CAFE_ID",
    );

    const badPhone = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Анна",
        phone: "12345",
        consent_accepted: true,
        cafe_id: 1,
      }),
    });
    expect(badPhone.status).toBe(400);
    expect(((await badPhone.json()) as { error: { code: string } }).error.code).toBe(
      "INVALID_PHONE",
    );

    // AC-003.1: create customer with consent
    const createRes = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Алёна Смирнова",
        phone: "8 (999) 123-45-67",
        notes: "Без сахара",
        consent_accepted: true,
        consent_version: "v1.0-152fz",
        cafe_id: 1,
      }),
    });
    expect(createRes.status).toBe(201);
    const created = (await createRes.json()) as {
      customer: { id: number; name: string; phone_normalized: string; share_token: string };
      consentLog: { customer_id: number; cafe_id: number; actor_role: string; accepted: boolean };
    };
    expect(created.customer.phone_normalized).toBe("+79991234567");
    expect(created.customer.share_token.length).toBeGreaterThanOrEqual(22);
    expect(created.consentLog.cafe_id).toBe(1);
    expect(created.consentLog.actor_role).toBe("barista");
    expect(created.consentLog.accepted).toBe(true);

    // AC-003.3: duplicate phone -> 409 DUPLICATE_PHONE with existing customer details
    const dupRes = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Дубль",
        phone: "9991234567",
        consent_accepted: true,
        cafe_id: 2,
      }),
    });
    expect(dupRes.status).toBe(409);
    const dupBody = (await dupRes.json()) as {
      error: { code: string; details: { existing_customer_id: number; existing_customer_name: string } };
    };
    expect(dupBody.error.code).toBe("DUPLICATE_PHONE");
    expect(dupBody.error.details.existing_customer_id).toBe(created.customer.id);
    expect(dupBody.error.details.existing_customer_name).toBe("Алёна Смирнова");

    // AC-002.1..AC-002.3: add usual_recipe + international guest, then test formatted/E.164/4-digit/Cyrillic search
    const usualRecipeRes = await app.request(`/api/customers/${created.customer.id}/recipes`, {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Капучино на овсяном",
        base: "cappuccino",
        volume: "300 ml",
        milk: "oat",
        shots: 2,
        sugar: "none",
        temperature: "standard",
        is_usual: true,
      }),
    });
    expect(usualRecipeRes.status).toBe(201);

    const intlCreate = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "John British",
        phone: "+447911123456",
        consent_accepted: true,
        cafe_id: 2,
      }),
    });
    expect(intlCreate.status).toBe(201);
    const intlCreated = (await intlCreate.json()) as { customer: { id: number } };

    const searchLast4 = await app.request("/api/customers?q=4567", {
      headers: { cookie: barista.cookie },
    });
    expect(searchLast4.status).toBe(200);
    const searchLast4Body = (await searchLast4.json()) as {
      items: Array<{
        id: number;
        phone_normalized: string;
        usual_recipe: { name: string; is_usual: boolean } | null;
      }>;
      query: string;
      elapsedMs: number;
    };
    expect(searchLast4Body.query).toBe("4567");
    expect(typeof searchLast4Body.elapsedMs).toBe("number");
    expect(searchLast4Body.elapsedMs).toBeLessThan(150);
    const matchedCreated = searchLast4Body.items.find((c) => c.id === created.customer.id);
    expect(matchedCreated).toBeDefined();
    expect(matchedCreated?.usual_recipe?.name).toBe("Капучино на овсяном");
    expect(matchedCreated?.usual_recipe?.is_usual).toBe(true);

    // AC-002.2: formatted phone, 11-digit 7..., 10-digit 9..., and strict E.164 over HTTP
    for (const phoneQuery of [
      "8 (999) 123-45-67",
      "79991234567",
      "9991234567",
    ]) {
      const qRes = await app.request(`/api/customers?q=${encodeURIComponent(phoneQuery)}`, {
        headers: { cookie: barista.cookie },
      });
      expect(qRes.status).toBe(200);
      const qBody = (await qRes.json()) as { items: Array<{ id: number }> };
      expect(qBody.items.map((c) => c.id)).toEqual([created.customer.id]);
    }

    const intlSearch = await app.request(`/api/customers?q=${encodeURIComponent("+447911123456")}`, {
      headers: { cookie: barista.cookie },
    });
    expect(intlSearch.status).toBe(200);
    expect(((await intlSearch.json()) as { items: Array<{ id: number }> }).items.map((c) => c.id)).toEqual([
      intlCreated.customer.id,
    ]);

    const searchName = await app.request(`/api/customers?q=${encodeURIComponent("алена")}`, {
      headers: { cookie: barista.cookie },
    });
    expect(searchName.status).toBe(200);
    expect(((await searchName.json()) as { items: Array<{ id: number }> }).items).toHaveLength(1);

    const searchMiss = await app.request(`/api/customers?q=${encodeURIComponent("НетТакого")}`, {
      headers: { cookie: barista.cookie },
    });
    expect(searchMiss.status).toBe(200);
    expect(((await searchMiss.json()) as { items: unknown[] }).items).toEqual([]);

    // AC-001.2: GET /api/customers/:id returns unified profile, recipes, recentOrders; 404 if missing
    const profileRes = await app.request(`/api/customers/${created.customer.id}`, {
      headers: { cookie: barista.cookie },
    });
    expect(profileRes.status).toBe(200);
    const profileBody = (await profileRes.json()) as {
      customer: { id: number; order_count: number };
      recipes: unknown[];
      recentOrders: unknown[];
    };
    expect(profileBody.customer.id).toBe(created.customer.id);
    expect(profileBody.customer.order_count).toBe(0);
    expect(profileBody.recipes).toHaveLength(1);
    expect(profileBody.recentOrders).toEqual([]);

    expect(
      (await app.request("/api/customers/99999", { headers: { cookie: barista.cookie } })).status,
    ).toBe(404);
    expect(
      (await app.request("/api/customers/abc", { headers: { cookie: barista.cookie } })).status,
    ).toBe(400);
    expect(
      (await app.request("/api/customers/99999/qr.svg", { headers: { cookie: barista.cookie } })).status,
    ).toBe(404);
    expect(
      (
        await app.request("/api/customers", {
          method: "POST",
          headers: { cookie: barista.cookie, "content-type": "application/json" },
          body: "",
        })
      ).status,
    ).toBe(400);

    // PATCH /api/customers/:id
    const patchCust = await app.request(`/api/customers/${created.customer.id}`, {
      method: "PATCH",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({ notes: "Обновлённая заметка" }),
    });
    expect(patchCust.status).toBe(200);
    expect(((await patchCust.json()) as { customer: { notes: string } }).customer.notes).toBe(
      "Обновлённая заметка",
    );

    // GET /api/customers/:id/qr.svg generates SVG QR and ignores unsafe x-forwarded-proto values
    const qrRes = await app.request(`/api/customers/${created.customer.id}/qr.svg`, {
      headers: {
        cookie: barista.cookie,
        host: "tablet.coffee.local",
        "x-forwarded-proto": "javascript",
      },
    });
    expect(qrRes.status).toBe(200);
    expect(qrRes.headers.get("content-type")).toBe("image/svg+xml; charset=utf-8");
    const svgText = await qrRes.text();
    expect(svgText).toContain("<svg");

    // 404 on unknown customer rotate-share-token
    expect(
      (
        await app.request("/api/customers/99999/rotate-share-token", {
          method: "POST",
          headers: { cookie: barista.cookie },
        })
      ).status,
    ).toBe(404);

    // AC-007.4: rotate share token -> old token invalidated
    const oldToken = created.customer.share_token;
    const rotateTokenRes = await app.request(
      `/api/customers/${created.customer.id}/rotate-share-token`,
      {
        method: "POST",
        headers: { cookie: barista.cookie },
      },
    );
    expect(rotateTokenRes.status).toBe(200);
    const rotated = (await rotateTokenRes.json()) as {
      customer_id: number;
      share_token: string;
      share_url: string;
      updated_at: string;
    };
    expect(rotated.customer_id).toBe(created.customer.id);
    expect(rotated.share_token).not.toBe(oldToken);
    expect(rotated.share_token.length).toBeGreaterThanOrEqual(22);
    expect(rotated.share_url).toBe(`/my/${rotated.share_token}`);

    expect((await app.request(`/api/public/share/${oldToken}`)).status).toBe(404);
    expect((await app.request(`/api/public/share/${rotated.share_token}`)).status).toBe(200);
  });

  it("REQ-008 REQ-003 REQ-009 AC-008.1 AC-008.2 AC-008.3 AC-003.4 performs hybrid PD erasure by Admin, rejects Barista with 403, writes Audit Log, and frees phone", async () => {
    const { app, db } = createTestContext();
    const barista = await loginAs(app, "1234");
    const admin = await loginAs(app, "9999");

    const createRes = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Ольга Петрова",
        phone: "+79995556677",
        notes: "Секретная заметка",
        consent_accepted: true,
        cafe_id: 1,
      }),
    });
    const { customer } = (await createRes.json()) as {
      customer: { id: number; share_token: string };
    };

    // Add recipe & order with PII in snapshot
    const recRes = await app.request(`/api/customers/${customer.id}/recipes`, {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Именной Раф Ольги",
        base: "raf",
        volume: "300 ml",
        milk: "regular",
        shots: 2,
        syrup: "caramel",
        sugar: "1_spoon",
        temperature: "warm",
        toppings: "cinnamon",
        custom_notes: "аллергия на фундук",
        is_usual: true,
      }),
    });
    expect(recRes.status).toBe(201);

    const ordRes = await app.request(`/api/customers/${customer.id}/usual-order`, {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({ cafe_id: 2 }),
    });
    expect(ordRes.status).toBe(201);
    const { order } = (await ordRes.json()) as { order: { id: number } };

    // AC-008.3: Barista cannot erase customer -> 403
    const baristaErase = await app.request(`/api/customers/${customer.id}`, {
      method: "DELETE",
      headers: { cookie: barista.cookie },
    });
    expect(baristaErase.status).toBe(403);

    // Invalid cafe_id in query -> 400; invalid customer id or unknown customer -> 400 / 404
    const badCafeErase = await app.request(`/api/customers/${customer.id}?cafe_id=99`, {
      method: "DELETE",
      headers: { cookie: admin.cookie },
    });
    expect(badCafeErase.status).toBe(400);

    const nonNumericCafeErase = await app.request(`/api/customers/${customer.id}?cafe_id=abc`, {
      method: "DELETE",
      headers: { cookie: admin.cookie },
    });
    expect(nonNumericCafeErase.status).toBe(400);

    const emptyCafeQueryErase = await app.request(`/api/customers/${customer.id}?cafe_id=`, {
      method: "DELETE",
      headers: { cookie: admin.cookie },
    });
    expect(emptyCafeQueryErase.status).toBe(400);

    const conflictingCafeErase = await app.request(`/api/customers/${customer.id}?cafe_id=99`, {
      method: "DELETE",
      headers: { cookie: admin.cookie, "content-type": "application/json" },
      body: JSON.stringify({ cafe_id: 2 }),
    });
    expect(conflictingCafeErase.status).toBe(400);

    expect(
      (await app.request("/api/customers/99999?cafe_id=1", { method: "DELETE", headers: { cookie: admin.cookie } }))
        .status,
    ).toBe(404);

    // AC-008.1: Admin deletes customer with valid ?cafe_id=2 query parameter
    const eraseRes = await app.request(`/api/customers/${customer.id}?cafe_id=2`, {
      method: "DELETE",
      headers: { cookie: admin.cookie },
    });
    expect(eraseRes.status).toBe(200);
    const eraseBody = (await eraseRes.json()) as {
      auditLog: {
        event: string;
        actor_role: string;
        cafe_id: number | null;
        subject_hash: string;
        erased_at_utc: string;
      };
    };
    expect(eraseBody.auditLog.event).toBe("CLIENT_ERASURE");
    expect(eraseBody.auditLog.actor_role).toBe("admin");
    expect(eraseBody.auditLog.cafe_id).toBe(2);
    expect(eraseBody.auditLog.subject_hash).toMatch(/^[0-9a-f]{64}$/);

    // AC-008.2: Profile, search, and share link immediately 404/empty
    expect(
      (await app.request(`/api/customers/${customer.id}`, { headers: { cookie: barista.cookie } }))
        .status,
    ).toBe(404);
    expect((await app.request(`/api/public/share/${customer.share_token}`)).status).toBe(404);
    const searchAfter = (await (
      await app.request("/api/customers?q=5556677", { headers: { cookie: barista.cookie } })
    ).json()) as { items: unknown[] };
    expect(searchAfter.items).toEqual([]);

    // Verify order preserved anonymously without PII in recipe_snapshot_json
    const orderRow = db
      .prepare("SELECT customer_id, recipe_id, recipe_snapshot_json FROM orders WHERE id = ?")
      .get(order.id) as {
      customer_id: number | null;
      recipe_id: number | null;
      recipe_snapshot_json: string;
    };
    expect(orderRow.customer_id).toBeNull();
    expect(orderRow.recipe_id).toBeNull();
    expect(orderRow.recipe_snapshot_json).not.toContain("Ольги");
    expect(orderRow.recipe_snapshot_json).not.toContain("аллергия");

    // Admin logs show unlinked consent log & sanitized audit log
    const consentRes = await app.request("/api/admin/consent-logs", {
      headers: { cookie: admin.cookie },
    });
    expect(consentRes.status).toBe(200);
    const consentItems = (await consentRes.json()) as { items: Array<{ customer_id: number | null }> };
    expect(consentItems.items).toHaveLength(1);
    expect(consentItems.items[0].customer_id).toBeNull();

    const auditRes = await app.request("/api/admin/audit-logs?limit=10", {
      headers: { cookie: admin.cookie },
    });
    expect(auditRes.status).toBe(200);
    const auditItems = (await auditRes.json()) as { items: Array<{ event: string; subject_hash: string }> };
    expect(auditItems.items).toHaveLength(1);
    expect(auditItems.items[0].event).toBe("CLIENT_ERASURE");
    expect(auditItems.items[0].subject_hash).toBe(eraseBody.auditLog.subject_hash);

    expect(
      (await app.request("/api/admin/audit-logs?limit=abc", { headers: { cookie: admin.cookie } })).status,
    ).toBe(400);

    // AC-003.4: Re-registration with same phone succeeds with 201, and JSON body { cafe_id: 3 } erasure works too
    const reregRes = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: barista.cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Ольга Вторая",
        phone: "+79995556677",
        consent_accepted: true,
        cafe_id: 3,
      }),
    });
    expect(reregRes.status).toBe(201);
    const reregBody = (await reregRes.json()) as { customer: { id: number } };
    const bodyEraseRes = await app.request(`/api/customers/${reregBody.customer.id}`, {
      method: "DELETE",
      headers: { cookie: admin.cookie, "content-type": "application/json" },
      body: JSON.stringify({ cafe_id: 3 }),
    });
    expect(bodyEraseRes.status).toBe(200);
    expect(((await bodyEraseRes.json()) as { auditLog: { cafe_id: number } }).auditLog.cafe_id).toBe(3);
  });
});
