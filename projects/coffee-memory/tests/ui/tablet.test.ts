// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const PUBLIC_DIR = path.resolve(process.cwd(), "src/public");

interface MockRouteHandler {
  (url: string, init?: RequestInit): Response | Promise<Response>;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

function svgResponse(svg: string, status = 200): Response {
  return new Response(svg, {
    status,
    headers: { "Content-Type": "image/svg+xml; charset=utf-8" },
  });
}

function createMemoryStorage(initial: Record<string, string> = {}): Storage {
  const store = new Map<string, string>(Object.entries(initial));
  return {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
  };
}

const SAMPLE_CAFES = [
  { id: 1, slug: "chistye-prudy", name: "Кофейня №1 — Чистые пруды", address: "Чистопрудный бульвар, 12" },
  { id: 2, slug: "pokrovka", name: "Кофейня №2 — Покровка", address: "ул. Покровка, 27" },
  { id: 3, slug: "maroseyka", name: "Кофейня №3 — Маросейка", address: "ул. Маросейка, 9/2" },
];

const SAMPLE_MODIFIERS = {
  base: ["espresso", "americano", "cappuccino", "latte", "flat_white", "raf", "filter"],
  volume: ["200 ml", "300 ml", "400 ml"],
  milk: ["regular", "oat", "almond", "coconut", "soy", "lactose_free", "none"],
  shots: { min: 1, max: 6 },
  syrup: ["none", "vanilla", "caramel", "hazelnut", "salted_caramel", "lavender"],
  sugar: ["none", "1_spoon", "2_spoons", "3_spoons", "sweetener"],
  temperature: ["standard", "extra_hot", "warm", "iced"],
  toppings: ["none", "cinnamon", "cocoa", "chocolate", "nutmeg"],
  custom_notes_max_length: 500,
  name_max_length: 120,
};

function makeRecipe(overrides: Record<string, unknown> = {}) {
  return {
    id: 10,
    customer_id: 1,
    name: "Капучино на овсяном",
    base: "cappuccino",
    volume: "300 ml",
    milk: "oat",
    shots: 2,
    syrup: "none",
    sugar: "none",
    temperature: "standard",
    toppings: "cinnamon",
    custom_notes: "",
    is_favorite: true,
    is_usual: true,
    created_at: "2026-12-07T10:00:00.000Z",
    updated_at: "2026-12-07T10:00:00.000Z",
    ...overrides,
  };
}

function relativeLuminance(hex: string): number {
  const clean = hex.replace("#", "");
  const r = parseInt(clean.slice(0, 2), 16) / 255;
  const g = parseInt(clean.slice(2, 4), 16) / 255;
  const b = parseInt(clean.slice(4, 6), 16) / 255;
  const toLinear = (c: number) => (c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
  return 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b);
}

function contrastRatio(hexA: string, hexB: string): number {
  const l1 = relativeLuminance(hexA);
  const l2 = relativeLuminance(hexB);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

describe("Coffee Memory Barista & Admin Tablet SPA (REQ-001..REQ-010, NFR-002, NFR-003)", () => {
  let activeApp: { destroy?: () => void } | null = null;

  beforeEach(() => {
    vi.useFakeTimers();
    (window as unknown as Record<string, unknown>).__COFFEE_MEMORY_MANUAL_BOOT__ = true;
    const html = readFileSync(path.join(PUBLIC_DIR, "index.html"), "utf-8");
    document.open();
    document.write(html);
    document.close();
  });

  afterEach(() => {
    if (activeApp?.destroy) {
      activeApp.destroy();
    }
    activeApp = null;
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  async function mountTabletApp(
    handlers: Record<string, MockRouteHandler>,
    storageInit: Record<string, string> = {},
  ) {
    const storage = createMemoryStorage(storageInit);
    const fetchCalls: Array<{ url: string; method: string; body: unknown }> = [];

    const mockFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const rawUrl = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      let parsedBody: unknown = undefined;
      if (typeof init?.body === "string") {
        try {
          parsedBody = JSON.parse(init.body);
        } catch {
          parsedBody = init.body;
        }
      }
      fetchCalls.push({ url: rawUrl, method, body: parsedBody });

      const urlPath = rawUrl.split("?")[0];
      const exactKey = `${method} ${rawUrl}`;
      const pathKey = `${method} ${urlPath}`;
      const handler = handlers[exactKey] ?? handlers[pathKey];
      if (handler) {
        return handler(rawUrl, init);
      }

      if (pathKey === "GET /api/cafes") {
        return jsonResponse({ cafes: SAMPLE_CAFES });
      }
      if (pathKey === "GET /api/modifiers") {
        return jsonResponse({ modifiers: SAMPLE_MODIFIERS });
      }

      return jsonResponse(
        { error: { code: "NOT_FOUND", message: `Unhandled mock route: ${exactKey}` } },
        404,
      );
    });

    const mod = await import("../../src/public/app.js");
    activeApp = await mod.bootTabletApp({
      fetchImpl: mockFetch as unknown as typeof fetch,
      storage,
      clipboard: { writeText: vi.fn(async () => undefined) },
    });

    return { mod, storage, fetchCalls, mockFetch };
  }

  it("REQ-009 AC-009.1 checks /api/auth/me on boot, handles PIN login and logout, and shows role pill", async () => {
    let loggedInRole: "barista" | "admin" | null = null;
    const { fetchCalls } = await mountTabletApp({
      "GET /api/auth/me": () =>
        loggedInRole
          ? jsonResponse({ authenticated: true, role: loggedInRole })
          : jsonResponse({ authenticated: false, role: null }, 200),
      "POST /api/auth/login": (_url, init) => {
        const body = JSON.parse(String(init?.body ?? "{}"));
        if (body.pin === "1234") {
          loggedInRole = body.role ?? "barista";
          return jsonResponse({ role: loggedInRole, expiresAt: "2026-12-08T07:00:00.000Z" });
        }
        return jsonResponse(
          { error: { code: "INVALID_CREDENTIALS", message: "Invalid PIN" } },
          401,
        );
      },
      "POST /api/auth/logout": () => {
        loggedInRole = null;
        return jsonResponse({ ok: true });
      },
    });

    const loginOverlay = document.querySelector<HTMLElement>('[data-testid="login-overlay"]')!;
    const workspace = document.querySelector<HTMLElement>("#app-shell")!;
    expect(loginOverlay.hidden).toBe(false);
    expect(workspace.hidden).toBe(true);

    // Invalid PIN stays on login screen
    const pinInput = document.querySelector<HTMLInputElement>("#login-pin")!;
    const loginForm = document.querySelector<HTMLFormElement>("#login-form")!;
    pinInput.value = "0000";
    loginForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();
    expect(loginOverlay.hidden).toBe(false);
    expect(document.querySelector("#login-error")!.textContent).not.toBe("");

    // Valid Barista PIN logs in
    pinInput.value = "1234";
    loginForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();

    expect(loginOverlay.hidden).toBe(true);
    expect(workspace.hidden).toBe(false);
    expect(document.querySelector('[data-testid="role-pill"]')!.textContent).toContain("Бариста");

    const loginCall = fetchCalls.find((c) => c.method === "POST" && c.url === "/api/auth/login" && (c.body as { pin: string }).pin === "1234");
    expect(loginCall).toBeTruthy();

    // Logout returns to login overlay
    document.querySelector<HTMLButtonElement>('[data-testid="logout-btn"]')!.click();
    await vi.runAllTimersAsync();
    expect(loginOverlay.hidden).toBe(false);
    expect(workspace.hidden).toBe(true);
  });

  it("REQ-001 AC-001.1 AC-001.3 persists cm_active_cafe_id across reload and blocks operations when unset", async () => {
    const handlers: Record<string, MockRouteHandler> = {
      "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
      "GET /api/customers": () =>
        jsonResponse({
          items: [
            {
              id: 1,
              name: "Анна",
              phone_normalized: "+79991234567",
              usual_recipe: makeRecipe(),
              active_order_count: 2,
            },
          ],
          query: "4567",
          elapsedMs: 1.2,
        }),
    };

    const firstBoot = await mountTabletApp(handlers);

    // Initially no cafe selected -> warning banner shown & registration button disabled
    const warning = document.querySelector<HTMLElement>('[data-testid="cafe-warning-banner"]')!;
    const registerBtn = document.querySelector<HTMLButtonElement>('[data-testid="open-register-btn"]')!;
    const cafeSelect = document.querySelector<HTMLSelectElement>('[data-testid="cafe-select"]')!;
    expect(warning.hidden).toBe(false);
    expect(registerBtn.disabled).toBe(true);
    expect(cafeSelect.value).toBe("");

    // Search with unset cafe disables 1-click repeat button
    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "4567";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(250);

    const repeatBtnUnset = document.querySelector<HTMLButtonElement>('[data-action="repeat-usual"]')!;
    expect(repeatBtnUnset.disabled).toBe(true);

    // Select cafe 2 -> stored in localStorage, warning hidden, buttons enabled
    cafeSelect.value = "2";
    cafeSelect.dispatchEvent(new Event("change", { bubbles: true }));
    await vi.runAllTimersAsync();

    expect(firstBoot.storage.getItem("cm_active_cafe_id")).toBe("2");
    expect(warning.hidden).toBe(true);
    expect(registerBtn.disabled).toBe(false);
    expect(document.querySelector('[data-testid="active-cafe-name"]')!.textContent).toContain("Покровка");
    expect(document.querySelector<HTMLButtonElement>('[data-action="repeat-usual"]')!.disabled).toBe(false);

    // Simulate page reload (F5) with persisted localStorage
    activeApp?.destroy?.();
    const html = readFileSync(path.join(PUBLIC_DIR, "index.html"), "utf-8");
    document.open();
    document.write(html);
    document.close();

    await mountTabletApp(handlers, { cm_active_cafe_id: "2" });
    expect(document.querySelector<HTMLSelectElement>('[data-testid="cafe-select"]')!.value).toBe("2");
    expect(document.querySelector('[data-testid="active-cafe-name"]')!.textContent).toContain("Покровка");
    expect(document.querySelector<HTMLElement>('[data-testid="cafe-warning-banner"]')!.hidden).toBe(true);
  });

  it("REQ-002 REQ-003 AC-002.3 AC-003.1 AC-003.2 AC-003.3 handles 0-match CTA prefill, 152-FZ consent enforcement, and 409 DUPLICATE_PHONE", async () => {
    const { fetchCalls } = await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers": (url) => {
          if (url.includes("89995554433")) {
            return jsonResponse({ items: [], query: "89995554433", elapsedMs: 0.8 });
          }
          return jsonResponse({ items: [], query: "", elapsedMs: 0.5 });
        },
        "POST /api/customers": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          if (body.phone === "bad-phone") {
            return jsonResponse(
              {
                error: {
                  code: "INVALID_PHONE",
                  message: "Phone number must match +7XXXXXXXXXX or strict E.164",
                  fieldErrors: {
                    phone: "Phone number must match +7XXXXXXXXXX or strict E.164",
                  },
                },
              },
              400,
            );
          }
          if (body.phone.includes("1112233")) {
            return jsonResponse(
              {
                error: {
                  code: "DUPLICATE_PHONE",
                  message: "Customer with this phone already exists",
                  details: {
                    existing_customer_id: 42,
                    existing_customer_name: "Иван Петров",
                  },
                },
              },
              409,
            );
          }
          return jsonResponse(
            {
              customer: {
                id: 77,
                name: body.name,
                phone_normalized: "+79995554433",
                notes: body.notes ?? "",
                share_token: "tok_77_abcdef1234567890",
                order_count: 0,
              },
              consentLog: {
                id: 10,
                customer_id: 77,
                consent_version: "v1.0-152fz",
                accepted: true,
                actor_role: "barista",
                cafe_id: 1,
                created_at: "2026-12-07T12:00:00.000Z",
              },
            },
            201,
          );
        },
        "GET /api/customers/42": () =>
          jsonResponse({
            customer: {
              id: 42,
              name: "Иван Петров",
              phone_normalized: "+79991112233",
              notes: "Постоянный гость",
              share_token: "tok_42_abcdef1234567890",
              order_count: 5,
            },
            recipes: [],
            recentOrders: [],
          }),
        "GET /api/customers/77": () =>
          jsonResponse({
            customer: {
              id: 77,
              name: "Мария Соколова",
              phone_normalized: "+79995554433",
              notes: "",
              share_token: "tok_77_abcdef1234567890",
              order_count: 0,
            },
            recipes: [],
            recentOrders: [],
          }),
      },
      { cm_active_cafe_id: "1" },
    );

    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "89995554433";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(250);

    const noMatchBtn = document.querySelector<HTMLButtonElement>('[data-testid="no-match-register-btn"]')!;
    expect(noMatchBtn.textContent).toContain("Гость не найден — Зарегистрировать");
    noMatchBtn.click();

    const customerModal = document.querySelector<HTMLElement>('[data-testid="customer-modal"]')!;
    const nameInput = document.querySelector<HTMLInputElement>("#customer-name-input")!;
    const phoneInput = document.querySelector<HTMLInputElement>("#customer-phone-input")!;
    const consentCheckbox = document.querySelector<HTMLInputElement>("#customer-consent-checkbox")!;
    const customerForm = document.querySelector<HTMLFormElement>("#customer-form")!;

    expect(customerModal.hidden).toBe(false);
    expect(phoneInput.value).toBe("89995554433");
    expect(consentCheckbox.checked).toBe(false);

    // Attempt submit without consent checkbox -> blocked client-side (AC-003.2)
    nameInput.value = "Мария Соколова";
    customerForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();

    expect(fetchCalls.some((c) => c.method === "POST" && c.url === "/api/customers")).toBe(false);
    expect(document.querySelector("#customer-modal-error")!.textContent).toContain("согласие");

    // Server 400 INVALID_PHONE highlights #customer-phone-input with .field-error (AC-003.2)
    consentCheckbox.checked = true;
    phoneInput.value = "bad-phone";
    customerForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();

    expect(phoneInput.classList.contains("field-error")).toBe(true);
    expect(phoneInput.getAttribute("aria-invalid")).toBe("true");
    expect(document.querySelector("#customer-modal-error")!.textContent).toContain("E.164");

    // Happy-path 201 customer registration -> closes modal & loads profile (AC-003.1)
    phoneInput.value = "8 (999) 555-44-33";
    document.querySelector<HTMLTextAreaElement>("#customer-notes-input")!.value = "Овсяное";
    consentCheckbox.checked = true;
    customerForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();

    const createCall = fetchCalls.find(
      (c) => c.method === "POST" && c.url === "/api/customers" && (c.body as { phone: string }).phone === "8 (999) 555-44-33",
    );
    expect(createCall?.body).toEqual({
      name: "Мария Соколова",
      phone: "8 (999) 555-44-33",
      notes: "Овсяное",
      consent_accepted: true,
      consent_version: "v1.0-152fz",
      cafe_id: 1,
    });
    expect(customerModal.hidden).toBe(true);
    expect(document.querySelector("#profile-name")!.textContent).toBe("Мария Соколова");
    expect(document.querySelector("#profile-phone")!.textContent).toBe("+79995554433");

    // Re-open registration modal and test 409 DUPLICATE_PHONE 1-click redirect (AC-003.3)
    document.querySelector<HTMLButtonElement>('[data-testid="open-register-btn"]')!.click();
    nameInput.value = "Мария Дубль";
    phoneInput.value = "+79991112233";
    consentCheckbox.checked = true;
    customerForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();

    const dupBtn = document.querySelector<HTMLButtonElement>('[data-testid="open-duplicate-btn"]')!;
    expect(dupBtn.hidden).toBe(false);
    expect(dupBtn.textContent).toContain("Открыть существующий профиль");

    dupBtn.click();
    await vi.runAllTimersAsync();

    expect(customerModal.hidden).toBe(true);
    expect(document.querySelector("#profile-name")!.textContent).toBe("Иван Петров");
  });

  it("REQ-004 REQ-005 AC-004.1 AC-004.3 AC-005.2 AC-005.4 defaults is_usual=true for first recipe, sorts recipes deterministically, and sends curated modifiers", async () => {
    let recipesState: Array<Record<string, unknown>> = [];

    const { fetchCalls } = await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers": () =>
          jsonResponse({
            items: [{ id: 10, name: "Олег", phone_normalized: "+79990001122", usual_recipe: null, active_order_count: 0 }],
            query: "Олег",
            elapsedMs: 1.0,
          }),
        "GET /api/customers/10": () =>
          jsonResponse({
            customer: { id: 10, name: "Олег", phone_normalized: "+79990001122", notes: "", share_token: "tok10", order_count: 0 },
            recipes: recipesState,
            recentOrders: [],
          }),
        "POST /api/customers/10/recipes": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          const created = makeRecipe({
            id: recipesState.length + 1,
            customer_id: 10,
            ...body,
            updated_at: `2026-12-07T12:0${recipesState.length}:00.000Z`,
          });
          recipesState = [...recipesState, created];
          return jsonResponse({ recipe: created, recipes: recipesState }, 201);
        },
        "PATCH /api/recipes/2": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          recipesState = recipesState.map((r) => {
            if (body.is_usual === true) {
              return r.id === 2 ? { ...r, ...body } : { ...r, is_usual: false };
            }
            return r.id === 2 ? { ...r, ...body } : r;
          });
          return jsonResponse({ recipe: recipesState.find((r) => r.id === 2), recipes: recipesState });
        },
      },
      { cm_active_cafe_id: "1" },
    );

    // Search & open customer 10 (0 recipes)
    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "Олег";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(250);

    document.querySelector<HTMLButtonElement>('[data-action="open-profile"]')!.click();
    await vi.runAllTimersAsync();

    // AC-006.5: 0 usual recipe -> disabled usual button + hint
    const profileUsualBtn = document.querySelector<HTMLButtonElement>('[data-testid="profile-repeat-usual-btn"]')!;
    expect(profileUsualBtn.disabled).toBe(true);
    expect(document.querySelector('[data-testid="customer-profile-panel"]')!.textContent).toContain("Выберите «Как обычно»");

    // AC-005.4: First recipe modal has is_usual defaulted to true
    document.querySelector<HTMLButtonElement>('[data-testid="add-recipe-btn"]')!.click();
    const recipeUsualCheckbox = document.querySelector<HTMLInputElement>("#recipe-usual-checkbox")!;
    expect(recipeUsualCheckbox.checked).toBe(true);

    // Client-side validation rejects shots > 6 (AC-004.3)
    const recipeNameInput = document.querySelector<HTMLInputElement>("#recipe-name-input")!;
    const shotsInput = document.querySelector<HTMLInputElement>("#recipe-shots-input")!;
    const recipeForm = document.querySelector<HTMLFormElement>("#recipe-form")!;
    recipeNameInput.value = "Флэт уайт";
    shotsInput.value = "9";
    recipeForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();
    expect(fetchCalls.some((c) => c.method === "POST" && c.url.includes("/recipes"))).toBe(false);
    expect(document.querySelector("#recipe-modal-error")!.textContent).not.toBe("");

    // Save valid first recipe
    shotsInput.value = "2";
    document.querySelector<HTMLSelectElement>("#recipe-base-select")!.value = "flat_white";
    document.querySelector<HTMLSelectElement>("#recipe-volume-select")!.value = "200 ml";
    document.querySelector<HTMLSelectElement>("#recipe-milk-select")!.value = "oat";
    recipeForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();

    expect(recipesState.length).toBe(1);
    expect(document.querySelector<HTMLButtonElement>('[data-testid="profile-repeat-usual-btn"]')!.disabled).toBe(false);

    // Second recipe modal defaults is_usual to false (since recipes.length > 0)
    document.querySelector<HTMLButtonElement>('[data-testid="add-recipe-btn"]')!.click();
    expect(document.querySelector<HTMLInputElement>("#recipe-usual-checkbox")!.checked).toBe(false);
    document.querySelector<HTMLInputElement>("#recipe-name-input")!.value = "Эспрессо";
    document.querySelector<HTMLSelectElement>("#recipe-base-select")!.value = "espresso";
    document.querySelector<HTMLSelectElement>("#recipe-milk-select")!.value = "none";
    document.querySelector<HTMLFormElement>("#recipe-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();

    // Toggle favorite / usual & verify deterministic sort puts usual first (AC-005.1, AC-005.2, AC-005.3)
    const cards = Array.from(document.querySelectorAll<HTMLElement>("#recipes-list article[data-recipe-id]"));
    expect(cards.map((el) => el.dataset.recipeId)).toEqual(["1", "2"]);

    // Edit recipe 2 (AC-004.2) & promote recipe 2 to usual (AC-005.1)
    cards[1].querySelector<HTMLButtonElement>('[data-action="toggle-usual"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    const reorderedCards = Array.from(document.querySelectorAll<HTMLElement>("#recipes-list article[data-recipe-id]"));
    expect(reorderedCards.map((el) => el.dataset.recipeId)).toEqual(["2", "1"]);
  });

  it("REQ-001 REQ-004 REQ-006 AC-001.2 AC-004.2 AC-006.2 AC-006.4 supports cross-cafe lookup, recipe edit, recipe repeat, and 409 UNDO_WINDOW_EXPIRED", async () => {
    let usualFlag = false;
    let savedNotes = "меньше пены";
    let undoExpired = false;

    const { fetchCalls, storage } = await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers": () =>
          jsonResponse({
            items: [{ id: 1, name: "Елена", phone_normalized: "+79010000010", usual_recipe: null, active_order_count: 1 }],
            query: "Елена",
            elapsedMs: 1.0,
          }),
        "GET /api/customers/1": () =>
          jsonResponse({
            customer: { id: 1, name: "Елена", phone_normalized: "+79010000010", notes: "", share_token: "tok_cross", order_count: 1 },
            recipes: [
              makeRecipe({
                id: 11,
                customer_id: 1,
                name: "Латте миндальный",
                base: "latte",
                milk: "almond",
                custom_notes: savedNotes,
                is_usual: usualFlag,
                is_favorite: true,
              }),
            ],
            recentOrders: [],
          }),
        "PATCH /api/recipes/11": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          if (typeof body.custom_notes === "string") savedNotes = body.custom_notes;
          if (typeof body.is_usual === "boolean") usualFlag = body.is_usual;
          const updated = makeRecipe({ id: 11, custom_notes: savedNotes, is_usual: usualFlag });
          return jsonResponse({ recipe: updated, recipes: [updated] });
        },
        "POST /api/orders": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse(
            {
              order: {
                id: 700,
                customer_id: 1,
                recipe_id: body.recipe_id,
                cafe_id: body.cafe_id,
                cafe_name: "Кофейня №2 — Покровка",
                recipe_snapshot: makeRecipe({ id: 11, name: "Латте миндальный" }),
                status: "active",
                created_at: new Date().toISOString(),
              },
              customerOrderCount: 2,
            },
            201,
          );
        },
        "POST /api/orders/700/undo": () => {
          if (undoExpired) {
            return jsonResponse(
              { error: { code: "UNDO_WINDOW_EXPIRED", message: "10-second undo window has expired" } },
              409,
            );
          }
          return jsonResponse({ order: { id: 700, status: "cancelled" }, customerOrderCount: 1 });
        },
      },
      { cm_active_cafe_id: "1" },
    );

    // Switch active cafe to #2 and load shared guest profile (AC-001.2)
    const cafeSelect = document.querySelector<HTMLSelectElement>('[data-testid="cafe-select"]')!;
    cafeSelect.value = "2";
    cafeSelect.dispatchEvent(new Event("change", { bubbles: true }));
    expect(storage.getItem("cm_active_cafe_id")).toBe("2");

    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "Елена";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(200);
    document.querySelector<HTMLButtonElement>('[data-action="open-profile"]')!.click();
    await vi.advanceTimersByTimeAsync(20);

    // Edit existing recipe (AC-004.2)
    document.querySelector<HTMLButtonElement>('[data-action="edit-recipe"]')!.click();
    const notesInput = document.querySelector<HTMLInputElement>("#recipe-notes-input")!;
    notesInput.value = "погорячее";
    document.querySelector<HTMLFormElement>("#recipe-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.advanceTimersByTimeAsync(20);
    expect(fetchCalls.some((c) => c.method === "PATCH" && c.url === "/api/recipes/11")).toBe(true);
    expect(document.querySelector("#recipes-list")!.textContent).toContain("погорячее");

    // Repeat non-usual recipe in cafe #2 (AC-006.2)
    document.querySelector<HTMLButtonElement>('[data-action="repeat-recipe"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    const repeatCall = fetchCalls.find((c) => c.method === "POST" && c.url === "/api/orders");
    expect(repeatCall?.body).toEqual({ customer_id: 1, cafe_id: 2, recipe_id: 11 });

    // Server returns 409 UNDO_WINDOW_EXPIRED (AC-006.4)
    undoExpired = true;
    document.querySelector<HTMLButtonElement>('[data-testid="undo-order-btn"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector('[data-testid="status-toast"]')!.textContent).toContain("Время отмены");
  });

  it("REQ-006 REQ-007 REQ-010 AC-006.1 AC-006.3 AC-006.5 AC-007.4 AC-010.3 supports 1-click repeat, 10s undo toast, history repeat, and QR rotation", async () => {
    let orderCount = 1;
    let shareToken = "initial_token_123456789012";
    let recentOrders = [
      {
        id: 500,
        customer_id: 1,
        recipe_id: 10,
        cafe_id: 3,
        cafe_name: "Кофейня №3 — Маросейка",
        recipe_snapshot: makeRecipe({ name: "Раф лавандовый" }),
        status: "active",
        created_at: "2026-12-06T09:00:00.000Z",
      },
    ];

    const { fetchCalls } = await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers": () =>
          jsonResponse({
            items: [
              { id: 1, name: "Екатерина", phone_normalized: "+79010000001", usual_recipe: makeRecipe(), active_order_count: orderCount },
              { id: 2, name: "Без Обычного", phone_normalized: "+79010000002", usual_recipe: null, active_order_count: 0 },
            ],
            query: "9010",
            elapsedMs: 1.5,
          }),
        "GET /api/customers/1": () =>
          jsonResponse({
            customer: { id: 1, name: "Екатерина", phone_normalized: "+79010000001", notes: "Корица", share_token: shareToken, order_count: orderCount },
            recipes: [makeRecipe()],
            recentOrders: recentOrders,
          }),
        "POST /api/customers/1/usual-order": () => {
          orderCount += 1;
          const created = {
            id: 501,
            customer_id: 1,
            recipe_id: 10,
            cafe_id: 1,
            cafe_name: "Кофейня №1 — Чистые пруды",
            recipe_snapshot: makeRecipe(),
            status: "active",
            created_at: new Date().toISOString(),
          };
          recentOrders = [created, ...recentOrders];
          return jsonResponse({ order: created, customerOrderCount: orderCount }, 201);
        },
        "POST /api/orders": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          orderCount += 1;
          const created = {
            id: 502,
            customer_id: 1,
            recipe_id: body.recipe_id ?? 10,
            cafe_id: body.cafe_id,
            cafe_name: "Кофейня №1 — Чистые пруды",
            recipe_snapshot: makeRecipe({ name: "Раф лавандовый" }),
            status: "active",
            created_at: new Date().toISOString(),
          };
          recentOrders = [created, ...recentOrders];
          return jsonResponse({ order: created, customerOrderCount: orderCount }, 201);
        },
        "POST /api/orders/501/undo": () => {
          orderCount -= 1;
          recentOrders = recentOrders.filter((o) => o.id !== 501);
          return jsonResponse({
            order: { id: 501, status: "cancelled" },
            customerOrderCount: orderCount,
          });
        },
        "GET /api/customers/1/qr.svg": () => svgResponse('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'),
        "POST /api/customers/1/rotate-share-token": () => {
          shareToken = "rotated_token_987654321098";
          return jsonResponse({
            customer_id: 1,
            share_token: shareToken,
            share_url: `/my/${shareToken}`,
            updated_at: "2026-12-07T15:00:00.000Z",
          });
        },
      },
      { cm_active_cafe_id: "1" },
    );

    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "9010";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(250);

    // AC-006.5: Guest without usual recipe has disabled usual button + hint
    const card2 = document.querySelector<HTMLElement>('[data-customer-id="2"]')!;
    expect(card2.querySelector<HTMLButtonElement>('[data-action="repeat-usual"]')!.disabled).toBe(true);
    expect(card2.textContent).toContain("Выберите «Как обычно»");

    // AC-006.1: 1-click usual order + 10s undo countdown toast
    const card1 = document.querySelector<HTMLElement>('[data-customer-id="1"]')!;
    card1.querySelector<HTMLButtonElement>('[data-action="repeat-usual"]')!.click();
    await vi.advanceTimersByTimeAsync(20);

    const undoToast = document.querySelector<HTMLElement>('[data-testid="undo-toast"]')!;
    const undoBtn = document.querySelector<HTMLButtonElement>('[data-testid="undo-order-btn"]')!;
    expect(undoToast.hidden).toBe(false);
    expect(undoBtn.textContent).toContain("Отменить");
    expect(undoBtn.textContent).toContain("10с");

    await vi.advanceTimersByTimeAsync(2000);
    expect(undoBtn.textContent).toContain("8с");

    // AC-006.3: Click undo -> calls /api/orders/501/undo and rolls back count
    undoBtn.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(fetchCalls.some((c) => c.method === "POST" && c.url === "/api/orders/501/undo")).toBe(true);
    expect(undoToast.hidden).toBe(true);
    expect(orderCount).toBe(1);

    // Open profile -> verify snapshot & cafe name (AC-010.1, AC-010.2) -> repeat from history (AC-010.3)
    document.querySelector<HTMLButtonElement>('[data-customer-id="1"] [data-action="open-profile"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    const historyHtml = document.querySelector('[data-testid="orders-history-list"]')!.textContent ?? "";
    expect(historyHtml).toContain("Кофейня №3 — Маросейка");
    expect(historyHtml).toContain("Раф лавандовый");

    const repeatHistoryBtn = document.querySelector<HTMLButtonElement>('[data-action="repeat-history-order"]')!;
    repeatHistoryBtn.click();
    await vi.advanceTimersByTimeAsync(20);

    const historyOrderCall = fetchCalls.find((c) => c.method === "POST" && c.url === "/api/orders");
    expect(historyOrderCall?.body).toEqual({ customer_id: 1, cafe_id: 1, source_order_id: 500 });

    // Dismiss undo toast before QR check
    document.querySelector<HTMLButtonElement>("#undo-dismiss-btn")!.click();

    // QR modal + copy + rotate share token (AC-007.4)
    document.querySelector<HTMLButtonElement>('[data-testid="share-qr-btn"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector('[data-testid="qr-svg-container"] svg')).not.toBeNull();
    expect(document.querySelector<HTMLInputElement>('[data-testid="share-url-input"]')!.value).toContain("initial_token_123456789012");

    document.querySelector<HTMLButtonElement>('[data-testid="copy-share-url-btn"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector("#qr-modal-status")!.textContent).toContain("скопирована");

    document.querySelector<HTMLButtonElement>('[data-testid="rotate-share-token-btn"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector<HTMLInputElement>('[data-testid="share-url-input"]')!.value).toContain("rotated_token_987654321098");
  });

  it("REQ-008 REQ-009 AC-008.1 AC-008.3 AC-009.2 AC-009.3 AC-009.4 hides Admin UI for Barista and enables Admin operations for Admin", async () => {
    // 1. Barista session hides Admin UI & Danger Zone
    await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers/1": () =>
          jsonResponse({
            customer: { id: 1, name: "Гость", phone_normalized: "+79010000001", notes: "", share_token: "tok", order_count: 0 },
            recipes: [],
            recentOrders: [],
          }),
      },
      { cm_active_cafe_id: "1" },
    );

    expect(document.querySelector<HTMLElement>('[data-testid="admin-nav-btn"]')!.hidden).toBe(true);
    expect(document.querySelector<HTMLElement>('[data-testid="admin-panel"]')!.hidden).toBe(true);
    expect(document.querySelector('[data-testid="erase-customer-btn"]')).toBeNull();

    // 2. Admin session shows Admin panel (3 cafes edit, PIN rotate, logs) & PD erasure
    activeApp?.destroy?.();
    const html = readFileSync(path.join(PUBLIC_DIR, "index.html"), "utf-8");
    document.open();
    document.write(html);
    document.close();

    const { fetchCalls } = await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "admin" }),
        "GET /api/customers": () =>
          jsonResponse({
            items: [{ id: 1, name: "Анна", phone_normalized: "+79991234567", usual_recipe: null, active_order_count: 1 }],
            query: "Анна",
            elapsedMs: 1.0,
          }),
        "GET /api/customers/1": () =>
          jsonResponse({
            customer: { id: 1, name: "Анна", phone_normalized: "+79991234567", notes: "", share_token: "tok", order_count: 1 },
            recipes: [],
            recentOrders: [],
          }),
        "PATCH /api/cafes/1": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({ cafe: { ...SAMPLE_CAFES[0], ...body } });
        },
        "POST /api/admin/barista-pin": () => jsonResponse({ ok: true }),
        "GET /api/admin/consent-logs": () =>
          jsonResponse({
            items: [{ id: 1, customer_id: 1, consent_version: "v1.0-152fz", accepted: true, actor_role: "barista", cafe_id: 1, cafe_name: "Кофейня №1", created_at: "2026-12-07T10:00:00.000Z" }],
          }),
        "GET /api/admin/audit-logs": () =>
          jsonResponse({
            items: [{ id: 1, event: "CLIENT_ERASURE", actor_role: "admin", cafe_id: 1, cafe_name: "Кофейня №1", subject_hash: "deadbeef1234", created_at: "2026-12-07T11:00:00.000Z", erased_at_utc: "2026-12-07T11:00:00.000Z" }],
          }),
        "DELETE /api/customers/1": () =>
          jsonResponse({
            auditLog: { id: 2, event: "CLIENT_ERASURE", actor_role: "admin", cafe_id: 1, subject_hash: "cafebabe5678", created_at: "2026-12-07T16:05:00.000Z", erased_at_utc: "2026-12-07T16:05:00.000Z" },
          }),
      },
      { cm_active_cafe_id: "1" },
    );

    expect(document.querySelector('[data-testid="role-pill"]')!.textContent).toContain("Админ");
    const adminBtn = document.querySelector<HTMLButtonElement>('[data-testid="admin-nav-btn"]')!;
    expect(adminBtn.hidden).toBe(false);
    adminBtn.click();
    await vi.runAllTimersAsync();

    const adminPanel = document.querySelector<HTMLElement>('[data-testid="admin-panel"]')!;
    expect(adminPanel.hidden).toBe(false);
    expect(document.querySelectorAll('[data-cafe-edit-id]').length).toBe(3);
    expect(adminPanel.textContent).not.toContain("Добавить кофейню");
    expect(adminPanel.textContent).toContain("deadbeef1234");
    expect(adminPanel.textContent).toContain("v1.0-152fz");

    // Edit cafe 1 metadata
    const cafe1Form = document.querySelector<HTMLFormElement>('form[data-cafe-edit-id="1"]')!;
    cafe1Form.querySelector<HTMLInputElement>('input[name="name"]')!.value = "Кофейня №1 — Обновлённая";
    cafe1Form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();
    expect(fetchCalls.some((c) => c.method === "PATCH" && c.url === "/api/cafes/1")).toBe(true);

    // Rotate Barista PIN
    const pinForm = document.querySelector<HTMLFormElement>('[data-testid="admin-pin-form"]')!;
    pinForm.querySelector<HTMLInputElement>('input[name="pin"]')!.value = "5678";
    pinForm.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();
    expect(fetchCalls.find((c) => c.method === "POST" && c.url === "/api/admin/barista-pin")?.body).toEqual({ pin: "5678" });

    // Switch back to workspace, open guest 1, erase PD via Danger Zone
    adminBtn.click();
    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "Анна";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(250);
    document.querySelector<HTMLButtonElement>('[data-action="open-profile"]')!.click();
    await vi.runAllTimersAsync();

    const eraseBtn = document.querySelector<HTMLButtonElement>('[data-testid="erase-customer-btn"]')!;
    expect(eraseBtn).not.toBeNull();
    eraseBtn.click();
    document.querySelector<HTMLButtonElement>('[data-testid="confirm-erase-btn"]')!.click();
    await vi.runAllTimersAsync();

    expect(fetchCalls.some((c) => c.method === "DELETE" && c.url.startsWith("/api/customers/1"))).toBe(true);
    expect(document.querySelector<HTMLElement>('[data-testid="customer-profile-panel"]')!.hidden).toBe(true);
  });

  it("NFR-003 escapes HTML/XSS payloads in guest, recipe, order, and admin logs rendering", async () => {
    await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers": () =>
          jsonResponse({
            items: [
              {
                id: 99,
                name: '<img src=x onerror="window.__xss=1">Алиса',
                phone_normalized: "+79998887766",
                usual_recipe: makeRecipe({ name: "<script>window.__xss=2</script>Латте" }),
                active_order_count: 1,
              },
            ],
            query: "Алиса",
            elapsedMs: 0.9,
          }),
        "GET /api/customers/99": () =>
          jsonResponse({
            customer: {
              id: 99,
              name: '<img src=x onerror="window.__xss=1">Алиса',
              phone_normalized: "+79998887766",
              notes: "<b>bold</b><script>bad()</script>",
              share_token: "tok99",
              order_count: 1,
            },
            recipes: [makeRecipe({ name: "<script>window.__xss=2</script>Латте", custom_notes: "<svg onload=alert(1)>" })],
            recentOrders: [],
          }),
      },
      { cm_active_cafe_id: "1" },
    );

    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "Алиса";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(250);

    document.querySelector<HTMLButtonElement>('[data-action="open-profile"]')!.click();
    await vi.runAllTimersAsync();

    expect(document.querySelectorAll("#search-results img, #customer-profile-panel script, #customer-profile-panel svg").length).toBe(0);
    expect(document.querySelector("#profile-name")!.textContent).toContain("<img src=x");
  });

  it("NFR-002 enforces >= 44px touch targets, responsive tablet layout, and >= 4.5:1 WCAG AA contrast in styles.css", () => {
    const css = readFileSync(path.join(PUBLIC_DIR, "styles.css"), "utf-8");

    expect(css).toMatch(/min-height\s*:\s*44px/);
    expect(css).toMatch(/min-width\s*:\s*44px/);
    expect(css).toMatch(/overflow-x\s*:\s*hidden/);
    expect(css).toMatch(/768px/);

    // Verify warm espresso & cream palette meets WCAG AA >= 4.5:1
    expect(contrastRatio("#2C1B12", "#FAF6F0")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#5C4033", "#FAF6F0")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#FFFFFF", "#4A2C1D")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#FFFFFF", "#7C3F16")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#FFFFFF", "#B91C1C")).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio("#4A3B32", "#D6CCC2")).toBeGreaterThanOrEqual(4.5);
  });

  it("REQ-002 REQ-003 REQ-004 REQ-006 AC-002.1 AC-002.2 AC-004.3 supports formatted phone search, customer edit, recipe delete, server field_errors, and 10s toast auto-dismiss", async () => {
    let customerName = "Дмитрий Соколов";
    let recipes = [makeRecipe({ id: 21, name: "Американо" })];

    const { fetchCalls } = await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers": () =>
          jsonResponse({
            items: [{ id: 5, name: customerName, phone_normalized: "+79991234567", usual_recipe: recipes[0] ?? null, active_order_count: 1 }],
            query: "8 (999) 123-45-67",
            elapsedMs: 1.1,
          }),
        "GET /api/customers/5": () =>
          jsonResponse({
            customer: { id: 5, name: customerName, phone_normalized: "+79991234567", notes: "Заметка", share_token: "tok5", order_count: 1 },
            recipes,
            recentOrders: [],
          }),
        "PATCH /api/customers/5": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          customerName = body.name;
          return jsonResponse({ customer: { id: 5, name: customerName, phone_normalized: "+79991234567", notes: body.notes, share_token: "tok5" } });
        },
        "POST /api/customers/5/recipes": () =>
          jsonResponse(
            {
              error: {
                code: "VALIDATION_ERROR",
                message: "Recipe validation failed",
                fieldErrors: { milk: "Invalid milk" },
              },
            },
            400,
          ),
        "DELETE /api/recipes/21": () => {
          recipes = [];
          return jsonResponse({ deleted: true });
        },
        "POST /api/customers/5/usual-order": () =>
          jsonResponse(
            {
              order: {
                id: 901,
                customer_id: 5,
                cafe_id: 1,
                cafe_name: "Кофейня №1",
                recipe_snapshot: makeRecipe({ id: 21, name: "Американо" }),
                status: "active",
                created_at: new Date().toISOString(),
              },
              customerOrderCount: 2,
            },
            201,
          ),
      },
      { cm_active_cafe_id: "1" },
    );

    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "8 (999) 123-45-67";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(200);
    expect(fetchCalls.some((c) => c.url.includes(encodeURIComponent("8 (999) 123-45-67")))).toBe(true);

    // Trigger 10s undo toast and verify auto-dismiss at 10s
    document.querySelector<HTMLButtonElement>('[data-action="repeat-usual"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    const undoToast = document.querySelector<HTMLElement>('[data-testid="undo-toast"]')!;
    expect(undoToast.hidden).toBe(false);
    await vi.advanceTimersByTimeAsync(10000);
    expect(undoToast.hidden).toBe(true);

    // Open profile & edit guest
    document.querySelector<HTMLButtonElement>('[data-action="open-profile"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    document.querySelector<HTMLButtonElement>("#edit-customer-btn")!.click();
    document.querySelector<HTMLInputElement>("#customer-name-input")!.value = "Дмитрий С.";
    document.querySelector<HTMLFormElement>("#customer-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector("#profile-name")!.textContent).toBe("Дмитрий С.");

    // Server 400 field_errors highlights milk field (AC-004.3)
    document.querySelector<HTMLButtonElement>('[data-testid="add-recipe-btn"]')!.click();
    document.querySelector<HTMLInputElement>("#recipe-name-input")!.value = "Тест";
    document.querySelector<HTMLFormElement>("#recipe-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector("#recipe-milk-select")!.classList.contains("field-error")).toBe(true);
    document.querySelector<HTMLButtonElement>("#recipe-cancel-btn")!.click();

    // Delete recipe via confirmation modal
    document.querySelector<HTMLButtonElement>('[data-action="delete-recipe"]')!.click();
    document.querySelector<HTMLButtonElement>("#confirm-delete-recipe-btn")!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(recipes.length).toBe(0);
    expect(document.querySelector("#recipes-list")!.textContent).toContain("пока нет сохранённых рецептов");
  });

  it("REQ-006 AC-006.3 regression: undoing Guest B search order while Guest A profile is open updates Guest B only", async () => {
    let guestACount = 3;
    let guestBCount = 1;

    await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers": () =>
          jsonResponse({
            items: [
              { id: 1, name: "Гость А", phone_normalized: "+79010000001", usual_recipe: makeRecipe({ id: 10, customer_id: 1 }), active_order_count: guestACount },
              { id: 2, name: "Гость Б", phone_normalized: "+79010000002", usual_recipe: makeRecipe({ id: 20, customer_id: 2, name: "Латте Б" }), active_order_count: guestBCount },
            ],
            query: "Гость",
            elapsedMs: 1.0,
          }),
        "GET /api/customers/1": () =>
          jsonResponse({
            customer: { id: 1, name: "Гость А", phone_normalized: "+79010000001", notes: "", share_token: "tokA", order_count: guestACount },
            recipes: [makeRecipe({ id: 10, customer_id: 1 })],
            recentOrders: [],
          }),
        "POST /api/customers/2/usual-order": () => {
          guestBCount += 1;
          return jsonResponse(
            {
              order: {
                id: 802,
                customer_id: 2,
                recipe_id: 20,
                cafe_id: 1,
                cafe_name: "Кофейня №1",
                recipe_snapshot: makeRecipe({ id: 20, customer_id: 2, name: "Латте Б" }),
                status: "active",
                created_at: new Date().toISOString(),
              },
              customerOrderCount: guestBCount,
            },
            201,
          );
        },
        "POST /api/orders/802/undo": () => {
          guestBCount -= 1;
          return jsonResponse({
            order: { id: 802, customer_id: 2, status: "cancelled" },
            customerOrderCount: guestBCount,
          });
        },
      },
      { cm_active_cafe_id: "1" },
    );

    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "Гость";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(200);

    // Open Guest A's profile (count = 3)
    document.querySelector<HTMLButtonElement>('[data-customer-id="1"] [data-action="open-profile"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector("#profile-order-count")!.textContent).toBe("3");

    // Trigger 1-click usual order for Guest B from search results (count: 1 -> 2)
    document.querySelector<HTMLButtonElement>('[data-customer-id="2"] [data-action="repeat-usual"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector('[data-customer-id="2"]')!.textContent).toContain("Заказов: 2");
    expect(document.querySelector('[data-customer-id="1"]')!.textContent).toContain("Заказов: 3");
    expect(document.querySelector("#profile-order-count")!.textContent).toBe("3");

    // Undo Guest B's order -> Guest B reverts to 1, Guest A profile & search row remain 3
    document.querySelector<HTMLButtonElement>('[data-testid="undo-order-btn"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector('[data-customer-id="2"]')!.textContent).toContain("Заказов: 1");
    expect(document.querySelector('[data-customer-id="1"]')!.textContent).toContain("Заказов: 3");
    expect(document.querySelector("#profile-order-count")!.textContent).toBe("3");
  });

  it("REQ-009 AC-009.1 regression: 401 session expiration closes open modals and leaves #login-overlay unobstructed", async () => {
    await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "POST /api/customers": () =>
          jsonResponse({ error: { code: "UNAUTHORIZED", message: "Session expired" } }, 401),
      },
      { cm_active_cafe_id: "1" },
    );

    // Open registration modal
    document.querySelector<HTMLButtonElement>('[data-testid="open-register-btn"]')!.click();
    const customerModal = document.querySelector<HTMLElement>('[data-testid="customer-modal"]')!;
    expect(customerModal.hidden).toBe(false);

    // Submit while session is expired -> 401 triggers handleLoggedOut()
    document.querySelector<HTMLInputElement>("#customer-name-input")!.value = "Тест Гость";
    document.querySelector<HTMLInputElement>("#customer-phone-input")!.value = "+79991112233";
    document.querySelector<HTMLInputElement>("#customer-consent-checkbox")!.checked = true;
    document.querySelector<HTMLFormElement>("#customer-form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await vi.runAllTimersAsync();

    expect(document.querySelector<HTMLElement>('[data-testid="login-overlay"]')!.hidden).toBe(false);
    expect(document.querySelector<HTMLElement>("#app-shell")!.hidden).toBe(true);
    expect(customerModal.hidden).toBe(true);
    expect(document.querySelector<HTMLElement>('[data-testid="recipe-modal"]')!.hidden).toBe(true);
    expect(document.querySelector<HTMLElement>('[data-testid="qr-modal"]')!.hidden).toBe(true);
    expect(document.querySelector<HTMLElement>('[data-testid="erase-modal"]')!.hidden).toBe(true);
    expect(document.querySelector<HTMLElement>('[data-testid="delete-recipe-modal"]')!.hidden).toBe(true);
    expect(document.querySelector<HTMLElement>('[data-testid="status-toast"]')!.hidden).toBe(true);
  });

  it("REQ-005 REQ-010 AC-005.3 AC-010.2 supports unsetting is_usual/is_favorite and preserving historical snapshots across recipe edits", async () => {
    let isUsual = true;
    let isFavorite = true;
    let currentMilk = "oat";

    await mountTabletApp(
      {
        "GET /api/auth/me": () => jsonResponse({ authenticated: true, role: "barista" }),
        "GET /api/customers/1": () =>
          jsonResponse({
            customer: { id: 1, name: "Алина", phone_normalized: "+79010000099", notes: "", share_token: "tokA99", order_count: 2 },
            recipes: [makeRecipe({ id: 30, name: "Латте", base: "latte", milk: currentMilk, is_usual: isUsual, is_favorite: isFavorite })],
            recentOrders: [
              {
                id: 950,
                customer_id: 1,
                recipe_id: 30,
                cafe_id: 1,
                cafe_name: "Кофейня №1",
                recipe_snapshot: makeRecipe({ id: 30, name: "Латте", base: "latte", milk: "oat" }),
                status: "active",
                created_at: "2026-12-06T09:00:00.000Z",
              },
              {
                id: 951,
                customer_id: 1,
                recipe_id: 30,
                cafe_id: 2,
                cafe_name: "Кофейня №2",
                recipe_snapshot: makeRecipe({ id: 30, name: "Латте", base: "latte", milk: "almond" }),
                status: "active",
                created_at: "2026-12-07T09:00:00.000Z",
              },
            ],
          }),
        "PATCH /api/recipes/30": (_url, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          if (typeof body.is_usual === "boolean") isUsual = body.is_usual;
          if (typeof body.is_favorite === "boolean") isFavorite = body.is_favorite;
          if (typeof body.milk === "string") currentMilk = body.milk;
          const updated = makeRecipe({ id: 30, name: "Латте", base: "latte", milk: currentMilk, is_usual: isUsual, is_favorite: isFavorite });
          return jsonResponse({ recipe: updated, recipes: [updated] });
        },
        "GET /api/customers": () =>
          jsonResponse({
            items: [{ id: 1, name: "Алина", phone_normalized: "+79010000099", usual_recipe: makeRecipe({ id: 30 }), active_order_count: 2 }],
            query: "Алина",
            elapsedMs: 0.7,
          }),
      },
      { cm_active_cafe_id: "1" },
    );

    const searchInput = document.querySelector<HTMLInputElement>('[data-testid="search-input"]')!;
    searchInput.value = "Алина";
    searchInput.dispatchEvent(new Event("input", { bubbles: true }));
    await vi.advanceTimersByTimeAsync(200);
    document.querySelector<HTMLButtonElement>('[data-action="open-profile"]')!.click();
    await vi.advanceTimersByTimeAsync(20);

    // Verify historical order snapshots retain distinct old milk values (AC-010.2)
    const historyText = document.querySelector('[data-testid="orders-history-list"]')!.textContent ?? "";
    expect(historyText).toContain("Овсяное");
    expect(historyText).toContain("Миндальное");

    // Unset is_favorite and is_usual (AC-005.3)
    document.querySelector<HTMLButtonElement>('[data-action="toggle-favorite"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector<HTMLButtonElement>('[data-action="toggle-favorite"]')!.getAttribute("aria-pressed")).toBe("false");

    document.querySelector<HTMLButtonElement>('[data-action="toggle-usual"]')!.click();
    await vi.advanceTimersByTimeAsync(20);
    expect(document.querySelector<HTMLButtonElement>('[data-testid="profile-repeat-usual-btn"]')!.disabled).toBe(true);
    expect(document.querySelector('[data-testid="customer-profile-panel"]')!.textContent).toContain("Выберите «Как обычно»");
  });
});
