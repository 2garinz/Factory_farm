// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const PUBLIC_DIR = path.resolve(process.cwd(), "src/public");

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

describe("Customer Read-Only /my/:token Page (REQ-005, REQ-007, NFR-002, NFR-003)", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__COFFEE_MEMORY_MANUAL_BOOT__ = true;
    const html = readFileSync(path.join(PUBLIC_DIR, "my.html"), "utf-8");
    document.open();
    document.write(html);
    document.close();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("REQ-007 REQ-005 AC-007.1 AC-005.2 renders only customer name and deterministically sorted recipes with zero PII or mutating controls", async () => {
    const fetchMock = vi.fn(async (url: RequestInfo | URL) => {
      expect(String(url)).toBe("/api/public/share/valid_token_abcdef1234567890");
      return jsonResponse({
        customer_name: "Екатерина Волкова",
        phone_normalized: "+79010000001", // Defensive test: even if extra fields existed, UI must NEVER render them
        notes: "Внутренняя секретная заметка бариста",
        orders: [{ id: 999, cafe_name: "Секретный заказ" }],
        recipes: [
          {
            id: 3,
            name: "Обычный фильтр",
            base: "filter",
            volume: "300 ml",
            milk: "none",
            shots: 1,
            syrup: "none",
            sugar: "none",
            temperature: "standard",
            toppings: "none",
            custom_notes: "",
            is_favorite: false,
            is_usual: false,
            updated_at: "2026-12-01T10:00:00.000Z",
          },
          {
            id: 2,
            name: "Избранный латте",
            base: "latte",
            volume: "300 ml",
            milk: "almond",
            shots: 1,
            syrup: "vanilla",
            sugar: "none",
            temperature: "warm",
            toppings: "none",
            custom_notes: "без пенки",
            is_favorite: true,
            is_usual: false,
            updated_at: "2026-12-05T10:00:00.000Z",
          },
          {
            id: 1,
            name: "Мой утренний капучино",
            base: "cappuccino",
            volume: "300 ml",
            milk: "oat",
            shots: 2,
            syrup: "none",
            sugar: "none",
            temperature: "standard",
            toppings: "cinnamon",
            custom_notes: "корица сверху",
            is_favorite: true,
            is_usual: true,
            updated_at: "2026-11-20T10:00:00.000Z",
          },
        ],
      });
    });

    const mod = await import("../../src/public/my.js");
    await mod.bootCustomerView({
      fetchImpl: fetchMock as unknown as typeof fetch,
      pathname: "/my/valid_token_abcdef1234567890",
      search: "",
    });

    const content = document.querySelector<HTMLElement>("#share-content")!;
    const notFound = document.querySelector<HTMLElement>("#share-not-found")!;
    expect(content.hidden).toBe(false);
    expect(notFound.hidden).toBe(true);

    // Displays guest name & sorted recipes
    expect(document.querySelector("#share-customer-name")!.textContent).toContain("Екатерина Волкова");
    const cards = Array.from(document.querySelectorAll<HTMLElement>('[data-testid="share-recipe-card"]'));
    expect(cards.length).toBe(3);
    expect(cards[0].textContent).toContain("Мой утренний капучино");
    expect(cards[0].textContent).toContain("Как обычно");
    expect(cards[1].textContent).toContain("Избранный латте");
    expect(cards[1].textContent).toContain("Избранный");
    expect(cards[2].textContent).toContain("Обычный фильтр");

    // Zero PII & zero mutating DOM controls
    const bodyText = document.body.textContent ?? "";
    expect(bodyText).not.toContain("+79010000001");
    expect(bodyText).not.toContain("Внутренняя секретная заметка бариста");
    expect(bodyText).not.toContain("Секретный заказ");
    expect(document.querySelectorAll("form, input, textarea, select, button").length).toBe(0);
  });

  it("REQ-007 AC-007.2 shows neutral 404 screen when token is revoked, missing, or returns 404", async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ error: "Not found", code: "NOT_FOUND" }, 404));

    const mod = await import("../../src/public/my.js");
    await mod.bootCustomerView({
      fetchImpl: fetchMock as unknown as typeof fetch,
      pathname: "/my/revoked_token_000",
      search: "",
    });

    const content = document.querySelector<HTMLElement>("#share-content")!;
    const notFound = document.querySelector<HTMLElement>("#share-not-found")!;
    expect(content.hidden).toBe(true);
    expect(notFound.hidden).toBe(false);
    expect(notFound.textContent).toContain("Ссылка недействительна или отозвана");
  });

  it("REQ-007 AC-007.2 shows neutral state without API fetch when no token is present in URL", async () => {
    const fetchMock = vi.fn();
    const mod = await import("../../src/public/my.js");
    await mod.bootCustomerView({
      fetchImpl: fetchMock as unknown as typeof fetch,
      pathname: "/my",
      search: "",
    });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(document.querySelector<HTMLElement>("#share-not-found")!.hidden).toBe(false);
    expect(document.querySelector<HTMLElement>("#share-not-found")!.textContent).toContain("Ссылка недействительна или отозвана");
  });

  it("REQ-007 NFR-003 escapes XSS payloads in customer_name and recipes", async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({
        customer_name: '<script>window.__pwned=1</script>Иван',
        recipes: [
          {
            name: '<img src=x onerror="alert(1)">Раф',
            base: "raf",
            volume: "300 ml",
            milk: "regular",
            shots: 1,
            syrup: "vanilla",
            sugar: "none",
            temperature: "standard",
            toppings: "none",
            custom_notes: '<svg onload="alert(2)">тест</svg>',
            is_favorite: false,
            is_usual: true,
          },
        ],
      }),
    );

    const mod = await import("../../src/public/my.js");
    await mod.bootCustomerView({
      fetchImpl: fetchMock as unknown as typeof fetch,
      pathname: "/my",
      search: "?token=safe_query_token_1234",
    });

    expect(document.querySelectorAll("#share-content script, #share-content img, #share-content svg").length).toBe(0);
    expect(document.querySelector("#share-customer-name")!.textContent).toContain("Иван");
  });

  it("NFR-002 includes mobile viewport meta and responsive 360px-1440px rules", () => {
    const html = readFileSync(path.join(PUBLIC_DIR, "my.html"), "utf-8");
    const css = readFileSync(path.join(PUBLIC_DIR, "styles.css"), "utf-8");

    expect(html).toContain('name="viewport"');
    expect(html).toContain("width=device-width");
    expect(css).toMatch(/overflow-x\s*:\s*hidden/);
    expect(css).toMatch(/360px|max-width/);
  });
});
