/**
 * Coffee Memory — Customer Read-Only Share View (/my/:token) (REQ-005, REQ-007, NFR-002, NFR-003).
 * Strictly renders ONLY guest display name and deterministically sorted recipes.
 */

const MODIFIER_LABELS = {
  base: {
    espresso: "Эспрессо",
    americano: "Американо",
    cappuccino: "Капучино",
    latte: "Латте",
    flat_white: "Флэт уайт",
    raf: "Раф",
    filter: "Фильтр",
  },
  volume: {
    "200 ml": "200 мл",
    "300 ml": "300 мл",
    "400 ml": "400 мл",
  },
  milk: {
    regular: "Обычное",
    oat: "Овсяное",
    almond: "Миндальное",
    coconut: "Кокосовое",
    soy: "Соевое",
    lactose_free: "Безлактозное",
    none: "Без молока",
  },
  syrup: {
    none: "Без сиропа",
    vanilla: "Ванильный",
    caramel: "Карамельный",
    hazelnut: "Лесной орех",
    salted_caramel: "Солёная карамель",
    lavender: "Лавандовый",
  },
  sugar: {
    none: "Без сахара",
    "1_spoon": "1 ложка",
    "2_spoons": "2 ложки",
    "3_spoons": "3 ложки",
    sweetener: "Сахарозаменитель",
  },
  temperature: {
    standard: "Стандартная",
    extra_hot: "Погорячее",
    warm: "Тёплый",
    iced: "Айс",
  },
  toppings: {
    none: "Без топпинга",
    cinnamon: "Корица",
    cocoa: "Какао",
    chocolate: "Шоколад",
    nutmeg: "Мускатный орех",
  },
};

export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function sortRecipesDeterministic(recipes) {
  return [...(recipes ?? [])].sort((a, b) => {
    const usualDiff = Number(Boolean(b?.is_usual)) - Number(Boolean(a?.is_usual));
    if (usualDiff !== 0) return usualDiff;

    const favDiff = Number(Boolean(b?.is_favorite)) - Number(Boolean(a?.is_favorite));
    if (favDiff !== 0) return favDiff;

    const rawA = String(a?.updated_at ?? "");
    const rawB = String(b?.updated_at ?? "");
    const timeA = rawA ? Date.parse(rawA) : NaN;
    const timeB = rawB ? Date.parse(rawB) : NaN;
    if (Number.isFinite(timeA) && Number.isFinite(timeB) && timeA !== timeB) {
      return timeB - timeA;
    }
    if (rawA !== rawB) {
      return rawB.localeCompare(rawA);
    }

    return Number(a?.id ?? 0) - Number(b?.id ?? 0);
  });
}

function labelFor(category, value) {
  const dict = MODIFIER_LABELS[category];
  return dict && value in dict ? dict[value] : String(value ?? "");
}

function formatPublicRecipeSummary(recipe) {
  const parts = [
    labelFor("base", recipe.base),
    labelFor("volume", recipe.volume),
    labelFor("milk", recipe.milk),
    `${Number(recipe.shots ?? 1)} шот`,
    labelFor("temperature", recipe.temperature),
    labelFor("sugar", recipe.sugar),
  ];
  if (recipe.syrup && recipe.syrup !== "none") {
    parts.push(`сироп: ${labelFor("syrup", recipe.syrup)}`);
  }
  if (recipe.toppings && recipe.toppings !== "none") {
    parts.push(`топпинг: ${labelFor("toppings", recipe.toppings)}`);
  }
  return parts.join(" • ");
}

