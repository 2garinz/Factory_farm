import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { loadEnv } from "../../src/config/env.js";
import { openDatabase } from "../../src/db/connection.js";
import { applySchema } from "../../src/db/schema.js";
import { seedDatabase } from "../../src/db/seed.js";
import { createApp } from "../../src/app.js";

const openDbs: Array<ReturnType<typeof openDatabase>> = [];
const tempDirs: string[] = [];

function createTestContext(withStaticFiles = false) {
  const db = openDatabase(":memory:");
  openDbs.push(db);
  applySchema(db);
  seedDatabase(db, {
    baristaPin: "1234",
    adminPin: "9999",
    sessionSecret: "test-session-secret-0123456789abcdef",
    auditSalt: "test-audit-salt-0123456789abcdef",
  });
  const env = loadEnv({
    SESSION_SECRET: "test-session-secret-0123456789abcdef",
    AUDIT_SALT: "test-audit-salt-0123456789abcdef",
  });

  const publicDir = fs.mkdtempSync(path.join(os.tmpdir(), "cm-public-"));
  tempDirs.push(publicDir);

  if (withStaticFiles) {
    fs.writeFileSync(path.join(publicDir, "index.html"), "<!doctype html><html><body>Tablet</body></html>", "utf-8");
    fs.writeFileSync(path.join(publicDir, "my.html"), "<!doctype html><html><body>My Root</body></html>", "utf-8");
    fs.writeFileSync(path.join(publicDir, "styles.css"), "body { color: #111; }", "utf-8");
    fs.writeFileSync(path.join(publicDir, "app.js"), "console.log('app');", "utf-8");
    fs.writeFileSync(path.join(publicDir, "my.js"), "console.log('my');", "utf-8");
  }

  const app = createApp({ db, env, publicDir });
  return { app, db, publicDir };
}

async function loginAs(app: ReturnType<typeof createApp>, pin: string): Promise<string> {
  const res = await app.request("/api/auth/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ pin }),
  });
  expect(res.status).toBe(200);
  const match = (res.headers.get("set-cookie") ?? "").match(/cm_session=([^;]+)/);
  return `cm_session=${match![1]}`;
}

afterEach(() => {
  while (openDbs.length > 0) {
    const db = openDbs.pop()!;
    if (db.isOpen) {
      db.close();
    }
  }
  while (tempDirs.length > 0) {
    fs.rmSync(tempDirs.pop()!, { recursive: true, force: true });
  }
});

