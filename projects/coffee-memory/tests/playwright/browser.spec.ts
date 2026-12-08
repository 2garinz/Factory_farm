import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { serve, type ServerType } from "@hono/node-server";
import { expect, test, type Locator } from "@playwright/test";
import { createApp } from "../../src/app.js";
import { loadEnv } from "../../src/config/env.js";
import { bootstrapDatabase } from "../../src/db/seed.js";

/**
 * Real headless Chromium Playwright E2E & responsive audit suite
 * (REQ-001..REQ-003, REQ-005..REQ-007, NFR-002, NFR-003).
 */

let tmpDir = "";
let server: ServerType | undefined;
let db: DatabaseSync | undefined;
let baseUrl = "";

async function assertTouchTargetAtLeast44(locator: Locator, label: string): Promise<void> {
  await expect(locator, `${label} should be visible`).toBeVisible();
  const box = await locator.boundingBox();
  expect(box, `${label} must have a rendered boundingBox`).not.toBeNull();
  expect(box!.width, `${label} width (${box!.width}px) must be >= 44px`).toBeGreaterThanOrEqual(44);
  expect(box!.height, `${label} height (${box!.height}px) must be >= 44px`).toBeGreaterThanOrEqual(44);
}

test.beforeAll(async () => {
  tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "cm-pw-"));
  const dbPath = path.join(tmpDir, "coffee-memory-pw.db");
  const env = loadEnv({
    DB_PATH: dbPath,
    BARISTA_PIN: "1234",
    ADMIN_PIN: "9999",
    SESSION_SECRET: "pw-session-secret-0123456789abcdef0123456789",
    AUDIT_SALT: "pw-audit-salt-0123456789abcdef0123456789",
    COOKIE_MAX_AGE_SEC: "43200",
    COOKIE_SECURE: "false",
  });

  const booted = bootstrapDatabase(dbPath, {
    baristaPin: env.BARISTA_PIN,
    adminPin: env.ADMIN_PIN,
    sessionSecret: env.SESSION_SECRET,
    auditSalt: env.AUDIT_SALT,
    includeDemoData: false,
  });
  db = booted.db;

  const app = createApp({ db, env });

  baseUrl = await new Promise<string>((resolve, reject) => {
    const srv = serve(
      {
        fetch: app.fetch,
        hostname: "127.0.0.1",
        port: 0,
      },
      (info) => {
        resolve(`http://127.0.0.1:${info.port}`);
      },
    );
    srv.on("error", reject);
    server = srv;
  });
});