export function extractShareToken(pathname = "", search = "") {
  const match = String(pathname).match(/\/my\/([^/?#]+)/);
  if (match && match[1]) {
    try {
      return decodeURIComponent(match[1]).trim();
    } catch {
      return match[1].trim();
    }
  }
  const params = new URLSearchParams(String(search));
  const queryToken = params.get("token");
  return queryToken ? queryToken.trim() : "";
}

export function renderCustomerShareData(payload) {
  const loadingEl = document.getElementById("share-loading");
  const notFoundEl = document.getElementById("share-not-found");
  const contentEl = document.getElementById("share-content");
  const nameEl = document.getElementById("share-customer-name");
  const listEl = document.getElementById("share-recipes-list");

  if (loadingEl) loadingEl.hidden = true;
  if (notFoundEl) notFoundEl.hidden = true;
  if (contentEl) contentEl.hidden = false;

  // Strict allowlist: render ONLY customer_name and allowed recipe fields
  const safeName = String(payload?.customer_name ?? payload?.name ?? "Гость");
  if (nameEl) {
    nameEl.textContent = safeName;
  }

  const sortedRecipes = sortRecipesDeterministic(
    Array.isArray(payload?.recipes) ? payload.recipes : [],
  );

  if (listEl) {
    if (sortedRecipes.length === 0) {
      listEl.innerHTML = '<p class="muted-text">Сохранённых рецептов пока нет.</p>';
    } else {
      listEl.innerHTML = sortedRecipes
        .map((recipe) => {
          const allowed = {
            name: recipe?.name ?? "",
            base: recipe?.base ?? "",
            volume: recipe?.volume ?? "",
            milk: recipe?.milk ?? "",
            shots: Number(recipe?.shots ?? 1),
            syrup: recipe?.syrup ?? "none",
            sugar: recipe?.sugar ?? "none",
            temperature: recipe?.temperature ?? "standard",
            toppings: recipe?.toppings ?? "none",
            custom_notes: recipe?.custom_notes ?? "",
            is_favorite: Boolean(recipe?.is_favorite),
            is_usual: Boolean(recipe?.is_usual),
          };
          const badges = [];
          if (allowed.is_usual) badges.push('<span class="badge badge-usual">☕ Как обычно</span>');
          if (allowed.is_favorite) badges.push('<span class="badge badge-favorite">★ Избранный</span>');

          const notesLine = allowed.custom_notes.trim()
            ? `<div class="muted-text">Пожелания: ${escapeHtml(allowed.custom_notes)}</div>`
            : "";

          return `
            <article class="recipe-card" data-testid="share-recipe-card">
              <div class="card-top-row">
                <div class="card-title">${escapeHtml(allowed.name)}</div>
                <div class="badges-row">${badges.join("")}</div>
              </div>
              <div class="muted-text">${escapeHtml(formatPublicRecipeSummary(allowed))}</div>
              ${notesLine}
            </article>
          `;
        })
        .join("");
    }
  }
}

export function renderNeutralNotFound() {
  const loadingEl = document.getElementById("share-loading");
  const notFoundEl = document.getElementById("share-not-found");
  const contentEl = document.getElementById("share-content");
  if (loadingEl) loadingEl.hidden = true;
  if (contentEl) contentEl.hidden = true;
  if (notFoundEl) notFoundEl.hidden = false;
}

export async function bootCustomerView(options = {}) {
  const fetchImpl = options.fetchImpl ?? globalThis.fetch.bind(globalThis);
  const pathname = options.pathname ?? globalThis.window?.location?.pathname ?? "";
  const search = options.search ?? globalThis.window?.location?.search ?? "";
  const token = options.token ?? extractShareToken(pathname, search);

  if (!token) {
    renderNeutralNotFound();
    return;
  }

  try {
    const res = await fetchImpl(`/api/public/share/${encodeURIComponent(token)}`, {
      method: "GET",
      headers: { Accept: "application/json" },
    });
    if (!res.ok) {
      renderNeutralNotFound();
      return;
    }
    const data = await res.json();
    if (!data || typeof data !== "object") {
      renderNeutralNotFound();
      return;
    }
    renderCustomerShareData(data);
  } catch {
    renderNeutralNotFound();
  }
}

if (
  typeof window !== "undefined" &&
  typeof document !== "undefined" &&
  !window.__COFFEE_MEMORY_MANUAL_BOOT__
) {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      void bootCustomerView();
    });
  } else {
    void bootCustomerView();
  }
}
