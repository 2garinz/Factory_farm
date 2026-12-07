import { afterEach, describe, expect, it } from "vitest";
import { loadEnv } from "../../src/config/env.js";
import { openDatabase } from "../../src/db/connection.js";
import { applySchema } from "../../src/db/schema.js";
import { seedDatabase } from "../../src/db/seed.js";
import { MODIFIER_DICTIONARY } from "../../src/domain/modifiers.js";
import { createApp } from "../../src/app.js";

const openDbs: Array<ReturnType<typeof openDatabase>> = [];

function createTestContext(initialNowMs = Date.UTC(2026, 11, 7, 11, 0, 0, 0)) {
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
    SESSION_SECRET: "test-session-secret-0123456789abcdef",
    AUDIT_SALT: "test-audit-salt-0123456789abcdef",
  });
  const app = createApp({
    db,
    env,
    nowMs: () => currentNowMs,
  });
  return {
    app,
    db,
    nowMs: () => currentNowMs,
    advanceMs: (deltaMs: number) => {
      currentNowMs += deltaMs;
    },
  };
}

async function loginBarista(app: ReturnType<typeof createApp>): Promise<string> {
  const res = await app.request("/api/auth/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ pin: "1234" }),
  });
  expect(res.status).toBe(200);
  const match = (res.headers.get("set-cookie") ?? "").match(/cm_session=([^;]+)/);
  return `cm_session=${match![1]}`;
}

async function createCustomer(
  app: ReturnType<typeof createApp>,
  cookie: string,
  name = "Иван Кофе",
  phone = "+79990001122",
): Promise<number> {
  const res = await app.request("/api/customers", {
    method: "POST",
    headers: { cookie, "content-type": "application/json" },
    body: JSON.stringify({
      name,
      phone,
      consent_accepted: true,
      cafe_id: 1,
    }),
  });
  expect(res.status).toBe(201);
  const body = (await res.json()) as { customer: { id: number } };
  return body.customer.id;
}

afterEach(() => {
  while (openDbs.length > 0) {
    openDbs.pop()!.close();
  }
});