test.afterAll(async () => {
  if (server) {
    if ("closeAllConnections" in server && typeof server.closeAllConnections === "function") {
      server.closeAllConnections();
    }
    await new Promise<void>((resolve) => {
      server!.close(() => resolve());
    });
  }
  if (db && db.isOpen) {
    db.close();
  }
  if (tmpDir && fs.existsSync(tmpDir)) {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test(
  "REQ-001 REQ-002 REQ-003 REQ-005 REQ-006 AC-001.1 AC-003.1 AC-005.4 AC-006.1 AC-006.3 tablet journey: login, localStorage cafe persistence, register guest, first usual recipe, 1-click repeat, 10s undo",
  async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1024, height: 768 } });
    const page = await context.newPage();

    try {
      await page.goto(baseUrl);
      await expect(page.getByTestId("login-overlay")).toBeVisible();

      // Log in with Barista PIN 1234
      await page.locator("#login-role-barista").click();
      await page.locator("#login-pin").fill("1234");
      await page.locator("#login-submit-btn").click();

      await expect(page.locator("#app-shell")).toBeVisible();
      await expect(page.getByTestId("login-overlay")).toBeHidden();
      await expect(page.locator('#cafe-select option[value="2"]')).toBeAttached();

      // Select Cafe #2 and verify localStorage persistence across reload
      await page.getByTestId("cafe-select").selectOption("2");
      await expect(page.getByTestId("active-cafe-name")).toContainText("Покровка");
      await expect(page.getByTestId("cafe-warning-banner")).toBeHidden();

      const storedBeforeReload = await page.evaluate(() =>
        localStorage.getItem("cm_active_cafe_id"),
      );
      expect(storedBeforeReload).toBe("2");

      await page.reload();
      await expect(page.locator("#app-shell")).toBeVisible();
      await expect(page.getByTestId("cafe-select")).toHaveValue("2");
      await expect(page.getByTestId("active-cafe-name")).toContainText("Покровка");

      const storedAfterReload = await page.evaluate(() =>
        localStorage.getItem("cm_active_cafe_id"),
      );
      expect(storedAfterReload).toBe("2");

      // Search unknown guest -> click register CTA -> check PD consent -> submit
      await page.getByTestId("search-input").fill("Мария Таблет");
      await page.locator("#search-btn").click();

      const registerCta = page.getByTestId("no-match-register-btn");
      await expect(registerCta).toBeVisible();
      await expect(registerCta).toBeEnabled();
      await registerCta.click();

      await expect(page.getByTestId("customer-modal")).toBeVisible();
      await expect(page.locator("#customer-name-input")).toHaveValue("Мария Таблет");
      await page.locator("#customer-phone-input").fill("+7 999 555-12-34");
      await page.locator("#customer-notes-input").fill("Предпочитает без лактозы");
      await page.locator("#customer-consent-checkbox").check();
      await expect(page.locator("#customer-consent-checkbox")).toBeChecked();
      await page.locator("#customer-submit-btn").click();

      await expect(page.getByTestId("customer-modal")).toBeHidden();
      await expect(page.getByTestId("customer-profile-panel")).toBeVisible();
      await expect(page.locator("#profile-name")).toHaveText("Мария Таблет");
      await expect(page.locator("#profile-phone")).toHaveText("+79995551234");
      await expect(page.locator("#profile-order-count")).toHaveText("0");

      // Create first recipe and verify is_usual checkbox is pre-checked (AC-005.4)
      await page.getByTestId("add-recipe-btn").click();
      await expect(page.getByTestId("recipe-modal")).toBeVisible();
      await expect(page.locator("#recipe-usual-checkbox")).toBeChecked();

      await page.locator("#recipe-name-input").fill("Овсяный капучино");
      await page.locator("#recipe-base-select").selectOption("cappuccino");
      await page.locator("#recipe-volume-select").selectOption("300 ml");
      await page.locator("#recipe-milk-select").selectOption("oat");
      await page.locator("#recipe-shots-input").fill("2");
      await page.locator("#recipe-sugar-select").selectOption("none");
      await page.locator("#recipe-temperature-select").selectOption("standard");
      await page.locator("#recipe-submit-btn").click();

      await expect(page.getByTestId("recipe-modal")).toBeHidden();
      await expect(page.getByTestId("recipes-list")).toContainText("Овсяный капучино");
      await expect(page.getByTestId("recipes-list")).toContainText("Как обычно");

      // 1-click "Повторить как обычно" -> order count increments & 10s Undo toast appears
      const repeatUsualBtn = page.getByTestId("profile-repeat-usual-btn");
      await expect(repeatUsualBtn).toBeEnabled();
      await expect(repeatUsualBtn).toContainText("Повторить как обычно");
      await repeatUsualBtn.click();

      await expect(page.locator("#profile-order-count")).toHaveText("1");
      await expect(page.getByTestId("undo-toast")).toBeVisible();
      await expect(page.getByTestId("undo-order-btn")).toBeVisible();

      // Click Undo within 10s -> order count rolls back to 0
      await page.getByTestId("undo-order-btn").click();
      await expect(page.getByTestId("undo-toast")).toBeHidden();
      await expect(page.locator("#profile-order-count")).toHaveText("0");
      await expect(page.getByTestId("orders-history-list")).toContainText("Активных заказов пока нет");
    } finally {
      await context.close();
    }
  },
);