describe("REQ-005 / REQ-007 / NFR-003 / NFR-004 Public Read-Only Share, SSR XSS Safety, Healthcheck & Static Assets", () => {
  it("REQ-005 REQ-007 NFR-003 AC-005.2 AC-007.1 serves allowlisted public JSON and XSS-escaped SSR HTML with deterministic sort and zero PII leaks", async () => {
    const { app } = createTestContext();
    const baristaCookie = await loginAs(app, "1234");
    const adminCookie = await loginAs(app, "9999");

    // Register customer with XSS attempt in name and sensitive phone/notes
    const createRes = await app.request("/api/customers", {
      method: "POST",
      headers: { cookie: baristaCookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: 'Анна <script>alert("xss")</script>',
        phone: "+79998887766",
        notes: "СЕКРЕТНАЯ_ЗАМЕТКА_БАРИСТА",
        consent_accepted: true,
        cafe_id: 1,
      }),
    });
    expect(createRes.status).toBe(201);
    const { customer } = (await createRes.json()) as {
      customer: { id: number; share_token: string };
    };

    // Create 3 recipes in reverse priority order to prove deterministic sorting
    const addRecipe = async (payload: Record<string, unknown>) => {
      const res = await app.request(`/api/customers/${customer.id}/recipes`, {
        method: "POST",
        headers: { cookie: baristaCookie, "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      expect(res.status).toBe(201);
      return ((await res.json()) as { recipe: { id: number; name: string } }).recipe;
    };

    const regular = await addRecipe({
      name: "Обычный американо",
      base: "americano",
      volume: "200 ml",
      milk: "none",
      shots: 1,
      sugar: "none",
      temperature: "standard",
      is_favorite: false,
      is_usual: false,
    });
    const favorite = await addRecipe({
      name: "Избранный флэт",
      base: "flat_white",
      volume: "200 ml",
      milk: "oat",
      shots: 2,
      sugar: "none",
      temperature: "standard",
      is_favorite: true,
      is_usual: false,
    });
    const usual = await addRecipe({
      name: 'Как обычно <img src=x onerror="alert(1)">',
      base: "cappuccino",
      volume: "300 ml",
      milk: "oat",
      shots: 2,
      sugar: "none",
      temperature: "warm",
      toppings: "cinnamon",
      custom_notes: "<b>корица</b>",
      is_favorite: false,
      is_usual: true,
    });

    // Also place an order so we verify order history NEVER leaks to public routes
    const orderRes = await app.request(`/api/customers/${customer.id}/usual-order`, {
      method: "POST",
      headers: { cookie: baristaCookie, "content-type": "application/json" },
      body: JSON.stringify({ cafe_id: 1 }),
    });
    expect(orderRes.status).toBe(201);

    // AC-007.1 / AC-005.2: Public JSON API without any cookie
    const shareJsonRes = await app.request(`/api/public/share/${customer.share_token}`);
    expect(shareJsonRes.status).toBe(200);
    const shareBody = (await shareJsonRes.json()) as {
      customer_name: string;
      recipes: Array<Record<string, unknown>>;
    };
    const rawJson = JSON.stringify(shareBody);
    expect(shareBody.customer_name).toBe('Анна <script>alert("xss")</script>');
    expect(shareBody.recipes.map((r) => r.name)).toEqual([usual.name, favorite.name, regular.name]);

    // Verify strict PublicRecipeView allowlist keys and ZERO internal IDs or PII leaks
    const allowedRecipeKeys = new Set([
      "name",
      "base",
      "volume",
      "milk",
      "shots",
      "syrup",
      "sugar",
      "temperature",
      "toppings",
      "custom_notes",
      "is_favorite",
      "is_usual",
    ]);
    for (const r of shareBody.recipes) {
      expect(Object.keys(r).every((k) => allowedRecipeKeys.has(k))).toBe(true);
      expect(r.id).toBeUndefined();
      expect(r.customer_id).toBeUndefined();
      expect(r.updated_at).toBeUndefined();
      expect(r.created_at).toBeUndefined();
    }
    expect(rawJson).not.toContain("+79998887766");
    expect(rawJson).not.toContain("9998887766");
    expect(rawJson).not.toContain("СЕКРЕТНАЯ_ЗАМЕТКА_БАРИСТА");
    expect(rawJson).not.toContain(customer.share_token);
    expect(rawJson).not.toContain('"orders"');

    // AC-007.1 / NFR-003: SSR HTML on /my/:token is read-only, XSS-escaped, and contains zero PII or IDs
    const ssrRes = await app.request(`/my/${customer.share_token}`);
    expect(ssrRes.status).toBe(200);
    expect(ssrRes.headers.get("content-type")).toContain("text/html");
    const html = await ssrRes.text();
    expect(html).toContain("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;");
    expect(html).toContain("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
    expect(html).toContain("&lt;b&gt;корица&lt;/b&gt;");
    expect(html).not.toContain("<script>alert");
    expect(html).not.toContain('<img src=x');
    expect(html).not.toContain("+79998887766");
    expect(html).not.toContain("СЕКРЕТНАЯ_ЗАМЕТКА_БАРИСТА");
    expect(html).not.toContain(customer.share_token);
    expect(html).not.toContain("<form");
    expect(html).not.toContain("<input");

    // AC-007.4 / AC-007.2: after rotation, old token returns 404 on both JSON and SSR HTML
    const rotRes = await app.request(`/api/customers/${customer.id}/rotate-share-token`, {
      method: "POST",
      headers: { cookie: baristaCookie },
    });
    const { share_token: newToken } = (await rotRes.json()) as { share_token: string };
    expect((await app.request(`/api/public/share/${customer.share_token}`)).status).toBe(404);
    const oldSsr = await app.request(`/my/${customer.share_token}`);
    expect(oldSsr.status).toBe(404);
    expect(oldSsr.headers.get("content-type")).toContain("text/html");
    expect((await app.request(`/api/public/share/${newToken}`)).status).toBe(200);

    // AC-008.2: after Admin PD erasure, new token also returns 404
    const eraseRes = await app.request(`/api/customers/${customer.id}`, {
      method: "DELETE",
      headers: { cookie: adminCookie },
    });
    expect(eraseRes.status).toBe(200);
    expect((await app.request(`/api/public/share/${newToken}`)).status).toBe(404);
    expect((await app.request(`/my/${newToken}`)).status).toBe(404);
  });

  it("REQ-007 AC-007.2 AC-007.3 returns 404 for unknown tokens and 405 Method Not Allowed for mutating methods on public routes", async () => {
    const { app } = createTestContext();

    const missingJson = await app.request("/api/public/share/nonexistent-token-123456");
    expect(missingJson.status).toBe(404);

    const missingHtml = await app.request("/my/nonexistent-token-<script>");
    expect(missingHtml.status).toBe(404);
    const missingBody = await missingHtml.text();
    expect(missingBody).not.toContain("<script>");

    // Nested GET paths fall through to 404 (not intercepted as 405)
    expect((await app.request("/api/public/share/any-token/nested")).status).toBe(404);
    expect((await app.request("/my/any-token/nested")).status).toBe(404);

    for (const method of ["POST", "PUT", "PATCH", "DELETE"] as const) {
      const apiMut = await app.request("/api/public/share/any-token", { method });
      expect(apiMut.status, `${method} /api/public/share/:token should be 405`).toBe(405);

      const apiWildcardMut = await app.request("/api/public/share/any-token/nested", { method });
      expect(apiWildcardMut.status, `${method} /api/public/share/* should be 405`).toBe(405);

      const ssrMut = await app.request("/my/any-token", { method });
      expect(ssrMut.status, `${method} /my/:token should be 405`).toBe(405);

      const ssrWildcardMut = await app.request("/my/any-token/nested", { method });
      expect(ssrWildcardMut.status, `${method} /my/* should be 405`).toBe(405);

      const myRootMut = await app.request("/my", { method });
      expect(myRootMut.status, `${method} /my should be 405`).toBe(405);
    }
  });

  it("REQ-001 NFR-004 exposes GET /api/health, serves static files cleanly, and never crashes when publicDir is empty", async () => {
    // Without static files on disk
    const emptyCtx = createTestContext(false);
    const healthRes = await emptyCtx.app.request("/api/health");
    expect(healthRes.status).toBe(200);
    expect(await healthRes.json()).toEqual({ ok: true, db: "connected", cafes: 3 });

    expect((await emptyCtx.app.request("/")).status).toBe(200);
    expect((await emptyCtx.app.request("/my")).status).toBe(200);
    expect((await emptyCtx.app.request("/styles.css")).status).toBe(404);

    // With static files on disk
    const fullCtx = createTestContext(true);
    const idx = await fullCtx.app.request("/");
    expect(idx.status).toBe(200);
    expect(idx.headers.get("content-type")).toContain("text/html");
    expect(await idx.text()).toContain("Tablet");

    const idxHtml = await fullCtx.app.request("/index.html");
    expect(idxHtml.status).toBe(200);
    expect(await idxHtml.text()).toContain("Tablet");

    // Empty customer recipe list SSR renders neutral empty state
    const baristaCookie = await loginAs(fullCtx.app, "1234");
    const emptyCustRes = await fullCtx.app.request("/api/customers", {
      method: "POST",
      headers: { cookie: baristaCookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Без рецептов",
        phone: "+79997776655",
        consent_accepted: true,
        cafe_id: 1,
      }),
    });
    const { customer: emptyCust } = (await emptyCustRes.json()) as {
      customer: { share_token: string };
    };
    const emptySsr = await fullCtx.app.request(`/my/${emptyCust.share_token}`);
    expect(emptySsr.status).toBe(200);
    expect(await emptySsr.text()).toContain("У вас пока нет сохранённых рецептов");

    const css = await fullCtx.app.request("/styles.css");
    expect(css.status).toBe(200);
    expect(css.headers.get("content-type")).toContain("text/css");

    const appJs = await fullCtx.app.request("/app.js");
    expect(appJs.status).toBe(200);
    expect(appJs.headers.get("content-type")).toContain("application/javascript");

    const myJs = await fullCtx.app.request("/my.js");
    expect(myJs.status).toBe(200);
    expect(myJs.headers.get("content-type")).toContain("application/javascript");

    const myHtml = await fullCtx.app.request("/my");
    expect(myHtml.status).toBe(200);
    expect(await myHtml.text()).toContain("My Root");

    // Unknown route -> 404 JSON
    expect((await fullCtx.app.request("/api/unknown-route")).status).toBe(404);

    // Unexpected internal error maps to 500 without leaking SQLite details
    fullCtx.db.close();
    const errRes = await fullCtx.app.request("/api/health");
    expect(errRes.status).toBe(500);
    const errJson = (await errRes.json()) as { error: { code: string; message: string } };
    expect(errJson).toEqual({
      error: {
        code: "INTERNAL_SERVER_ERROR",
        message: "Internal server error",
      },
    });
  });
});