describe("REQ-001 / REQ-004 / REQ-005 / REQ-006 / REQ-010 Modifiers, Recipes, Orders & 10s Soft Undo API", () => {
  it("REQ-004 AC-004.1 AC-004.3 returns curated modifier dictionary and validates recipe fields with HTTP 400", async () => {
    const { app } = createTestContext();

    // Unauthenticated /api/modifiers -> 401
    expect((await app.request("/api/modifiers")).status).toBe(401);

    const cookie = await loginBarista(app);
    const modRes = await app.request("/api/modifiers", {
      headers: { cookie },
    });
    expect(modRes.status).toBe(200);
    expect(await modRes.json()).toEqual({ modifiers: MODIFIER_DICTIONARY });

    const customerId = await createCustomer(app, cookie);

    // AC-004.3: invalid enum values, shots out of range, custom_notes > 500 -> 400
    const badRecipe = await app.request(`/api/customers/${customerId}/recipes`, {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "",
        base: "matcha_latte",
        volume: "500 ml",
        milk: "buffalo",
        shots: 7,
        sugar: "honey",
        temperature: "boiling",
        custom_notes: "x".repeat(501),
      }),
    });
    expect(badRecipe.status).toBe(400);
    const badBody = (await badRecipe.json()) as {
      error: { code: string; fieldErrors?: Record<string, string> };
    };
    expect(badBody.error.code).toBe("VALIDATION_ERROR");
    expect(badBody.error.fieldErrors?.base).toBeDefined();
    expect(badBody.error.fieldErrors?.shots).toBeDefined();
    expect(badBody.error.fieldErrors?.custom_notes).toBeDefined();

    // AC-004.1: valid recipe saves defaults syrup=none, toppings=none
    const goodRecipe = await app.request(`/api/customers/${customerId}/recipes`, {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Капучино овсяный",
        base: "cappuccino",
        volume: "300 ml",
        milk: "oat",
        shots: 2,
        sugar: "none",
        temperature: "standard",
      }),
    });
    expect(goodRecipe.status).toBe(201);
    const goodBody = (await goodRecipe.json()) as {
      recipe: { id: number; syrup: string; toppings: string; custom_notes: string };
      recipes: Array<{ id: number }>;
    };
    expect(goodBody.recipe.syrup).toBe("none");
    expect(goodBody.recipe.toppings).toBe("none");
    expect(goodBody.recipe.custom_notes).toBe("");
    expect(goodBody.recipes).toHaveLength(1);

    // Unknown customer -> 404
    expect(
      (
        await app.request("/api/customers/99999/recipes", {
          method: "POST",
          headers: { cookie, "content-type": "application/json" },
          body: JSON.stringify({
            name: "Эспрессо",
            base: "espresso",
            volume: "200 ml",
            milk: "none",
            shots: 1,
            sugar: "none",
            temperature: "standard",
          }),
        })
      ).status,
    ).toBe(404);
  });

  it("REQ-004 REQ-005 AC-004.2 AC-005.1 AC-005.2 AC-005.3 performs atomic is_usual swap, deterministic sorting, update, and delete", async () => {
    const { app, advanceMs } = createTestContext();
    const cookie = await loginBarista(app);
    const customerId = await createCustomer(app, cookie);

    const createRecipe = async (payload: Record<string, unknown>) => {
      advanceMs(1000);
      const res = await app.request(`/api/customers/${customerId}/recipes`, {
        method: "POST",
        headers: { cookie, "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      expect(res.status).toBe(201);
      return (await res.json()) as {
        recipe: { id: number; is_usual: boolean; is_favorite: boolean };
        recipes: Array<{ id: number; is_usual: boolean; is_favorite: boolean }>;
      };
    };

    const r1 = (
      await createRecipe({
        name: "Первый обычный",
        base: "cappuccino",
        volume: "300 ml",
        milk: "oat",
        shots: 2,
        sugar: "none",
        temperature: "standard",
        is_usual: true,
      })
    ).recipe;

    const r2 = (
      await createRecipe({
        name: "Избранный флэт",
        base: "flat_white",
        volume: "200 ml",
        milk: "regular",
        shots: 2,
        sugar: "none",
        temperature: "standard",
        is_favorite: true,
        is_usual: false,
      })
    ).recipe;

    const r3 = (
      await createRecipe({
        name: "Новый раф",
        base: "raf",
        volume: "300 ml",
        milk: "regular",
        shots: 1,
        syrup: "vanilla",
        sugar: "1_spoon",
        temperature: "warm",
        is_favorite: false,
        is_usual: false,
      })
    ).recipe;

    // AC-005.1: swap is_usual to r3 atomically -> clears r1.is_usual and re-sorts
    advanceMs(1000);
    const swapRes = await app.request(`/api/recipes/${r3.id}`, {
      method: "PATCH",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ is_usual: true, toppings: "cinnamon", custom_notes: "немного" }),
    });
    expect(swapRes.status).toBe(200);
    const swapBody = (await swapRes.json()) as {
      recipe: { id: number; is_usual: boolean; toppings: string; custom_notes: string };
      recipes: Array<{ id: number; is_usual: boolean }>;
    };
    expect(swapBody.recipe.is_usual).toBe(true);
    expect(swapBody.recipe.toppings).toBe("cinnamon");
    expect(swapBody.recipes.map((r) => r.id)).toEqual([r3.id, r2.id, r1.id]);
    expect(swapBody.recipes.filter((r) => r.is_usual)).toHaveLength(1);

    // AC-005.3: unset is_usual on r3 -> favorite r2 moves to index 0
    advanceMs(1000);
    const unsetRes = await app.request(`/api/recipes/${r3.id}`, {
      method: "PATCH",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ is_usual: false }),
    });
    expect(unsetRes.status).toBe(200);
    const unsetBody = (await unsetRes.json()) as { recipes: Array<{ id: number }> };
    expect(unsetBody.recipes.map((r) => r.id)).toEqual([r2.id, r3.id, r1.id]);

    // Delete recipe and verify 404 on missing recipe
    const delRes = await app.request(`/api/recipes/${r1.id}`, {
      method: "DELETE",
      headers: { cookie },
    });
    expect(delRes.status).toBe(200);
    expect(await delRes.json()).toEqual({ deleted: true });

    expect(
      (await app.request(`/api/recipes/${r1.id}`, { method: "DELETE", headers: { cookie } })).status,
    ).toBe(404);
  });

  it("REQ-001 REQ-006 REQ-010 AC-001.3 AC-004.2 AC-006.1..AC-006.5 AC-010.1..AC-010.3 handles 1-click usual/recipe/history repeats, 409 guards, 10s boundary undo, and active-only history", async () => {
    const { app, advanceMs } = createTestContext();
    const cookie = await loginBarista(app);
    const customerId = await createCustomer(app, cookie, "Мария", "+79992223344");

    // Create a non-usual recipe
    const recRes = await app.request(`/api/customers/${customerId}/recipes`, {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({
        name: "Латте на овсяном",
        base: "latte",
        volume: "300 ml",
        milk: "oat",
        shots: 1,
        sugar: "none",
        temperature: "standard",
        is_favorite: true,
        is_usual: false,
      }),
    });
    const { recipe } = (await recRes.json()) as { recipe: { id: number } };

    // AC-006.5: usual-order without is_usual -> 409 USUAL_RECIPE_NOT_SET
    const noUsualRes = await app.request(`/api/customers/${customerId}/usual-order`, {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ cafe_id: 1 }),
    });
    expect(noUsualRes.status).toBe(409);
    expect(((await noUsualRes.json()) as { error: { code: string } }).error.code).toBe(
      "USUAL_RECIPE_NOT_SET",
    );

    // AC-001.3: invalid cafe_id -> 400 INVALID_CAFE_ID
    const invalidCafeOrder = await app.request("/api/orders", {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ customer_id: customerId, cafe_id: 99, recipe_id: recipe.id }),
    });
    expect(invalidCafeOrder.status).toBe(400);
    expect(((await invalidCafeOrder.json()) as { error: { code: string } }).error.code).toBe(
      "INVALID_CAFE_ID",
    );

    // Invalid payload (neither recipe_id nor source_order_id, or both, or invalid customer_id) -> 400
    expect(
      (
        await app.request("/api/orders", {
          method: "POST",
          headers: { cookie, "content-type": "application/json" },
          body: JSON.stringify({ customer_id: customerId, cafe_id: 1 }),
        })
      ).status,
    ).toBe(400);
    expect(
      (
        await app.request("/api/orders", {
          method: "POST",
          headers: { cookie, "content-type": "application/json" },
          body: JSON.stringify({ customer_id: customerId, cafe_id: 1, recipe_id: recipe.id, source_order_id: 1 }),
        })
      ).status,
    ).toBe(400);
    expect(
      (
        await app.request("/api/orders", {
          method: "POST",
          headers: { cookie, "content-type": "application/json" },
          body: JSON.stringify({ customer_id: "bad", cafe_id: 1, recipe_id: recipe.id }),
        })
      ).status,
    ).toBe(400);

    // AC-006.2: 1-click repeat of specific non-usual recipe works even when is_usual is unset
    const o1Res = await app.request("/api/orders", {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ customer_id: customerId, cafe_id: 1, recipe_id: recipe.id }),
    });
    expect(o1Res.status).toBe(201);
    const o1Body = (await o1Res.json()) as {
      order: { id: number; status: string; recipe_snapshot: { milk: string } };
      customerOrderCount: number;
    };
    expect(o1Body.customerOrderCount).toBe(1);
    expect(o1Body.order.recipe_snapshot.milk).toBe("oat");

    // AC-004.2 / AC-010.2: update recipe to almond & mark usual -> past order snapshot remains oat
    advanceMs(2000);
    await app.request(`/api/recipes/${recipe.id}`, {
      method: "PATCH",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ milk: "almond", is_usual: true }),
    });

    // AC-006.1: usual-order in cafe 2
    advanceMs(1000);
    const o2Res = await app.request(`/api/customers/${customerId}/usual-order`, {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ cafe_id: 2 }),
    });
    expect(o2Res.status).toBe(201);
    const o2Body = (await o2Res.json()) as {
      order: { id: number; cafe_name: string; recipe_snapshot: { milk: string }; is_usual_order: boolean };
      customerOrderCount: number;
    };
    expect(o2Body.customerOrderCount).toBe(2);
    expect(o2Body.order.is_usual_order).toBe(true);
    expect(o2Body.order.cafe_name).toContain("Покровка");
    expect(o2Body.order.recipe_snapshot.milk).toBe("almond");

    // AC-006.3: undo at exact 10,000 ms boundary succeeds
    advanceMs(10_000);
    const undoOkRes = await app.request(`/api/orders/${o2Body.order.id}/undo`, {
      method: "POST",
      headers: { cookie },
    });
    expect(undoOkRes.status).toBe(200);
    const undoOkBody = (await undoOkRes.json()) as {
      order: { status: string; cancelled_at: string | null };
      customerOrderCount: number;
    };
    expect(undoOkBody.order.status).toBe("cancelled");
    expect(undoOkBody.order.cancelled_at).not.toBeNull();
    expect(undoOkBody.customerOrderCount).toBe(1);

    // Double undo -> 409 ORDER_ALREADY_CANCELLED
    const doubleUndo = await app.request(`/api/orders/${o2Body.order.id}/undo`, {
      method: "POST",
      headers: { cookie },
    });
    expect(doubleUndo.status).toBe(409);
    expect(((await doubleUndo.json()) as { error: { code: string } }).error.code).toBe(
      "ORDER_ALREADY_CANCELLED",
    );

    // AC-006.4: create o3 and advance 10,001 ms -> 409 UNDO_WINDOW_EXPIRED
    advanceMs(5000);
    const o3Res = await app.request(`/api/customers/${customerId}/usual-order`, {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ cafe_id: 2 }),
    });
    const o3Body = (await o3Res.json()) as { order: { id: number } };
    advanceMs(10_001);
    const expiredUndo = await app.request(`/api/orders/${o3Body.order.id}/undo`, {
      method: "POST",
      headers: { cookie },
    });
    expect(expiredUndo.status).toBe(409);
    expect(((await expiredUndo.json()) as { error: { code: string } }).error.code).toBe(
      "UNDO_WINDOW_EXPIRED",
    );

    // AC-010.3: repeat historical o1 (oat milk from cafe 1) into active cafe 3
    advanceMs(1000);
    const o4Res = await app.request("/api/orders", {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({
        customer_id: customerId,
        cafe_id: 3,
        source_order_id: o1Body.order.id,
      }),
    });
    expect(o4Res.status).toBe(201);
    const o4Body = (await o4Res.json()) as {
      order: { id: number; cafe_id: number; recipe_snapshot: { milk: string } };
      customerOrderCount: number;
    };
    expect(o4Body.order.cafe_id).toBe(3);
    expect(o4Body.order.recipe_snapshot.milk).toBe("oat");
    expect(o4Body.customerOrderCount).toBe(3);

    // AC-010.1: recent orders list excludes cancelled o2 and preserves immutable snapshot on o1
    const ordersListRes = await app.request(`/api/customers/${customerId}/orders`, {
      headers: { cookie },
    });
    expect(ordersListRes.status).toBe(200);
    const ordersList = (await ordersListRes.json()) as {
      items: Array<{ id: number; status: string; cafe_name: string; recipe_snapshot: { milk: string } }>;
    };
    expect(ordersList.items.map((o) => o.id)).toEqual([
      o4Body.order.id,
      o3Body.order.id,
      o1Body.order.id,
    ]);
    expect(ordersList.items.every((o) => o.status === "active")).toBe(true);
    expect(ordersList.items[2].recipe_snapshot.milk).toBe("oat");

    // 404 for unknown customer orders
    expect(
      (await app.request("/api/customers/99999/orders", { headers: { cookie } })).status,
    ).toBe(404);
  });
});