test(
  "NFR-002 real browser responsive layout (768x1024, 1366x768) and >= 44px touch targets audit",
  async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 768, height: 1024 } });
    const page = await context.newPage();

    try {
      await page.goto(baseUrl);
      await expect(page.getByTestId("login-overlay")).toBeVisible();

      // Verify zero horizontal overflow & >= 44px controls on Login view at 768x1024
      const loginOverflow768 = await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      );
      expect(loginOverflow768, "Login screen must not overflow horizontally at 768x1024").toBe(true);

      await assertTouchTargetAtLeast44(page.locator("#login-role-barista"), "login-role-barista");
      await assertTouchTargetAtLeast44(page.locator("#login-role-admin"), "login-role-admin");
      await assertTouchTargetAtLeast44(page.locator("#login-pin"), "login-pin");
      await assertTouchTargetAtLeast44(page.locator("#login-submit-btn"), "login-submit-btn");

      // Log in and prepare a guest + recipe so workspace & profile controls are all visible
      await page.locator("#login-pin").fill("1234");
      await page.locator("#login-submit-btn").click();
      await expect(page.locator("#app-shell")).toBeVisible();
      await expect(page.locator('#cafe-select option[value="1"]')).toBeAttached();
      await page.getByTestId("cafe-select").selectOption("1");

      const custRes = await page.request.post(`${baseUrl}/api/customers`, {
        data: {
          name: "Алексей Адаптивный",
          phone: "+79994445566",
          notes: "Проверка таргетов 44px",
          consent_accepted: true,
          consent_version: "v1.0-152fz",
          cafe_id: 1,
        },
      });
      expect(custRes.status()).toBe(201);
      const created = (await custRes.json()) as { customer: { id: number } };

      const recipeRes = await page.request.post(
        `${baseUrl}/api/customers/${created.customer.id}/recipes`,
        {
          data: {
            name: "Двойной американо",
            base: "americano",
            volume: "300 ml",
            milk: "none",
            shots: 2,
            sugar: "none",
            temperature: "standard",
            is_usual: true,
          },
        },
      );
      expect(recipeRes.status()).toBe(201);

      // Search guest and open profile in UI
      await page.getByTestId("search-input").fill("5566");
      await page.locator("#search-btn").click();
      const openProfileBtn = page.locator('button[data-action="open-profile"]').first();
      await expect(openProfileBtn).toBeVisible();
      await openProfileBtn.click();
      await expect(page.getByTestId("customer-profile-panel")).toBeVisible();

      const primaryControls: Array<[string, Locator]> = [
        ["cafe-select", page.getByTestId("cafe-select")],
        ["logout-btn", page.getByTestId("logout-btn")],
        ["open-register-btn", page.getByTestId("open-register-btn")],
        ["search-input", page.getByTestId("search-input")],
        ["search-btn", page.locator("#search-btn")],
        ["search-repeat-usual", page.locator('button[data-action="repeat-usual"]').first()],
        ["search-open-profile", openProfileBtn],
        ["profile-repeat-usual-btn", page.getByTestId("profile-repeat-usual-btn")],
        ["edit-customer-btn", page.locator("#edit-customer-btn")],
        ["share-qr-btn", page.getByTestId("share-qr-btn")],
        ["add-recipe-btn", page.getByTestId("add-recipe-btn")],
        ["recipe-repeat-btn", page.locator('button[data-action="repeat-recipe"]').first()],
      ];

      for (const viewport of [
        { width: 768, height: 1024 },
        { width: 1366, height: 768 },
      ]) {
        await page.setViewportSize(viewport);
        const noOverflow = await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        );
        expect(
          noOverflow,
          `Workspace must have zero horizontal overflow at ${viewport.width}x${viewport.height}`,
        ).toBe(true);

        for (const [label, locator] of primaryControls) {
          await assertTouchTargetAtLeast44(
            locator,
            `${label} @ ${viewport.width}x${viewport.height}`,
          );
        }
      }
    } finally {
      await context.close();
    }
  },
);

