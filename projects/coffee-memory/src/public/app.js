/**
 * Coffee Memory — Barista & Admin Tablet SPA (REQ-001..REQ-010, NFR-002, NFR-003).
 */

export const ACTIVE_CAFE_STORAGE_KEY = "cm_active_cafe_id";

export const MODIFIER_DICTIONARY_FALLBACK = {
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

export const MODIFIER_LABELS = {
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

/**
 * Escape all untrusted text before innerHTML interpolation (NFR-003).
 */
export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * Deterministic recipe sorting matching src/domain/sorting.ts (REQ-005, AC-005.2):
 * is_usual DESC, is_favorite DESC, updated_at DESC, id ASC.
 */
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

export function formatRecipeSummary(recipe) {
  if (!recipe) return "";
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

function isPhoneLikeQuery(query) {
  const trimmed = String(query ?? "").trim();
  const digits = trimmed.replace(/\D/g, "");
  return digits.length >= 3 && /^[+\d\s()-]+$/.test(trimmed);
}

function formatUtcTimestamp(iso) {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return String(iso);
  }
  return parsed.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

function extractApiError(data) {
  const errObj =
    data && typeof data.error === "object" && data.error !== null ? data.error : null;
  const code = String(errObj?.code ?? data?.code ?? "");
  const message = String(
    errObj?.message ??
      (typeof data?.error === "string" ? data.error : "") ??
      data?.message ??
      "",
  );
  const fieldErrors = errObj?.fieldErrors ?? data?.field_errors ?? data?.fieldErrors ?? {};
  const details =
    errObj?.details && typeof errObj.details === "object" ? errObj.details : data ?? {};
  const existingCustomerId =
    details.existing_customer_id ?? details.existingCustomerId ?? null;
  const existingCustomerName = String(
    details.existing_customer_name ?? details.existingCustomerName ?? "",
  );
  return {
    code,
    message,
    fieldErrors,
    details,
    existingCustomerId,
    existingCustomerName,
  };
}

function sanitizeAndRenderSvg(container, svgText) {
  container.innerHTML = "";
  if (typeof svgText !== "string" || !svgText.includes("<svg")) {
    container.textContent = "QR-код недоступен";
    return;
  }
  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(svgText, "image/svg+xml");
    const svg = doc.documentElement;
    if (!svg || svg.localName !== "svg" || doc.querySelector("parsererror")) {
      container.textContent = "QR-код недоступен";
      return;
    }
    for (const bad of svg.querySelectorAll("script, foreignObject, style")) {
      bad.remove();
    }
    for (const el of [svg, ...svg.querySelectorAll("*")]) {
      for (const attr of Array.from(el.attributes)) {
        const attrName = attr.name.toLowerCase();
        const attrValue = attr.value.trim();
        if (
          attrName.startsWith("on") ||
          ((attrName === "href" || attrName === "xlink:href") && !attrValue.startsWith("#"))
        ) {
          el.removeAttribute(attr.name);
        }
      }
    }
    container.appendChild(document.importNode(svg, true));
  } catch {
    container.textContent = "QR-код недоступен";
  }
}

export async function bootTabletApp(options = {}) {
  const fetchImpl = options.fetchImpl ?? globalThis.fetch.bind(globalThis);
  const storage = options.storage ?? globalThis.localStorage;
  const clipboard = options.clipboard ?? globalThis.navigator?.clipboard;
  const origin = options.origin ?? (globalThis.window?.location?.origin || "");

  const state = {
    role: null,
    loginRole: "barista",
    cafes: [],
    activeCafeId: null,
    dictionary: { ...MODIFIER_DICTIONARY_FALLBACK },
    lastSearchQuery: "",
    hasSearched: false,
    searchResults: [],
    selectedCustomerData: null, // { customer, recipes, recent_orders }
    adminViewOpen: false,
    consentLogs: [],
    auditLogs: [],
    customerModalMode: "create", // "create" | "edit"
    duplicateCustomerId: null,
    recipeModalMode: "create", // "create" | "edit"
    editingRecipeId: null,
    deletingRecipeId: null,
  };

  let searchDebounceTimer = null;
  let undoTimer = null;
  let statusTimer = null;
  let destroyed = false;
  const cleanups = [];

  function on(el, event, handler) {
    if (!el) return;
    el.addEventListener(event, handler);
    cleanups.push(() => el.removeEventListener(event, handler));
  }

  // Cached DOM references
  const els = {
    loginOverlay: document.getElementById("login-overlay"),
    loginForm: document.getElementById("login-form"),
    loginRoleBarista: document.getElementById("login-role-barista"),
    loginRoleAdmin: document.getElementById("login-role-admin"),
    loginPin: document.getElementById("login-pin"),
    loginError: document.getElementById("login-error"),
    appShell: document.getElementById("app-shell"),
    rolePill: document.getElementById("role-pill"),
    cafeSelect: document.getElementById("cafe-select"),
    activeCafeName: document.getElementById("active-cafe-name"),
    cafeWarningBanner: document.getElementById("cafe-warning-banner"),
    adminNavBtn: document.getElementById("admin-nav-btn"),
    logoutBtn: document.getElementById("logout-btn"),
    baristaWorkspace: document.getElementById("barista-workspace"),
    searchForm: document.getElementById("search-form"),
    searchInput: document.getElementById("search-input"),
    searchResults: document.getElementById("search-results"),
    openRegisterBtn: document.getElementById("open-register-btn"),
    profilePanel: document.getElementById("customer-profile-panel"),
    profileName: document.getElementById("profile-name"),
    profilePhone: document.getElementById("profile-phone"),
    profileOrderCount: document.getElementById("profile-order-count"),
    profileNotes: document.getElementById("profile-notes"),
    profileRepeatUsualBtn: document.getElementById("profile-repeat-usual-btn"),
    profileUsualHint: document.getElementById("profile-usual-hint"),
    editCustomerBtn: document.getElementById("edit-customer-btn"),
    shareQrBtn: document.getElementById("share-qr-btn"),
    addRecipeBtn: document.getElementById("add-recipe-btn"),
    recipesList: document.getElementById("recipes-list"),
    ordersHistoryList: document.getElementById("orders-history-list"),
    dangerZone: document.getElementById("danger-zone"),
    adminPanel: document.getElementById("admin-panel"),
    customerModal: document.getElementById("customer-modal"),
    customerModalTitle: document.getElementById("customer-modal-title"),
    customerForm: document.getElementById("customer-form"),
    customerNameInput: document.getElementById("customer-name-input"),
    customerPhoneInput: document.getElementById("customer-phone-input"),
    customerNotesInput: document.getElementById("customer-notes-input"),
    consentFieldGroup: document.getElementById("consent-field-group"),
    consentWrapper: document.getElementById("consent-checkbox-wrapper"),
    customerConsentCheckbox: document.getElementById("customer-consent-checkbox"),
    customerModalError: document.getElementById("customer-modal-error"),
    duplicatePhoneAlert: document.getElementById("duplicate-phone-alert"),
    duplicatePhoneMessage: document.getElementById("duplicate-phone-message"),
    openDuplicateBtn: document.getElementById("open-duplicate-btn"),
    customerSubmitBtn: document.getElementById("customer-submit-btn"),
    customerCancelBtn: document.getElementById("customer-cancel-btn"),
    recipeModal: document.getElementById("recipe-modal"),
    recipeModalTitle: document.getElementById("recipe-modal-title"),
    recipeForm: document.getElementById("recipe-form"),
    recipeNameInput: document.getElementById("recipe-name-input"),
    recipeBaseSelect: document.getElementById("recipe-base-select"),
    recipeVolumeSelect: document.getElementById("recipe-volume-select"),
    recipeMilkSelect: document.getElementById("recipe-milk-select"),
    recipeShotsInput: document.getElementById("recipe-shots-input"),
    recipeSyrupSelect: document.getElementById("recipe-syrup-select"),
    recipeSugarSelect: document.getElementById("recipe-sugar-select"),
    recipeTemperatureSelect: document.getElementById("recipe-temperature-select"),
    recipeToppingsSelect: document.getElementById("recipe-toppings-select"),
    recipeNotesInput: document.getElementById("recipe-notes-input"),
    recipeNotesCounter: document.getElementById("recipe-notes-counter"),
    recipeFavoriteCheckbox: document.getElementById("recipe-favorite-checkbox"),
    recipeUsualCheckbox: document.getElementById("recipe-usual-checkbox"),
    recipeModalError: document.getElementById("recipe-modal-error"),
    recipeSubmitBtn: document.getElementById("recipe-submit-btn"),
    recipeCancelBtn: document.getElementById("recipe-cancel-btn"),
    qrModal: document.getElementById("qr-modal"),
    qrCloseBtn: document.getElementById("qr-close-btn"),
    qrSvgContainer: document.getElementById("qr-svg-container"),
    shareUrlInput: document.getElementById("share-url-input"),
    copyShareUrlBtn: document.getElementById("copy-share-url-btn"),
    rotateShareTokenBtn: document.getElementById("rotate-share-token-btn"),
    qrModalStatus: document.getElementById("qr-modal-status"),
    eraseModal: document.getElementById("erase-modal"),
    eraseModalDesc: document.getElementById("erase-modal-desc"),
    cancelEraseBtn: document.getElementById("cancel-erase-btn"),
    confirmEraseBtn: document.getElementById("confirm-erase-btn"),
    deleteRecipeModal: document.getElementById("delete-recipe-modal"),
    deleteRecipeDesc: document.getElementById("delete-recipe-desc"),
    cancelDeleteRecipeBtn: document.getElementById("cancel-delete-recipe-btn"),
    confirmDeleteRecipeBtn: document.getElementById("confirm-delete-recipe-btn"),
    undoToast: document.getElementById("undo-toast"),
    undoToastMessage: document.getElementById("undo-toast-message"),
    undoOrderBtn: document.getElementById("undo-order-btn"),
    undoDismissBtn: document.getElementById("undo-dismiss-btn"),
    statusToast: document.getElementById("status-toast"),
  };

  function showStatus(message) {
    if (!els.statusToast || !state.role) return;
    if (statusTimer) clearTimeout(statusTimer);
    els.statusToast.textContent = message;
    els.statusToast.hidden = false;
    statusTimer = setTimeout(() => {
      if (!destroyed && els.statusToast) {
        els.statusToast.hidden = true;
      }
    }, 3500);
  }

  function clearUndoToast() {
    if (undoTimer) {
      clearInterval(undoTimer);
      undoTimer = null;
    }
    if (els.undoToast) {
      els.undoToast.hidden = true;
    }
  }

  function showUndoToast(order, cafeName) {
    clearUndoToast();
    if (!els.undoToast || !els.undoToastMessage || !els.undoOrderBtn) return;

    const drinkName = order?.recipe_snapshot?.name || labelFor("base", order?.recipe_snapshot?.base) || "Напиток";
    const resolvedCafe = cafeName || order?.cafe_name || getActiveCafe()?.name || "";
    let remaining = 10;

    els.undoToastMessage.textContent = `Заказ оформлен: ${drinkName} — ${resolvedCafe}`;
    els.undoOrderBtn.disabled = false;
    els.undoOrderBtn.dataset.orderId = String(order.id);
    els.undoOrderBtn.textContent = `Отменить (${remaining}с)`;
    els.undoToast.hidden = false;

    undoTimer = setInterval(() => {
      if (destroyed) {
        clearUndoToast();
        return;
      }
      remaining -= 1;
      if (remaining <= 0) {
        clearUndoToast();
        return;
      }
      els.undoOrderBtn.textContent = `Отменить (${remaining}с)`;
    }, 1000);
  }

  async function apiJson(url, init = {}) {
    const headers = {
      Accept: "application/json",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(init.headers ?? {}),
    };
    const res = await fetchImpl(url, {
      credentials: "same-origin",
      ...init,
      headers,
    });

    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }

    if (res.status === 401 && url !== "/api/auth/login" && url !== "/api/auth/me") {
      handleLoggedOut("Сессия истекла. Введите PIN-код.");
    }

    return { res, data };
  }

  function getActiveCafe() {
    if (state.activeCafeId === null) return null;
    return state.cafes.find((c) => Number(c.id) === Number(state.activeCafeId)) ?? null;
  }

  function setLoginRole(role) {
    state.loginRole = role === "admin" ? "admin" : "barista";
    const isAdmin = state.loginRole === "admin";
    if (els.loginRoleBarista) {
      els.loginRoleBarista.classList.toggle("is-active", !isAdmin);
      els.loginRoleBarista.setAttribute("aria-pressed", String(!isAdmin));
    }
    if (els.loginRoleAdmin) {
      els.loginRoleAdmin.classList.toggle("is-active", isAdmin);
      els.loginRoleAdmin.setAttribute("aria-pressed", String(isAdmin));
    }
  }

  function closeAllModals() {
    for (const modal of [
      els.customerModal,
      els.recipeModal,
      els.qrModal,
      els.eraseModal,
      els.deleteRecipeModal,
    ]) {
      if (modal) modal.hidden = true;
    }
    state.duplicateCustomerId = null;
    state.editingRecipeId = null;
    state.deletingRecipeId = null;
  }

  function handleLoggedOut(message = "") {
    state.role = null;
    state.adminViewOpen = false;
    state.selectedCustomerData = null;
    state.searchResults = [];
    state.lastSearchQuery = "";
    state.hasSearched = false;
    closeAllModals();
    clearCustomerModalErrors();
    clearRecipeModalErrors();
    clearUndoToast();

    if (statusTimer) {
      clearTimeout(statusTimer);
      statusTimer = null;
    }
    if (els.statusToast) {
      els.statusToast.hidden = true;
      els.statusToast.textContent = "";
    }

    if (els.appShell) els.appShell.hidden = true;
    if (els.loginOverlay) els.loginOverlay.hidden = false;
    if (els.loginPin) els.loginPin.value = "";
    if (els.loginError) {
      els.loginError.textContent = message;
      els.loginError.hidden = !message;
    }
    renderAdminVisibility();
  }

  function renderAdminVisibility() {
    const isAdmin = state.role === "admin";
    if (els.adminNavBtn) {
      els.adminNavBtn.hidden = !isAdmin;
    }
    if (!isAdmin) {
      state.adminViewOpen = false;
      if (els.adminPanel) {
        els.adminPanel.hidden = true;
        els.adminPanel.innerHTML = "";
      }
      if (els.dangerZone) {
        els.dangerZone.hidden = true;
        els.dangerZone.innerHTML = "";
      }
      if (els.baristaWorkspace) {
        els.baristaWorkspace.hidden = false;
      }
      return;
    }

    if (els.baristaWorkspace) {
      els.baristaWorkspace.hidden = state.adminViewOpen;
    }
    if (els.adminPanel) {
      els.adminPanel.hidden = !state.adminViewOpen;
    }
  }

  function renderTopBarAndCafeState() {
    if (els.rolePill) {
      els.rolePill.textContent = state.role === "admin" ? "Админ" : "Бариста";
    }

    if (els.cafeSelect) {
      const currentVal = state.activeCafeId !== null ? String(state.activeCafeId) : "";
      const optionsHtml = [
        '<option value="">— Выберите кофейню —</option>',
        ...state.cafes.map(
          (cafe) => `<option value="${escapeHtml(cafe.id)}">${escapeHtml(cafe.name)}</option>`,
        ),
      ].join("");
      els.cafeSelect.innerHTML = optionsHtml;
      els.cafeSelect.value = currentVal;
    }

    const activeCafe = getActiveCafe();
    if (els.activeCafeName) {
      els.activeCafeName.textContent = activeCafe ? activeCafe.name : "Кофейня не выбрана";
    }
    if (els.cafeWarningBanner) {
      els.cafeWarningBanner.hidden = Boolean(activeCafe);
    }
    if (els.openRegisterBtn) {
      els.openRegisterBtn.disabled = !activeCafe;
    }

    renderSearchResults();
    renderCustomerProfile();
  }

  function renderSearchResults() {
    if (!els.searchResults) return;
    const activeCafe = getActiveCafe();

    if (!state.hasSearched || state.lastSearchQuery.trim().length < 2) {
      els.searchResults.innerHTML =
        '<p class="muted-text">Введите минимум 2 символа имени или 4 цифры номера телефона.</p>';
      return;
    }

    if (state.searchResults.length === 0) {
      els.searchResults.innerHTML = `
        <div class="empty-cta-box" data-testid="no-match-cta">
          <div>По запросу «${escapeHtml(state.lastSearchQuery)}» совпадений нет.</div>
          <button
            id="no-match-register-btn"
            data-testid="no-match-register-btn"
            type="button"
            class="btn btn-accent"
            ${!activeCafe ? "disabled" : ""}
          >
            Гость не найден — Зарегистрировать
          </button>
        </div>
      `;
      return;
    }

    els.searchResults.innerHTML = state.searchResults
      .map((customer) => {
        const usual = customer.usual_recipe;
        const canRepeatUsual = Boolean(activeCafe && usual);
        const usualBadge = usual
          ? `<span class="badge badge-usual">Как обычно: ${escapeHtml(usual.name)}</span>`
          : `<span class="badge badge-neutral">Выберите «Как обычно»</span>`;

        return `
          <article class="guest-card" data-customer-id="${escapeHtml(customer.id)}">
            <div class="card-top-row">
              <div>
                <div class="card-title">${escapeHtml(customer.name)}</div>
                <div class="muted-text">${escapeHtml(customer.phone_normalized)}</div>
              </div>
              <span class="badge badge-neutral">Заказов: ${escapeHtml(customer.active_order_count ?? 0)}</span>
            </div>
            <div class="badges-row">${usualBadge}</div>
            <div class="actions-row">
              <button
                type="button"
                class="btn btn-primary"
                data-action="repeat-usual"
                data-customer-id="${escapeHtml(customer.id)}"
                ${!canRepeatUsual ? "disabled" : ""}
              >
                Повторить как обычно
              </button>
              <button
                type="button"
                class="btn btn-secondary"
                data-action="open-profile"
                data-customer-id="${escapeHtml(customer.id)}"
              >
                Открыть профиль
              </button>
            </div>
          </article>
        `;
      })
      .join("");
  }

  function renderCustomerProfile() {
    if (!els.profilePanel) return;
    const data = state.selectedCustomerData;
    if (!data || !data.customer) {
      els.profilePanel.hidden = true;
      if (els.dangerZone) {
        els.dangerZone.hidden = true;
        els.dangerZone.innerHTML = "";
      }
      return;
    }

    els.profilePanel.hidden = false;
    const { customer } = data;
    const sortedRecipes = sortRecipesDeterministic(data.recipes ?? []);
    const recentOrders = data.recent_orders ?? [];
    const activeCafe = getActiveCafe();
    const usualRecipe = sortedRecipes.find((r) => Boolean(r.is_usual)) ?? null;

    if (els.profileName) els.profileName.textContent = customer.name ?? "";
    if (els.profilePhone) els.profilePhone.textContent = customer.phone_normalized ?? "";
    if (els.profileOrderCount) {
      els.profileOrderCount.textContent = String(customer.order_count ?? customer.active_order_count ?? 0);
    }
    if (els.profileNotes) {
      els.profileNotes.textContent = customer.notes && customer.notes.trim() ? customer.notes : "—";
    }
    if (els.profileRepeatUsualBtn) {
      els.profileRepeatUsualBtn.disabled = !(activeCafe && usualRecipe);
    }
    if (els.profileUsualHint) {
      els.profileUsualHint.hidden = Boolean(usualRecipe);
    }

    if (els.recipesList) {
      if (sortedRecipes.length === 0) {
        els.recipesList.innerHTML =
          '<p class="muted-text">У гостя пока нет сохранённых рецептов. Добавьте первый рецепт — флаг «Как обычно» будет выбран автоматически.</p>';
      } else {
        els.recipesList.innerHTML = sortedRecipes
          .map((recipe) => {
            const badges = [];
            if (recipe.is_usual) badges.push('<span class="badge badge-usual">☕ Как обычно</span>');
            if (recipe.is_favorite) badges.push('<span class="badge badge-favorite">★ Избранный</span>');

            const notesLine =
              recipe.custom_notes && recipe.custom_notes.trim()
                ? `<div class="muted-text">Пожелания: ${escapeHtml(recipe.custom_notes)}</div>`
                : "";

            return `
              <article class="recipe-card" data-recipe-id="${escapeHtml(recipe.id)}">
                <div class="card-top-row">
                  <div class="card-title">${escapeHtml(recipe.name)}</div>
                  <div class="badges-row">${badges.join("")}</div>
                </div>
                <div class="muted-text">${escapeHtml(formatRecipeSummary(recipe))}</div>
                ${notesLine}
                <div class="actions-row">
                  <button
                    type="button"
                    class="btn btn-primary"
                    data-action="repeat-recipe"
                    data-recipe-id="${escapeHtml(recipe.id)}"
                    ${!activeCafe ? "disabled" : ""}
                  >
                    Повторить
                  </button>
                  <button
                    type="button"
                    class="btn btn-secondary"
                    data-action="toggle-favorite"
                    data-recipe-id="${escapeHtml(recipe.id)}"
                    aria-pressed="${recipe.is_favorite ? "true" : "false"}"
                  >
                    ★ Избранный
                  </button>
                  <button
                    type="button"
                    class="btn btn-secondary"
                    data-action="toggle-usual"
                    data-recipe-id="${escapeHtml(recipe.id)}"
                    aria-pressed="${recipe.is_usual ? "true" : "false"}"
                  >
                    ☕ Как обычно
                  </button>
                  <button
                    type="button"
                    class="btn btn-secondary"
                    data-action="edit-recipe"
                    data-recipe-id="${escapeHtml(recipe.id)}"
                  >
                    Изменить
                  </button>
                  <button
                    type="button"
                    class="btn btn-secondary"
                    data-action="delete-recipe"
                    data-recipe-id="${escapeHtml(recipe.id)}"
                  >
                    Удалить
                  </button>
                </div>
              </article>
            `;
          })
          .join("");
      }
    }

    if (els.ordersHistoryList) {
      if (recentOrders.length === 0) {
        els.ordersHistoryList.innerHTML = '<p class="muted-text">Активных заказов пока нет.</p>';
      } else {
        els.ordersHistoryList.innerHTML = recentOrders
          .map((order) => {
            const snap = order.recipe_snapshot ?? {};
            const drinkTitle = snap.name || labelFor("base", snap.base) || "Напиток";
            const notesLine =
              snap.custom_notes && snap.custom_notes.trim()
                ? `<div class="muted-text">${escapeHtml(snap.custom_notes)}</div>`
                : "";
            return `
              <article class="order-row" data-order-id="${escapeHtml(order.id)}">
                <div class="card-top-row">
                  <div>
                    <div class="card-title">${escapeHtml(drinkTitle)}</div>
                    <div class="muted-text">${escapeHtml(formatRecipeSummary(snap))}</div>
                    ${notesLine}
                  </div>
                  <div class="muted-text">
                    <div><strong>${escapeHtml(order.cafe_name ?? "")}</strong></div>
                    <div>${escapeHtml(formatUtcTimestamp(order.created_at))}</div>
                  </div>
                </div>
                <div class="actions-row">
                  <button
                    type="button"
                    class="btn btn-secondary"
                    data-action="repeat-history-order"
                    data-order-id="${escapeHtml(order.id)}"
                    ${!activeCafe ? "disabled" : ""}
                  >
                    Повторить
                  </button>
                </div>
              </article>
            `;
          })
          .join("");
      }
    }

    if (els.dangerZone) {
      if (state.role === "admin") {
        els.dangerZone.hidden = false;
        els.dangerZone.innerHTML = `
          <div>
            <strong>Опасная зона (152-ФЗ)</strong>
            <div class="muted-text">Необратимое удаление персональных данных гостя и отзыв ссылки.</div>
          </div>
          <button
            id="erase-customer-btn"
            data-testid="erase-customer-btn"
            type="button"
            class="btn btn-danger"
          >
            Удалить ПДн (152-ФЗ)
          </button>
        `;
      } else {
        els.dangerZone.hidden = true;
        els.dangerZone.innerHTML = "";
      }
    }
  }

  function renderAdminPanel() {
    if (!els.adminPanel || state.role !== "admin") return;

    const cafesHtml = state.cafes
      .map(
        (cafe) => `
        <form class="cafe-edit-card" data-cafe-edit-id="${escapeHtml(cafe.id)}" novalidate>
          <div class="card-title">Точка #${escapeHtml(cafe.id)} (${escapeHtml(cafe.slug)})</div>
          <div class="form-field">
            <label for="cafe-name-${escapeHtml(cafe.id)}">Название</label>
            <input id="cafe-name-${escapeHtml(cafe.id)}" name="name" type="text" maxlength="120" value="${escapeHtml(cafe.name)}" />
          </div>
          <div class="form-field">
            <label for="cafe-addr-${escapeHtml(cafe.id)}">Адрес</label>
            <input id="cafe-addr-${escapeHtml(cafe.id)}" name="address" type="text" maxlength="240" value="${escapeHtml(cafe.address)}" />
          </div>
          <div class="actions-row">
            <button type="submit" class="btn btn-primary">Сохранить</button>
          </div>
        </form>
      `,
      )
      .join("");

    const consentRows =
      state.consentLogs.length === 0
        ? '<tr><td colspan="5" class="muted-text">Записей согласий пока нет.</td></tr>'
        : state.consentLogs
            .map(
              (log) => `
              <tr>
                <td>${escapeHtml(log.id)}</td>
                <td>${escapeHtml(log.consent_version)}</td>
                <td>${escapeHtml(log.actor_role)}</td>
                <td>${escapeHtml(log.cafe_name ?? log.cafe_id)}</td>
                <td>${escapeHtml(formatUtcTimestamp(log.created_at))}</td>
              </tr>
            `,
            )
            .join("");

    const auditRows =
      state.auditLogs.length === 0
        ? '<tr><td colspan="5" class="muted-text">Событий аудита пока нет.</td></tr>'
        : state.auditLogs
            .map(
              (log) => `
              <tr>
                <td>${escapeHtml(log.event)}</td>
                <td>${escapeHtml(log.actor_role)}</td>
                <td>${escapeHtml(log.cafe_name ?? log.cafe_id ?? "—")}</td>
                <td><code>${escapeHtml(log.subject_hash)}</code></td>
                <td>${escapeHtml(formatUtcTimestamp(log.erased_at_utc ?? log.created_at))}</td>
              </tr>
            `,
            )
            .join("");

    els.adminPanel.innerHTML = `
      <div class="panel-header">
        <h2>Панель администратора сети</h2>
        <button id="back-to-counter-btn" type="button" class="btn btn-secondary">К стойке бариста</button>
      </div>

      <div class="admin-grid">
        <div>
          <h3>3 кофейни сети (метаданные)</h3>
          <div id="admin-cafes-list" data-testid="admin-cafes-list" class="cards-stack">
            ${cafesHtml}
          </div>
        </div>

        <div class="cards-stack">
          <div class="cafe-edit-card">
            <h3>Смена Barista PIN</h3>
            <form id="admin-pin-form" data-testid="admin-pin-form" class="form-grid" novalidate>
              <div class="form-field">
                <label for="new-barista-pin">Новый PIN бариста (4–16 цифр)</label>
                <input id="new-barista-pin" name="pin" type="password" inputmode="numeric" autocomplete="off" />
              </div>
              <div id="admin-pin-feedback" hidden></div>
              <button type="submit" class="btn btn-accent">Обновить PIN бариста</button>
            </form>
          </div>

          <div class="cafe-edit-card">
            <div class="panel-header">
              <h3>Журналы (152-ФЗ)</h3>
              <button id="refresh-logs-btn" type="button" class="btn btn-secondary">Обновить</button>
            </div>
            <h4>Журнал согласий (Consent Log)</h4>
            <div class="table-scroll">
              <table class="data-table" data-testid="consent-logs-table">
                <thead>
                  <tr><th>ID</th><th>Версия</th><th>Роль</th><th>Кофейня</th><th>Дата UTC</th></tr>
                </thead>
                <tbody id="consent-logs-list">${consentRows}</tbody>
              </table>
            </div>
            <h4>Журнал удалений ПДн (Audit Log)</h4>
            <div class="table-scroll">
              <table class="data-table" data-testid="audit-logs-table">
                <thead>
                  <tr><th>Событие</th><th>Роль</th><th>Кофейня</th><th>Subject Hash</th><th>Удалено UTC</th></tr>
                </thead>
                <tbody id="audit-logs-list">${auditRows}</tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  async function loadCafesAndModifiers() {
    const [cafesRes, modRes] = await Promise.all([
      apiJson("/api/cafes"),
      apiJson("/api/modifiers"),
    ]);

    if (cafesRes.res.ok && cafesRes.data) {
      const list = Array.isArray(cafesRes.data) ? cafesRes.data : cafesRes.data.cafes;
      if (Array.isArray(list)) {
        state.cafes = list;
      }
    }

    if (modRes.res.ok) {
      const serverDict = modRes.data?.modifiers ?? modRes.data?.dictionary;
      if (serverDict) {
        state.dictionary = { ...MODIFIER_DICTIONARY_FALLBACK, ...serverDict };
      }
    }

    const storedIdRaw = storage?.getItem(ACTIVE_CAFE_STORAGE_KEY);
    const parsedId = storedIdRaw ? Number(storedIdRaw) : NaN;
    if (Number.isInteger(parsedId) && state.cafes.some((c) => Number(c.id) === parsedId)) {
      state.activeCafeId = parsedId;
    } else {
      state.activeCafeId = null;
    }

    populateRecipeDictionarySelects();
    renderTopBarAndCafeState();
  }

  async function loadAdminLogs() {
    if (state.role !== "admin") return;
    const [consentRes, auditRes] = await Promise.all([
      apiJson("/api/admin/consent-logs"),
      apiJson("/api/admin/audit-logs"),
    ]);
    const consentItems = consentRes.data?.items ?? consentRes.data?.consent_logs;
    if (consentRes.res.ok && Array.isArray(consentItems)) {
      state.consentLogs = consentItems;
    }
    const auditItems = auditRes.data?.items ?? auditRes.data?.audit_logs;
    if (auditRes.res.ok && Array.isArray(auditItems)) {
      state.auditLogs = auditItems;
    }
    renderAdminPanel();
  }

  async function runSearch(query) {
    const trimmed = String(query ?? "").trim();
    state.lastSearchQuery = trimmed;
    if (trimmed.length < 2) {
      state.hasSearched = false;
      state.searchResults = [];
      renderSearchResults();
      return;
    }

    const { res, data } = await apiJson(`/api/customers?q=${encodeURIComponent(trimmed)}`);
    if (!res.ok) {
      const apiErr = extractApiError(data);
      showStatus(apiErr.message || "Ошибка поиска гостей");
      return;
    }
    state.hasSearched = true;
    const items = data?.items ?? data?.customers;
    state.searchResults = Array.isArray(items) ? items : [];
    renderSearchResults();
  }

  async function loadCustomerProfile(customerId) {
    const { res, data } = await apiJson(`/api/customers/${encodeURIComponent(customerId)}`);
    if (!res.ok || !data?.customer) {
      const apiErr = extractApiError(data);
      showStatus(apiErr.message || "Не удалось загрузить профиль гостя");
      return;
    }
    state.selectedCustomerData = {
      customer: data.customer,
      recipes: sortRecipesDeterministic(data.recipes ?? []),
      recent_orders: data.recentOrders ?? data.recent_orders ?? [],
    };
    renderCustomerProfile();
  }

  function populateSelect(selectEl, values, category, defaultValue) {
    if (!selectEl) return;
    selectEl.innerHTML = (values ?? [])
      .map((val) => `<option value="${escapeHtml(val)}">${escapeHtml(labelFor(category, val))}</option>`)
      .join("");
    if (defaultValue !== undefined && values?.includes(defaultValue)) {
      selectEl.value = defaultValue;
    }
  }

  function populateRecipeDictionarySelects() {
    const dict = state.dictionary;
    populateSelect(els.recipeBaseSelect, dict.base, "base", "cappuccino");
    populateSelect(els.recipeVolumeSelect, dict.volume, "volume", "300 ml");
    populateSelect(els.recipeMilkSelect, dict.milk, "milk", "regular");
    populateSelect(els.recipeSyrupSelect, dict.syrup, "syrup", "none");
    populateSelect(els.recipeSugarSelect, dict.sugar, "sugar", "none");
    populateSelect(els.recipeTemperatureSelect, dict.temperature, "temperature", "standard");
    populateSelect(els.recipeToppingsSelect, dict.toppings, "toppings", "none");
  }

  function clearCustomerModalErrors() {
    for (const el of [els.customerNameInput, els.customerPhoneInput, els.customerNotesInput, els.consentWrapper]) {
      if (el) {
        el.classList.remove("field-error");
        el.removeAttribute("aria-invalid");
      }
    }
    if (els.customerModalError) {
      els.customerModalError.textContent = "";
      els.customerModalError.hidden = true;
    }
    if (els.duplicatePhoneAlert) els.duplicatePhoneAlert.hidden = true;
    if (els.openDuplicateBtn) els.openDuplicateBtn.hidden = true;
    state.duplicateCustomerId = null;
  }

  function openCustomerModal(mode, prefill = {}) {
    state.customerModalMode = mode;
    clearCustomerModalErrors();
    const isCreate = mode === "create";

    if (els.customerModalTitle) {
      els.customerModalTitle.textContent = isCreate ? "Регистрация гостя" : "Редактировать гостя";
    }
    if (els.customerSubmitBtn) {
      els.customerSubmitBtn.textContent = isCreate ? "Сохранить клиента" : "Сохранить изменения";
      els.customerSubmitBtn.disabled = isCreate && !getActiveCafe();
    }
    if (els.consentFieldGroup) {
      els.consentFieldGroup.hidden = !isCreate;
    }
    if (els.customerNameInput) els.customerNameInput.value = prefill.name ?? "";
    if (els.customerPhoneInput) els.customerPhoneInput.value = prefill.phone ?? "";
    if (els.customerNotesInput) els.customerNotesInput.value = prefill.notes ?? "";
    if (els.customerConsentCheckbox) els.customerConsentCheckbox.checked = false;
    if (els.customerModal) els.customerModal.hidden = false;
  }

  function closeCustomerModal() {
    if (els.customerModal) els.customerModal.hidden = true;
  }

  function clearRecipeModalErrors() {
    for (const el of [
      els.recipeNameInput,
      els.recipeBaseSelect,
      els.recipeVolumeSelect,
      els.recipeMilkSelect,
      els.recipeShotsInput,
      els.recipeSyrupSelect,
      els.recipeSugarSelect,
      els.recipeTemperatureSelect,
      els.recipeToppingsSelect,
      els.recipeNotesInput,
    ]) {
      if (el) {
        el.classList.remove("field-error");
        el.removeAttribute("aria-invalid");
      }
    }
    if (els.recipeModalError) {
      els.recipeModalError.textContent = "";
      els.recipeModalError.hidden = true;
    }
  }

  function updateRecipeNotesCounter() {
    if (els.recipeNotesCounter && els.recipeNotesInput) {
      const maxLen = state.dictionary.custom_notes_max_length ?? 500;
      els.recipeNotesCounter.textContent = `${els.recipeNotesInput.value.length} / ${maxLen}`;
    }
  }

  function openRecipeModal(mode, recipe = null) {
    if (!state.selectedCustomerData) return;
    state.recipeModalMode = mode;
    state.editingRecipeId = recipe ? recipe.id : null;
    clearRecipeModalErrors();
    populateRecipeDictionarySelects();

    const isCreate = mode === "create";
    const existingRecipes = state.selectedCustomerData.recipes ?? [];

    if (els.recipeModalTitle) {
      els.recipeModalTitle.textContent = isCreate ? "Новый рецепт" : "Редактировать рецепт";
    }
    if (els.recipeNameInput) els.recipeNameInput.value = recipe?.name ?? "";
    if (els.recipeBaseSelect && recipe?.base) els.recipeBaseSelect.value = recipe.base;
    if (els.recipeVolumeSelect && recipe?.volume) els.recipeVolumeSelect.value = recipe.volume;
    if (els.recipeMilkSelect && recipe?.milk) els.recipeMilkSelect.value = recipe.milk;
    if (els.recipeShotsInput) els.recipeShotsInput.value = String(recipe?.shots ?? 2);
    if (els.recipeSyrupSelect && recipe?.syrup) els.recipeSyrupSelect.value = recipe.syrup;
    if (els.recipeSugarSelect && recipe?.sugar) els.recipeSugarSelect.value = recipe.sugar;
    if (els.recipeTemperatureSelect && recipe?.temperature) {
      els.recipeTemperatureSelect.value = recipe.temperature;
    }
    if (els.recipeToppingsSelect && recipe?.toppings) els.recipeToppingsSelect.value = recipe.toppings;
    if (els.recipeNotesInput) els.recipeNotesInput.value = recipe?.custom_notes ?? "";
    if (els.recipeFavoriteCheckbox) els.recipeFavoriteCheckbox.checked = Boolean(recipe?.is_favorite);

    // AC-005.4: First recipe defaults is_usual = true
    if (els.recipeUsualCheckbox) {
      els.recipeUsualCheckbox.checked = isCreate
        ? existingRecipes.length === 0
        : Boolean(recipe?.is_usual);
    }

    updateRecipeNotesCounter();
    if (els.recipeModal) els.recipeModal.hidden = false;
  }

  function closeRecipeModal() {
    if (els.recipeModal) els.recipeModal.hidden = true;
  }

  async function refreshQrAndShareModal() {
    const customer = state.selectedCustomerData?.customer;
    if (!customer) return;
    const sharePath = `/my/${customer.share_token}`;
    if (els.shareUrlInput) {
      els.shareUrlInput.value = `${origin}${sharePath}`;
    }
    if (els.qrSvgContainer) {
      const res = await fetchImpl(`/api/customers/${encodeURIComponent(customer.id)}/qr.svg?t=${Date.now()}`, {
        credentials: "same-origin",
      });
      if (res.status === 401) {
        handleLoggedOut("Сессия истекла. Введите PIN-код.");
        return;
      }
      if (res.ok) {
        const svgText = await res.text();
        sanitizeAndRenderSvg(els.qrSvgContainer, svgText);
      } else {
        els.qrSvgContainer.textContent = "Не удалось загрузить QR-код";
      }
    }
  }

  async function syncSearchRowOrderCount(customerId, nextCount, usualRecipe) {
    let changed = false;
    state.searchResults = state.searchResults.map((row) => {
      if (Number(row.id) !== Number(customerId)) return row;
      changed = true;
      return {
        ...row,
        active_order_count: nextCount !== undefined ? nextCount : row.active_order_count,
        usual_recipe: usualRecipe !== undefined ? usualRecipe : row.usual_recipe,
      };
    });
    if (changed) {
      renderSearchResults();
    }
  }

  async function placeUsualOrder(customerId) {
    const activeCafe = getActiveCafe();
    if (!activeCafe) {
      showStatus("Сначала выберите активную кофейню");
      return;
    }
    const { res, data } = await apiJson(`/api/customers/${encodeURIComponent(customerId)}/usual-order`, {
      method: "POST",
      body: JSON.stringify({ cafe_id: activeCafe.id }),
    });
    if (!res.ok) {
      const apiErr = extractApiError(data);
      if (apiErr.code === "USUAL_RECIPE_NOT_SET") {
        showStatus("Выберите «Как обычно»");
      } else {
        showStatus(apiErr.message || "Ошибка оформления заказа");
      }
      return;
    }

    const nextCount = data?.customerOrderCount ?? data?.customer_order_count;
    await syncSearchRowOrderCount(customerId, nextCount);
    if (Number(state.selectedCustomerData?.customer?.id) === Number(customerId)) {
      await loadCustomerProfile(customerId);
    }
    showUndoToast(data.order, activeCafe.name);
  }

  async function placeOrder(payload) {
    const activeCafe = getActiveCafe();
    if (!activeCafe) {
      showStatus("Сначала выберите активную кофейню");
      return;
    }
    const { res, data } = await apiJson("/api/orders", {
      method: "POST",
      body: JSON.stringify({ ...payload, cafe_id: activeCafe.id }),
    });
    if (!res.ok) {
      const apiErr = extractApiError(data);
      showStatus(apiErr.message || "Ошибка оформления заказа");
      return;
    }
    const nextCount = data?.customerOrderCount ?? data?.customer_order_count;
    await syncSearchRowOrderCount(payload.customer_id, nextCount);
    if (Number(state.selectedCustomerData?.customer?.id) === Number(payload.customer_id)) {
      await loadCustomerProfile(payload.customer_id);
    }
    showUndoToast(data.order, activeCafe.name);
  }

  // Event Wiring
  on(els.loginRoleBarista, "click", () => setLoginRole("barista"));
  on(els.loginRoleAdmin, "click", () => setLoginRole("admin"));

  on(els.loginForm, "submit", async (e) => {
    e.preventDefault();
    const pin = els.loginPin?.value?.trim() ?? "";
    if (!pin) {
      if (els.loginError) {
        els.loginError.textContent = "Введите PIN-код";
        els.loginError.hidden = false;
      }
      return;
    }

    const { res, data } = await apiJson("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ role: state.loginRole, pin }),
    });

    if (!res.ok || !data?.role) {
      const apiErr = extractApiError(data);
      if (els.loginError) {
        els.loginError.textContent = apiErr.message || "Неверный PIN-код";
        els.loginError.hidden = false;
      }
      return;
    }

    state.role = data.role;
    if (els.loginError) els.loginError.hidden = true;
    if (els.loginOverlay) els.loginOverlay.hidden = true;
    if (els.appShell) els.appShell.hidden = false;
    renderAdminVisibility();
    await loadCafesAndModifiers();
  });

  on(els.logoutBtn, "click", async () => {
    await apiJson("/api/auth/logout", { method: "POST" });
    handleLoggedOut("");
  });

  on(els.cafeSelect, "change", () => {
    const val = els.cafeSelect?.value ?? "";
    if (!val) {
      state.activeCafeId = null;
      storage?.removeItem(ACTIVE_CAFE_STORAGE_KEY);
    } else {
      const id = Number(val);
      state.activeCafeId = id;
      storage?.setItem(ACTIVE_CAFE_STORAGE_KEY, String(id));
    }
    renderTopBarAndCafeState();
  });

  on(els.adminNavBtn, "click", async () => {
    if (state.role !== "admin") return;
    state.adminViewOpen = !state.adminViewOpen;
    renderAdminVisibility();
    if (state.adminViewOpen) {
      renderAdminPanel();
      await loadAdminLogs();
    }
  });

  on(els.searchInput, "input", () => {
    if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
    const val = els.searchInput?.value ?? "";
    searchDebounceTimer = setTimeout(() => {
      if (!destroyed) {
        void runSearch(val);
      }
    }, 150);
  });

  on(els.searchForm, "submit", async (e) => {
    e.preventDefault();
    if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
    await runSearch(els.searchInput?.value ?? "");
  });

  on(els.openRegisterBtn, "click", () => {
    if (!getActiveCafe()) {
      showStatus("Выберите активную кофейню");
      return;
    }
    openCustomerModal("create");
  });

  on(els.searchResults, "click", async (e) => {
    const target = e.target instanceof Element ? e.target.closest("button") : null;
    if (!target) return;

    if (target.id === "no-match-register-btn") {
      if (!getActiveCafe()) {
        showStatus("Выберите активную кофейню");
        return;
      }
      const q = state.lastSearchQuery.trim();
      openCustomerModal(
        "create",
        isPhoneLikeQuery(q) ? { phone: q, name: "" } : { name: q, phone: "" },
      );
      return;
    }

    const action = target.dataset.action;
    const customerId = Number(target.dataset.customerId);
    if (!customerId) return;

    if (action === "repeat-usual") {
      await placeUsualOrder(customerId);
    } else if (action === "open-profile") {
      await loadCustomerProfile(customerId);
    }
  });

  on(els.profileRepeatUsualBtn, "click", async () => {
    const customerId = state.selectedCustomerData?.customer?.id;
    if (customerId) await placeUsualOrder(customerId);
  });

  on(els.editCustomerBtn, "click", () => {
    const customer = state.selectedCustomerData?.customer;
    if (!customer) return;
    openCustomerModal("edit", {
      name: customer.name,
      phone: customer.phone_normalized,
      notes: customer.notes,
    });
  });

  on(els.addRecipeBtn, "click", () => openRecipeModal("create"));

  on(els.shareQrBtn, "click", async () => {
    if (!state.selectedCustomerData?.customer) return;
    if (els.qrModalStatus) els.qrModalStatus.hidden = true;
    if (els.qrModal) els.qrModal.hidden = false;
    await refreshQrAndShareModal();
  });

  on(els.qrCloseBtn, "click", () => {
    if (els.qrModal) els.qrModal.hidden = true;
  });

  on(els.copyShareUrlBtn, "click", async () => {
    const url = els.shareUrlInput?.value ?? "";
    if (!url) return;
    try {
      if (clipboard?.writeText) {
        await clipboard.writeText(url);
      }
      if (els.qrModalStatus) {
        els.qrModalStatus.textContent = "Ссылка скопирована";
        els.qrModalStatus.hidden = false;
      }
    } catch {
      if (els.qrModalStatus) {
        els.qrModalStatus.textContent = "Скопируйте ссылку вручную из поля выше";
        els.qrModalStatus.hidden = false;
      }
    }
  });

  on(els.rotateShareTokenBtn, "click", async () => {
    const customer = state.selectedCustomerData?.customer;
    if (!customer) return;
    const { res, data } = await apiJson(
      `/api/customers/${encodeURIComponent(customer.id)}/rotate-share-token`,
      { method: "POST" },
    );
    if (!res.ok || !data?.share_token) {
      const apiErr = extractApiError(data);
      showStatus(apiErr.message || "Не удалось перевыпустить ссылку");
      return;
    }
    state.selectedCustomerData.customer.share_token = data.share_token;
    await refreshQrAndShareModal();
    if (els.qrModalStatus) {
      els.qrModalStatus.textContent = "Ссылка перевыпущена, старая ссылка недействительна";
      els.qrModalStatus.hidden = false;
    }
  });

  on(els.customerPhoneInput, "input", () => {
    if (els.duplicatePhoneAlert) els.duplicatePhoneAlert.hidden = true;
    if (els.openDuplicateBtn) els.openDuplicateBtn.hidden = true;
    state.duplicateCustomerId = null;
  });

  on(els.customerCancelBtn, "click", closeCustomerModal);

  on(els.openDuplicateBtn, "click", async () => {
    const existingId = state.duplicateCustomerId;
    if (!existingId) return;
    closeCustomerModal();
    await loadCustomerProfile(existingId);
  });

  function applyCustomerFieldErrors(fieldErrors) {
    const fe = fieldErrors ?? {};
    const fieldMap = {
      name: els.customerNameInput,
      phone: els.customerPhoneInput,
      notes: els.customerNotesInput,
    };
    for (const [key, fieldEl] of Object.entries(fieldMap)) {
      if (fe[key] && fieldEl) {
        fieldEl.classList.add("field-error");
        fieldEl.setAttribute("aria-invalid", "true");
      }
    }
    if (fe.consent_accepted) {
      els.consentWrapper?.classList.add("field-error");
      els.customerConsentCheckbox?.setAttribute("aria-invalid", "true");
    }
  }

  on(els.customerForm, "submit", async (e) => {
    e.preventDefault();
    clearCustomerModalErrors();

    const isCreate = state.customerModalMode === "create";
    const activeCafe = getActiveCafe();
    const name = els.customerNameInput?.value?.trim() ?? "";
    const phone = els.customerPhoneInput?.value?.trim() ?? "";
    const notes = els.customerNotesInput?.value?.trim() ?? "";
    const consentAccepted = Boolean(els.customerConsentCheckbox?.checked);

    const errors = [];
    if (isCreate && !activeCafe) {
      errors.push("Выберите активную кофейню");
    }
    if (!name) {
      els.customerNameInput?.classList.add("field-error");
      els.customerNameInput?.setAttribute("aria-invalid", "true");
      errors.push("Введите имя гостя");
    }
    if (!phone) {
      els.customerPhoneInput?.classList.add("field-error");
      els.customerPhoneInput?.setAttribute("aria-invalid", "true");
      errors.push("Введите номер телефона");
    }
    if (notes.length > 500) {
      els.customerNotesInput?.classList.add("field-error");
      els.customerNotesInput?.setAttribute("aria-invalid", "true");
      errors.push("Заметки не должны превышать 500 символов");
    }
    if (isCreate && !consentAccepted) {
      els.consentWrapper?.classList.add("field-error");
      els.customerConsentCheckbox?.setAttribute("aria-invalid", "true");
      errors.push("Необходимо согласие клиента на обработку ПДн (152-ФЗ)");
    }

    if (errors.length > 0) {
      if (els.customerModalError) {
        els.customerModalError.textContent = errors.join(". ");
        els.customerModalError.hidden = false;
      }
      return;
    }

    if (isCreate) {
      const { res, data } = await apiJson("/api/customers", {
        method: "POST",
        body: JSON.stringify({
          name,
          phone,
          notes,
          consent_accepted: true,
          consent_version: "v1.0-152fz",
          cafe_id: activeCafe.id,
        }),
      });
      if (res.status === 401) return;

      const apiErr = extractApiError(data);

      if (res.status === 409 && apiErr.code === "DUPLICATE_PHONE") {
        state.duplicateCustomerId = apiErr.existingCustomerId;
        if (els.duplicatePhoneMessage) {
          els.duplicatePhoneMessage.textContent = `Гость «${apiErr.existingCustomerName}» с этим телефоном уже существует.`;
        }
        if (els.duplicatePhoneAlert) els.duplicatePhoneAlert.hidden = false;
        if (els.openDuplicateBtn) els.openDuplicateBtn.hidden = false;
        return;
      }

      if (!res.ok) {
        applyCustomerFieldErrors(apiErr.fieldErrors);
        if (els.customerModalError) {
          els.customerModalError.textContent = apiErr.message || "Ошибка регистрации клиента";
          els.customerModalError.hidden = false;
        }
        return;
      }

      closeCustomerModal();
      await loadCustomerProfile(data.customer.id);
      if (state.hasSearched && state.lastSearchQuery.trim().length >= 2) {
        await runSearch(state.lastSearchQuery);
      }
      showStatus("Гость зарегистрирован");
    } else {
      const customerId = state.selectedCustomerData?.customer?.id;
      if (!customerId) return;
      const { res, data } = await apiJson(`/api/customers/${encodeURIComponent(customerId)}`, {
        method: "PATCH",
        body: JSON.stringify({ name, phone, notes }),
      });
      if (res.status === 401) return;

      const apiErr = extractApiError(data);

      if (res.status === 409 && apiErr.code === "DUPLICATE_PHONE") {
        state.duplicateCustomerId = apiErr.existingCustomerId;
        if (els.duplicatePhoneMessage) {
          els.duplicatePhoneMessage.textContent = `Гость «${apiErr.existingCustomerName}» уже использует этот номер.`;
        }
        if (els.duplicatePhoneAlert) els.duplicatePhoneAlert.hidden = false;
        if (els.openDuplicateBtn) els.openDuplicateBtn.hidden = false;
        return;
      }

      if (!res.ok) {
        applyCustomerFieldErrors(apiErr.fieldErrors);
        if (els.customerModalError) {
          els.customerModalError.textContent = apiErr.message || "Ошибка обновления профиля";
          els.customerModalError.hidden = false;
        }
        return;
      }

      const updatedCustomer = data?.customer;
      if (updatedCustomer) {
        let searchChanged = false;
        state.searchResults = state.searchResults.map((row) => {
          if (Number(row.id) !== Number(customerId)) return row;
          searchChanged = true;
          return {
            ...row,
            name: updatedCustomer.name ?? row.name,
            phone_normalized: updatedCustomer.phone_normalized ?? row.phone_normalized,
          };
        });
        if (searchChanged) {
          renderSearchResults();
        }
      }

      closeCustomerModal();
      await loadCustomerProfile(customerId);
      showStatus("Профиль обновлён");
    }
  });

  on(els.recipeCancelBtn, "click", closeRecipeModal);
  on(els.recipeNotesInput, "input", updateRecipeNotesCounter);

  on(els.recipeForm, "submit", async (e) => {
    e.preventDefault();
    clearRecipeModalErrors();

    const customerId = state.selectedCustomerData?.customer?.id;
    if (!customerId) return;

    const name = els.recipeNameInput?.value?.trim() ?? "";
    const base = els.recipeBaseSelect?.value ?? "";
    const volume = els.recipeVolumeSelect?.value ?? "";
    const milk = els.recipeMilkSelect?.value ?? "";
    const shotsRaw = Number(els.recipeShotsInput?.value ?? "");
    const syrup = els.recipeSyrupSelect?.value ?? "none";
    const sugar = els.recipeSugarSelect?.value ?? "";
    const temperature = els.recipeTemperatureSelect?.value ?? "";
    const toppings = els.recipeToppingsSelect?.value ?? "none";
    const customNotes = els.recipeNotesInput?.value?.trim() ?? "";
    const isFavorite = Boolean(els.recipeFavoriteCheckbox?.checked);
    const isUsual = Boolean(els.recipeUsualCheckbox?.checked);

    const dict = state.dictionary;
    const errors = [];
    if (!name || name.length > (dict.name_max_length ?? 120)) {
      els.recipeNameInput?.classList.add("field-error");
      els.recipeNameInput?.setAttribute("aria-invalid", "true");
      errors.push("Введите название рецепта (1–120 символов)");
    }
    if (!Number.isInteger(shotsRaw) || shotsRaw < dict.shots.min || shotsRaw > dict.shots.max) {
      els.recipeShotsInput?.classList.add("field-error");
      els.recipeShotsInput?.setAttribute("aria-invalid", "true");
      errors.push(`Шоты должны быть целым числом от ${dict.shots.min} до ${dict.shots.max}`);
    }
    if (customNotes.length > (dict.custom_notes_max_length ?? 500)) {
      els.recipeNotesInput?.classList.add("field-error");
      els.recipeNotesInput?.setAttribute("aria-invalid", "true");
      errors.push("Пожелания не должны превышать 500 символов");
    }

    if (errors.length > 0) {
      if (els.recipeModalError) {
        els.recipeModalError.textContent = errors.join(". ");
        els.recipeModalError.hidden = false;
      }
      return;
    }

    const payload = {
      name,
      base,
      volume,
      milk,
      shots: shotsRaw,
      syrup,
      sugar,
      temperature,
      toppings,
      custom_notes: customNotes,
      is_favorite: isFavorite,
      is_usual: isUsual,
    };

    const isCreate = state.recipeModalMode === "create";
    const url = isCreate
      ? `/api/customers/${encodeURIComponent(customerId)}/recipes`
      : `/api/recipes/${encodeURIComponent(state.editingRecipeId)}`;
    const method = isCreate ? "POST" : "PATCH";

    const { res, data } = await apiJson(url, {
      method,
      body: JSON.stringify(payload),
    });
    if (res.status === 401) return;

    if (!res.ok) {
      const apiErr = extractApiError(data);
      const fe = apiErr.fieldErrors ?? {};
      const fieldMap = {
        name: els.recipeNameInput,
        base: els.recipeBaseSelect,
        volume: els.recipeVolumeSelect,
        milk: els.recipeMilkSelect,
        shots: els.recipeShotsInput,
        syrup: els.recipeSyrupSelect,
        sugar: els.recipeSugarSelect,
        temperature: els.recipeTemperatureSelect,
        toppings: els.recipeToppingsSelect,
        custom_notes: els.recipeNotesInput,
      };
      for (const [key, fieldEl] of Object.entries(fieldMap)) {
        if (fe[key] && fieldEl) {
          fieldEl.classList.add("field-error");
          fieldEl.setAttribute("aria-invalid", "true");
        }
      }
      if (els.recipeModalError) {
        els.recipeModalError.textContent = apiErr.message || "Ошибка сохранения рецепта";
        els.recipeModalError.hidden = false;
      }
      return;
    }

    closeRecipeModal();
    await loadCustomerProfile(customerId);
    const nextUsual = state.selectedCustomerData?.recipes?.find((r) => r.is_usual) ?? null;
    await syncSearchRowOrderCount(customerId, undefined, nextUsual);
    showStatus(isCreate ? "Рецепт добавлен" : "Рецепт обновлён");
  });

  on(els.recipesList, "click", async (e) => {
    const btn = e.target instanceof Element ? e.target.closest("button") : null;
    if (!btn) return;
    const action = btn.dataset.action;
    const recipeId = Number(btn.dataset.recipeId);
    const customerId = state.selectedCustomerData?.customer?.id;
    const recipe = state.selectedCustomerData?.recipes?.find((r) => Number(r.id) === recipeId);
    if (!recipe || !customerId) return;

    if (action === "repeat-recipe") {
      await placeOrder({ customer_id: customerId, recipe_id: recipe.id });
    } else if (action === "toggle-favorite" || action === "toggle-usual") {
      const patch =
        action === "toggle-favorite"
          ? { is_favorite: !recipe.is_favorite }
          : { is_usual: !recipe.is_usual };
      const { res, data } = await apiJson(`/api/recipes/${encodeURIComponent(recipe.id)}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      if (!res.ok) {
        const apiErr = extractApiError(data);
        showStatus(apiErr.message || "Не удалось обновить рецепт");
        return;
      }
      await loadCustomerProfile(customerId);
      const nextUsual = state.selectedCustomerData?.recipes?.find((r) => r.is_usual) ?? null;
      await syncSearchRowOrderCount(customerId, undefined, nextUsual);
    } else if (action === "edit-recipe") {
      openRecipeModal("edit", recipe);
    } else if (action === "delete-recipe") {
      state.deletingRecipeId = recipe.id;
      if (els.deleteRecipeDesc) {
        els.deleteRecipeDesc.textContent = `Удалить рецепт «${recipe.name}»? Исторические заказы сохранятся.`;
      }
      if (els.deleteRecipeModal) els.deleteRecipeModal.hidden = false;
    }
  });

  on(els.cancelDeleteRecipeBtn, "click", () => {
    state.deletingRecipeId = null;
    if (els.deleteRecipeModal) els.deleteRecipeModal.hidden = true;
  });

  on(els.confirmDeleteRecipeBtn, "click", async () => {
    const recipeId = state.deletingRecipeId;
    const customerId = state.selectedCustomerData?.customer?.id;
    if (!recipeId || !customerId) return;
    const { res, data } = await apiJson(`/api/recipes/${encodeURIComponent(recipeId)}`, {
      method: "DELETE",
    });
    if (els.deleteRecipeModal) els.deleteRecipeModal.hidden = true;
    state.deletingRecipeId = null;
    if (!res.ok) {
      const apiErr = extractApiError(data);
      showStatus(apiErr.message || "Не удалось удалить рецепт");
      return;
    }
    await loadCustomerProfile(customerId);
    const nextUsual = state.selectedCustomerData?.recipes?.find((r) => r.is_usual) ?? null;
    await syncSearchRowOrderCount(customerId, undefined, nextUsual);
    showStatus("Рецепт удалён");
  });

  on(els.ordersHistoryList, "click", async (e) => {
    const btn = e.target instanceof Element ? e.target.closest("button") : null;
    if (!btn || btn.dataset.action !== "repeat-history-order") return;
    const orderId = Number(btn.dataset.orderId);
    const customerId = state.selectedCustomerData?.customer?.id;
    if (!orderId || !customerId) return;
    await placeOrder({ customer_id: customerId, source_order_id: orderId });
  });

  on(els.undoDismissBtn, "click", clearUndoToast);

  on(els.undoOrderBtn, "click", async () => {
    const orderId = els.undoOrderBtn?.dataset.orderId;
    if (!orderId) return;
    els.undoOrderBtn.disabled = true;
    const { res, data } = await apiJson(`/api/orders/${encodeURIComponent(orderId)}/undo`, {
      method: "POST",
    });
    clearUndoToast();
    if (!res.ok) {
      const apiErr = extractApiError(data);
      showStatus(
        apiErr.code === "UNDO_WINDOW_EXPIRED"
          ? "Время отмены (10 сек) истекло"
          : apiErr.message || "Не удалось отменить заказ",
      );
      return;
    }
    const customerId = data?.order?.customer_id ?? state.selectedCustomerData?.customer?.id;
    const nextOrderCount = data?.customerOrderCount ?? data?.customer_order_count;
    if (customerId) {
      await syncSearchRowOrderCount(customerId, nextOrderCount);
      if (Number(state.selectedCustomerData?.customer?.id) === Number(customerId)) {
        await loadCustomerProfile(customerId);
      }
    }
    showStatus("Заказ отменён");
  });

  // Danger Zone PD Erasure (Admin only)
  on(els.dangerZone, "click", (e) => {
    const btn = e.target instanceof Element ? e.target.closest("#erase-customer-btn") : null;
    if (!btn || state.role !== "admin" || !state.selectedCustomerData?.customer) return;
    if (els.eraseModalDesc) {
      els.eraseModalDesc.textContent = `Удалить персональные данные гостя «${state.selectedCustomerData.customer.name}» по 152-ФЗ? Действие необратимо.`;
    }
    if (els.eraseModal) els.eraseModal.hidden = false;
  });

  on(els.cancelEraseBtn, "click", () => {
    if (els.eraseModal) els.eraseModal.hidden = true;
  });

  on(els.confirmEraseBtn, "click", async () => {
    if (state.role !== "admin") return;
    const customerId = state.selectedCustomerData?.customer?.id;
    if (!customerId) return;

    const activeCafe = getActiveCafe();
    const { res, data } = await apiJson(`/api/customers/${encodeURIComponent(customerId)}`, {
      method: "DELETE",
      body: JSON.stringify(activeCafe ? { cafe_id: activeCafe.id } : {}),
    });

    if (els.eraseModal) els.eraseModal.hidden = true;
    if (!res.ok) {
      const apiErr = extractApiError(data);
      showStatus(apiErr.message || "Не удалось удалить ПДн");
      return;
    }

    state.selectedCustomerData = null;
    state.searchResults = state.searchResults.filter((c) => Number(c.id) !== Number(customerId));
    renderSearchResults();
    renderCustomerProfile();
    showStatus("ПДн гостя удалены и зафиксированы в Audit Log");
  });

  // Admin Panel Event Delegation
  on(els.adminPanel, "click", async (e) => {
    if (state.role !== "admin") return;
    const btn = e.target instanceof Element ? e.target.closest("button") : null;
    if (!btn) return;
    if (btn.id === "back-to-counter-btn") {
      state.adminViewOpen = false;
      renderAdminVisibility();
    } else if (btn.id === "refresh-logs-btn") {
      await loadAdminLogs();
    }
  });

  on(els.adminPanel, "submit", async (e) => {
    if (state.role !== "admin") return;
    e.preventDefault();
    const form = e.target;
    if (!(form instanceof HTMLFormElement)) return;

    if (form.dataset.cafeEditId) {
      const cafeId = Number(form.dataset.cafeEditId);
      const name = form.querySelector('input[name="name"]')?.value?.trim() ?? "";
      const address = form.querySelector('input[name="address"]')?.value?.trim() ?? "";
      if (!name || name.length > 120 || !address || address.length > 240) {
        showStatus("Заполните название (1–120) и адрес (1–240) кофейни");
        return;
      }
      const { res, data } = await apiJson(`/api/cafes/${encodeURIComponent(cafeId)}`, {
        method: "PATCH",
        body: JSON.stringify({ name, address }),
      });
      if (!res.ok) {
        const apiErr = extractApiError(data);
        showStatus(apiErr.message || "Ошибка сохранения кофейни");
        return;
      }
      const updated = data?.cafe ?? data;
      state.cafes = state.cafes.map((c) => (Number(c.id) === cafeId ? updated : c));
      renderTopBarAndCafeState();
      renderAdminPanel();
      showStatus("Метаданные кофейни обновлены");
      return;
    }

    if (form.id === "admin-pin-form") {
      const pinInput = form.querySelector('input[name="pin"]');
      const feedback = form.querySelector("#admin-pin-feedback");
      const pin = pinInput?.value?.trim() ?? "";
      if (!/^\d{4,16}$/.test(pin)) {
        if (feedback) {
          feedback.className = "alert-error";
          feedback.textContent = "PIN должен содержать от 4 до 16 цифр";
          feedback.hidden = false;
        }
        return;
      }
      const { res, data } = await apiJson("/api/admin/barista-pin", {
        method: "POST",
        body: JSON.stringify({ pin }),
      });
      if (!res.ok) {
        const apiErr = extractApiError(data);
        if (feedback) {
          feedback.className = "alert-error";
          feedback.textContent = apiErr.message || "Ошибка обновления PIN";
          feedback.hidden = false;
        }
        return;
      }
      if (pinInput) pinInput.value = "";
      if (feedback) {
        feedback.className = "alert-success";
        feedback.textContent = "Barista PIN успешно обновлён";
        feedback.hidden = false;
      }
    }
  });

  // Boot auth check
  try {
    const { res, data } = await apiJson("/api/auth/me");
    if (
      res.ok &&
      data?.authenticated !== false &&
      (data?.role === "barista" || data?.role === "admin")
    ) {
      state.role = data.role;
      if (els.loginOverlay) els.loginOverlay.hidden = true;
      if (els.appShell) els.appShell.hidden = false;
      renderAdminVisibility();
      await loadCafesAndModifiers();
    } else {
      handleLoggedOut("");
    }
  } catch {
    handleLoggedOut("");
  }

  return {
    getState: () => state,
    destroy() {
      destroyed = true;
      if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
      if (statusTimer) clearTimeout(statusTimer);
      clearUndoToast();
      for (const cleanup of cleanups) {
        cleanup();
      }
    },
  };
}

if (
  typeof window !== "undefined" &&
  typeof document !== "undefined" &&
  !window.__COFFEE_MEMORY_MANUAL_BOOT__
) {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      void bootTabletApp();
    });
  } else {
    void bootTabletApp();
  }
}