test(
  "REQ-007 AC-007.1 AC-007.2 AC-007.3 NFR-002 NFR-003 customer /my/:token mobile (360x800) zero PII and read-only",
  async ({ browser }) => {
    // Seed a guest with sensitive phone, internal notes, recipe, and an order via Barista API
    const staffContext = await browser.newContext();
    let shareToken = "";

    try {
      const loginRes = await staffContext.request.post(`${baseUrl}/api/auth/login`, {
        data: { role: "barista", pin: "1234" },
      });
      expect(loginRes.status()).toBe(200);

      const createCustRes = await staffContext.request.post(`${baseUrl}/api/customers`, {
        data: {
          name: "Ольга Публичная",
          phone: "+79998887766",
          notes: "SECRET_INTERNAL_BARISTA_NOTE_PII",
          consent_accepted: true,
          consent_version: "v1.0-152fz",
          cafe_id: 1,
        },
      });
      expect(createCustRes.status()).toBe(201);
      const custJson = (await createCustRes.json()) as {
        customer: { id: number; share_token: string };
      };
      shareToken = custJson.customer.share_token;

      const recipeRes = await staffContext.request.post(
        `${baseUrl}/api/customers/${custJson.customer.id}/recipes`,
        {
          data: {
            name: "Карамельный раф",
            base: "raf",
            volume: "300 ml",
            milk: "regular",
            shots: 1,
            syrup: "caramel",
            sugar: "none",
            temperature: "standard",
            toppings: "cinnamon",
            custom_notes: "немного тёплой пенки",
            is_favorite: true,
            is_usual: true,
          },
        },
      );
      expect(recipeRes.status()).toBe(201);

      const orderRes = await staffContext.request.post(
        `${baseUrl}/api/customers/${custJson.customer.id}/usual-order`,
        { data: { cafe_id: 1 } },
      );
      expect(orderRes.status()).toBe(201);
    } finally {
      await staffContext.close();
    }

    // Open unauthenticated mobile browser at 360x800
    const guestContext = await browser.newContext({ viewport: { width: 360, height: 800 } });
    const guestPage = await guestContext.newPage();

    try {
      const validRes = await guestPage.goto(`${baseUrl}/my/${encodeURIComponent(shareToken)}`);
      expect(validRes).not.toBeNull();
      expect(validRes!.status()).toBe(200);

      await expect(guestPage.locator("h1")).toContainText("Ольга Публичная");
      await expect(guestPage.locator("body")).toContainText("Карамельный раф");
      await expect(guestPage.locator("body")).toContainText("Как обычно");

      const noOverflowValid = await guestPage.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      );
      expect(noOverflowValid, "/my/:token must have zero horizontal overflow at 360x800").toBe(
        true,
      );

      // Strictly read-only: zero interactive form/input/button/select controls
      const interactiveControls = await guestPage
        .locator("form, input, button, select, textarea")
        .count();
      expect(interactiveControls).toBe(0);

      // Strictly zero PII leak (phone, internal notes, order history, share_token)
      const bodyText = await guestPage.locator("body").innerText();
      const fullHtml = await guestPage.content();
      for (const secret of [
        "+79998887766",
        "79998887766",
        "9998887766",
        "SECRET_INTERNAL_BARISTA_NOTE_PII",
        "Чистые пруды",
      ]) {
        expect(bodyText).not.toContain(secret);
        expect(fullHtml).not.toContain(secret);
      }

      // Invalid / revoked / nonexistent token returns HTTP 404 with neutral message
      const notFoundRes = await guestPage.goto(`${baseUrl}/my/nonexistent`);
      expect(notFoundRes).not.toBeNull();
      expect(notFoundRes!.status()).toBe(404);
      await expect(guestPage.locator("h1")).toContainText("Ссылка не найдена");

      const noOverflow404 = await guestPage.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      );
      expect(noOverflow404).toBe(true);
      expect(await guestPage.locator("form, input, button, select, textarea").count()).toBe(0);
    } finally {
      await guestContext.close();
    }
  },
);
