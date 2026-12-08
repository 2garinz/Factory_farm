/**
 * Todo Focus MVP Client Module (Vanilla ESM, Zero Frameworks)
 *
 * Traceability:
 * - REQ-001 (AC-001.1, AC-001.2, AC-001.3, AC-001.4): Task CRUD, edit mode,
 *   CSV tag splitting into JSON list[str], optional date without min=today ("" -> null).
 * - REQ-002 (AC-002.1, AC-002.2, AC-002.3): Status/tag/q filtering, empty state reset.
 * - REQ-003 (AC-003.1, AC-003.2, AC-003.4): Single fixed 25-minute (1500s) Pomodoro
 *   timer persisted in localStorage with UUID client_session_id and auto-reset.
 * - REQ-004 (AC-004.1, AC-004.2, AC-004.3): Markdown export preview, clipboard copy,
 *   and download=1 attachment trigger omitting empty tag/from/to parameters.
 * - REQ-005 (AC-005.1, AC-005.2, AC-005.3), NFR-001, NFR-002: Safe textContent and
 *   createTextNode DOM rendering without HTML string insertion; error banner preserving filters.
 */

export const FOCUS_DURATION_SEC = 1500;
export const TIMER_STORAGE_KEY = "todo_focus_timer_v1";

/** Split comma-separated tags input into trimmed non-empty strings (REQ-001, AC-001.4). */
export function parseTagsInput(raw) {
  return String(raw ?? "")
    .split(",")
    .map((item) => item.trim().replace(/ +/g, " "))
    .filter(Boolean);
}

/** Convert HTML date input value to YYYY-MM-DD or null when empty (REQ-001, AC-001.1, AC-005.1). */
export function normalizeDeadlineInput(raw) {
  const trimmed = String(raw ?? "").trim();
  return trimmed ? trimmed : null;
}

/** Build GET /api/tasks query string omitting empty tag/q parameters (REQ-002, AC-002.1..AC-002.3). */
export function buildTasksQuery(filters = {}) {
  const params = new URLSearchParams();
  const status = String(filters.status ?? "all").trim();
  if (status) {
    params.set("status", status);
  }
  const tag = String(filters.tag ?? "").trim();
  if (tag) {
    params.set("tag", tag);
  }
  const q = String(filters.q ?? "").trim();
  if (q) {
    params.set("q", q);
  }
  const qs = params.toString();
  return qs ? `/api/tasks?${qs}` : "/api/tasks";
}

/** Build GET /api/export/markdown query string omitting empty tag/from/to (REQ-004, AC-004.3). */
export function buildExportQuery({ tag = "", from = "", to = "", download = false } = {}) {
  const params = new URLSearchParams();
  const cleanTag = String(tag ?? "").trim();
  const cleanFrom = String(from ?? "").trim();
  const cleanTo = String(to ?? "").trim();
  if (cleanTag) {
    params.set("tag", cleanTag);
  }
  if (cleanFrom) {
    params.set("from", cleanFrom);
  }
  if (cleanTo) {
    params.set("to", cleanTo);
  }
  if (download) {
    params.set("download", "1");
  }
  const qs = params.toString();
  return qs ? `/api/export/markdown?${qs}` : "/api/export/markdown";
}

/** Format integer seconds as MM:SS countdown string (REQ-003). */
export function formatCountdown(totalSeconds) {
  const safe = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

/** Generate UUID v4 client_session_id with Web Crypto fallback (REQ-003, AC-003.4). */
export function generateSessionUuid() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  if (globalThis.crypto && typeof globalThis.crypto.getRandomValues === "function") {
    const bytes = new Uint8Array(16);
    globalThis.crypto.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }
  return `tf-${Date.now().toString(16)}-${Math.random().toString(16).slice(2, 14)}`;
}

/** Create fresh 1500-second running timer state for an active task (REQ-003, AC-003.1). */
export function createTimerState(task, nowMs = Date.now(), sessionId = generateSessionUuid()) {
  return {
    taskId: Number(task.id),
    taskTitle: String(task.title ?? ""),
    clientSessionId: String(sessionId),
    status: "running",
    remainingSec: FOCUS_DURATION_SEC,
    targetEndMs: nowMs + FOCUS_DURATION_SEC * 1000,
  };
}

/** Compute remaining seconds for running or paused timer state (REQ-003, AC-003.2). */
export function computeRemainingSec(timer, nowMs = Date.now()) {
  if (!timer) {
    return 0;
  }
  if (timer.status === "paused") {
    return Math.max(0, Math.floor(Number(timer.remainingSec) || 0));
  }
  return Math.max(0, Math.ceil((Number(timer.targetEndMs) - nowMs) / 1000));
}

/** Transition running timer state into paused snapshot preserving remainingSec (AC-003.2). */
export function pauseTimerState(timer, nowMs = Date.now()) {
  if (!timer || timer.status !== "running") {
    return timer;
  }
  return {
    ...timer,
    status: "paused",
    remainingSec: computeRemainingSec(timer, nowMs),
    targetEndMs: null,
  };
}

/** Transition paused timer state back to running countdown (AC-003.2). */
export function resumeTimerState(timer, nowMs = Date.now()) {
  if (!timer || timer.status !== "paused") {
    return timer;
  }
  const remaining = Math.max(1, Math.floor(Number(timer.remainingSec) || FOCUS_DURATION_SEC));
  return {
    ...timer,
    status: "running",
    remainingSec: remaining,
    targetEndMs: nowMs + remaining * 1000,
  };
}

/** Clear timer when target task is missing (on unfiltered load) or status === "done" (AC-003.2). */
export function reconcileTimerWithTasks(timer, tasks, isUnfilteredList) {
  if (!timer || !Array.isArray(tasks)) {
    return timer ?? null;
  }
  const match = tasks.find((item) => item.id === timer.taskId);
  if (match) {
    if (match.status === "done") {
      return null;
    }
    return {
      ...timer,
      taskTitle: String(match.title ?? timer.taskTitle ?? ""),
    };
  }
  return isUnfilteredList ? null : timer;
}

/** Normalize API error object into safe plain strings for banner rendering (AC-005.3). */
export function extractErrorDetails(err) {
  if (!err) {
    return { message: "Неизвестная ошибка", fieldEntries: [] };
  }
  const message = String(err.message || "Ошибка запроса к серверу");
  const rawFields = err.fieldErrors && typeof err.fieldErrors === "object" ? err.fieldErrors : {};
  const fieldEntries = Object.entries(rawFields).map(([field, detail]) => [
    String(field),
    String(detail),
  ]);
  return { message, fieldEntries };
}

class ApiError extends Error {
  constructor(status, message, code = "HTTP_ERROR", fieldErrors = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.fieldErrors = fieldErrors;
  }
}

async function apiRequest(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(url, { ...options, headers });
  if (response.status === 204) {
    return { status: 204, data: null, headers: response.headers };
  }
  const contentType = response.headers.get("content-type") || "";
  const rawText = await response.text();
  let parsed = null;
  if (rawText && (contentType.includes("application/json") || (!response.ok && rawText.trim().startsWith("{")))) {
    try {
      parsed = JSON.parse(rawText);
    } catch {
      parsed = null;
    }
  }
  if (!response.ok) {
    throw new ApiError(
      response.status,
      parsed?.error?.message || `Ошибка сервера (HTTP ${response.status})`,
      parsed?.error?.code || "HTTP_ERROR",
      parsed?.error?.fieldErrors || {},
    );
  }
  return { status: response.status, data: parsed ?? rawText, headers: response.headers };
}

function readStoredTimer() {
  try {
    const raw = globalThis.localStorage?.getItem(TIMER_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw);
    if (
      !parsed ||
      typeof parsed !== "object" ||
      typeof parsed.taskId !== "number" ||
      !Number.isFinite(parsed.taskId) ||
      typeof parsed.clientSessionId !== "string" ||
      !parsed.clientSessionId ||
      (parsed.status !== "running" && parsed.status !== "paused")
    ) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function writeStoredTimer(timer) {
  try {
    if (!timer) {
      globalThis.localStorage?.removeItem(TIMER_STORAGE_KEY);
      return;
    }
    globalThis.localStorage?.setItem(TIMER_STORAGE_KEY, JSON.stringify(timer));
  } catch {
    // Ignore storage quota / privacy mode failures gracefully.
  }
}

function parseAttachmentFilename(dispositionHeader) {
  if (!dispositionHeader) {
    return "todo-focus-report.md";
  }
  const match = /filename="([^"]+)"/i.exec(dispositionHeader);
  return match && match[1] ? match[1] : "todo-focus-report.md";
}

function initApp() {
  const dom = {
    statActive: document.getElementById("stat-active"),
    statOverdue: document.getElementById("stat-overdue"),
    statDone: document.getElementById("stat-done"),
    statSessions: document.getElementById("stat-sessions"),
    errorBanner: document.getElementById("error-banner"),
    errorTitle: document.getElementById("error-title"),
    errorMessage: document.getElementById("error-message"),
    errorFields: document.getElementById("error-fields"),
    errorDismissBtn: document.getElementById("error-dismiss-btn"),
    statusToast: document.getElementById("status-toast"),
    timerCard: document.getElementById("timer-card"),
    timerBadge: document.getElementById("timer-badge"),
    timerTaskTitle: document.getElementById("timer-task-title"),
    timerDisplay: document.getElementById("timer-display"),
    timerProgressBar: document.getElementById("timer-progress-bar"),
    timerPauseBtn: document.getElementById("timer-pause-btn"),
    timerResumeBtn: document.getElementById("timer-resume-btn"),
    timerResetBtn: document.getElementById("timer-reset-btn"),
    taskFormHeading: document.getElementById("task-form-heading"),
    taskEditPill: document.getElementById("task-edit-pill"),
    taskForm: document.getElementById("task-form"),
    taskTitleInput: document.getElementById("task-title"),
    taskPriorityInput: document.getElementById("task-priority"),
    taskDeadlineInput: document.getElementById("task-deadline"),
    taskTagsInput: document.getElementById("task-tags"),
    taskSubmitBtn: document.getElementById("task-submit-btn"),
    taskCancelBtn: document.getElementById("task-cancel-btn"),
    filtersForm: document.getElementById("filters-form"),
    filterStatusInput: document.getElementById("filter-status"),
    filterTagInput: document.getElementById("filter-tag"),
    filterQInput: document.getElementById("filter-q"),
    filterResetBtn: document.getElementById("filter-reset-btn"),
    tasksTotalLabel: document.getElementById("tasks-total-label"),
    tasksLoading: document.getElementById("tasks-loading"),
    tasksEmpty: document.getElementById("tasks-empty"),
    tasksEmptyText: document.getElementById("tasks-empty-text"),
    emptyResetFiltersBtn: document.getElementById("empty-reset-filters-btn"),
    tasksList: document.getElementById("tasks-list"),
    exportTagInput: document.getElementById("export-tag"),
    exportFromInput: document.getElementById("export-from"),
    exportToInput: document.getElementById("export-to"),
    exportPreviewBtn: document.getElementById("export-preview-btn"),
    exportCopyBtn: document.getElementById("export-copy-btn"),
    exportDownloadBtn: document.getElementById("export-download-btn"),
    exportPreviewWrap: document.getElementById("export-preview-wrap"),
    exportHideBtn: document.getElementById("export-hide-btn"),
    exportPreview: document.getElementById("export-preview"),
  };

  const state = {
    tasks: [],
    total: 0,
    editingTaskId: null,
    timer: readStoredTimer(),
    timerIntervalId: null,
    isSubmittingSession: false,
    toastTimeoutId: null,
  };

  function getFiltersFromInputs() {
    return {
      status: dom.filterStatusInput.value || "all",
      tag: dom.filterTagInput.value,
      q: dom.filterQInput.value,
    };
  }

  function isDefaultFilters(filters) {
    return (
      (filters.status || "all") === "all" &&
      !String(filters.tag || "").trim() &&
      !String(filters.q || "").trim()
    );
  }

  function hideError() {
    dom.errorBanner.hidden = true;
    dom.errorMessage.textContent = "";
    dom.errorFields.replaceChildren();
  }

  function showError(err) {
    const { message, fieldEntries } = extractErrorDetails(err);
    const statusLabel = err && typeof err.status === "number" ? `Ошибка HTTP ${err.status}` : "Ошибка запроса";
    dom.errorTitle.textContent = statusLabel;
    dom.errorMessage.textContent = message;
    const nodes = fieldEntries.map(([field, detail]) => {
      const li = document.createElement("li");
      li.appendChild(document.createTextNode(`${field}: ${detail}`));
      return li;
    });
    dom.errorFields.replaceChildren(...nodes);
    dom.errorBanner.hidden = false;
  }

  function showToast(message) {
    if (state.toastTimeoutId !== null) {
      globalThis.clearTimeout(state.toastTimeoutId);
    }
    dom.statusToast.textContent = message;
    dom.statusToast.hidden = false;
    state.toastTimeoutId = globalThis.setTimeout(() => {
      dom.statusToast.hidden = true;
      state.toastTimeoutId = null;
    }, 3200);
  }

  function stopTimerInterval() {
    if (state.timerIntervalId !== null) {
      globalThis.clearInterval(state.timerIntervalId);
      state.timerIntervalId = null;
    }
  }

  function clearTimer() {
    stopTimerInterval();
    state.timer = null;
    writeStoredTimer(null);
    renderTimer();
    renderTasks();
  }

  function startTimerInterval() {
    stopTimerInterval();
    state.timerIntervalId = globalThis.setInterval(() => {
      tickTimer();
    }, 250);
  }

  function renderTimer() {
    const timer = state.timer;
    dom.timerCard.classList.remove("is-running", "is-paused");

    if (!timer) {
      dom.timerBadge.textContent = "Ожидание";
      dom.timerBadge.className = "badge badge-muted";
      dom.timerTaskTitle.textContent = "Выберите активную задачу в списке, чтобы начать 25-минутную сессию.";
      dom.timerDisplay.textContent = formatCountdown(FOCUS_DURATION_SEC);
      dom.timerProgressBar.style.width = "0%";
      dom.timerPauseBtn.disabled = true;
      dom.timerResumeBtn.disabled = true;
      dom.timerResetBtn.disabled = true;
      return;
    }

    const remaining = computeRemainingSec(timer);
    const elapsedPct = Math.min(100, Math.max(0, ((FOCUS_DURATION_SEC - remaining) / FOCUS_DURATION_SEC) * 100));
    dom.timerDisplay.textContent = formatCountdown(remaining);
    dom.timerProgressBar.style.width = `${elapsedPct.toFixed(1)}%`;
    dom.timerTaskTitle.replaceChildren(document.createTextNode(`Задача #${timer.taskId}: ${timer.taskTitle}`));

    if (state.isSubmittingSession) {
      dom.timerBadge.textContent = "Сохранение...";
      dom.timerBadge.className = "badge badge-accent";
      dom.timerPauseBtn.disabled = true;
      dom.timerResumeBtn.disabled = true;
      dom.timerResetBtn.disabled = true;
      return;
    }

    if (timer.status === "running") {
      dom.timerCard.classList.add("is-running");
      dom.timerBadge.textContent = "Идёт фокус";
      dom.timerBadge.className = "badge badge-accent";
      dom.timerPauseBtn.disabled = false;
      dom.timerResumeBtn.disabled = true;
      dom.timerResetBtn.disabled = false;
    } else {
      dom.timerCard.classList.add("is-paused");
      dom.timerBadge.textContent = "Пауза";
      dom.timerBadge.className = "badge badge-low";
      dom.timerPauseBtn.disabled = true;
      dom.timerResumeBtn.disabled = false;
      dom.timerResetBtn.disabled = false;
    }
  }

  async function completeActiveTimer() {
    if (!state.timer || state.isSubmittingSession) {
      return;
    }
    stopTimerInterval();
    state.isSubmittingSession = true;
    const { taskId, clientSessionId } = state.timer;
    renderTimer();

    try {
      await apiRequest(`/api/tasks/${taskId}/focus-sessions`, {
        method: "POST",
        body: JSON.stringify({
          duration_sec: FOCUS_DURATION_SEC,
          client_session_id: clientSessionId,
        }),
      });
      hideError();
      clearTimer();
      showToast("Фокус-сессия 25:00 успешно сохранена (+1)");
      await loadTasks();
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 409 || err.status === 400)) {
        clearTimer();
        showError(err);
        await loadTasks();
      } else {
        if (state.timer && state.timer.status === "running") {
          state.timer = { ...state.timer, status: "paused", remainingSec: 0, targetEndMs: null };
          writeStoredTimer(state.timer);
        }
        showError(err);
      }
    } finally {
      state.isSubmittingSession = false;
      renderTimer();
    }
  }

  function tickTimer() {
    if (!state.timer || state.timer.status !== "running") {
      return;
    }
    const remaining = computeRemainingSec(state.timer);
    if (remaining <= 0) {
      void completeActiveTimer();
      return;
    }
    renderTimer();
  }

  function startTimerForTask(task) {
    if (!task || task.status !== "active") {
      return;
    }
    hideError();
    state.timer = createTimerState(task);
    writeStoredTimer(state.timer);
    startTimerInterval();
    renderTimer();
    renderTasks();
  }

  function setCreateMode() {
    state.editingTaskId = null;
    dom.taskFormHeading.textContent = "Новая задача";
    dom.taskEditPill.hidden = true;
    dom.taskSubmitBtn.textContent = "Добавить задачу";
    dom.taskCancelBtn.hidden = true;
    dom.taskForm.reset();
    dom.taskPriorityInput.value = "medium";
  }

  function setEditMode(task) {
    state.editingTaskId = task.id;
    dom.taskFormHeading.textContent = `Редактирование #${task.id}`;
    dom.taskEditPill.hidden = false;
    dom.taskSubmitBtn.textContent = "Сохранить изменения";
    dom.taskCancelBtn.hidden = false;
    dom.taskTitleInput.value = task.title ?? "";
    dom.taskPriorityInput.value = task.priority ?? "medium";
    dom.taskDeadlineInput.value = task.deadline ?? "";
    dom.taskTagsInput.value = Array.isArray(task.tags) ? task.tags.join(", ") : "";
    dom.taskTitleInput.focus();
  }

  function renderStats(items) {
    let activeCount = 0;
    let overdueCount = 0;
    let doneCount = 0;
    let sessionsSum = 0;
    for (const item of items) {
      if (item.status === "done") {
        doneCount += 1;
      } else {
        activeCount += 1;
      }
      if (item.is_overdue) {
        overdueCount += 1;
      }
      sessionsSum += Number(item.focus_sessions) || 0;
    }
    dom.statActive.textContent = String(activeCount);
    dom.statOverdue.textContent = String(overdueCount);
    dom.statDone.textContent = String(doneCount);
    dom.statSessions.textContent = String(sessionsSum);
    dom.tasksTotalLabel.textContent = `Найдено: ${state.total}`;
  }

  function buildBadge(label, className) {
    const span = document.createElement("span");
    span.className = `badge ${className}`;
    span.appendChild(document.createTextNode(label));
    return span;
  }

  function createTaskCard(task) {
    const card = document.createElement("article");
    card.className = "task-card";
    card.dataset.taskId = String(task.id);
    card.dataset.status = task.status;
    card.dataset.priority = task.priority;
    if (task.status === "done") {
      card.classList.add("is-done");
    }
    if (task.is_overdue) {
      card.classList.add("is-overdue");
    }
    const isTimerTarget = state.timer !== null && state.timer.taskId === task.id;
    if (isTimerTarget) {
      card.classList.add("is-timer-active");
    }

    const topRow = document.createElement("div");
    topRow.className = "task-top";

    const titleEl = document.createElement("h3");
    titleEl.className = "task-title";
    titleEl.appendChild(document.createTextNode(String(task.title ?? "")));

    const badgesWrap = document.createElement("div");
    badgesWrap.className = "task-badges";
    badgesWrap.appendChild(buildBadge(task.priority, `badge-${task.priority}`));
    if (task.status === "done") {
      badgesWrap.appendChild(buildBadge("Выполнена", "badge-done"));
    }
    if (task.is_overdue) {
      badgesWrap.appendChild(buildBadge("Просрочено", "badge-overdue"));
    }
    badgesWrap.appendChild(buildBadge(`Фокус: ${Number(task.focus_sessions) || 0}`, "badge-muted"));

    topRow.append(titleEl, badgesWrap);
    card.appendChild(topRow);

    const metaRow = document.createElement("div");
    metaRow.className = "task-meta";
    const addMetaItem = (text) => {
      const span = document.createElement("span");
      span.className = "meta-item";
      span.appendChild(document.createTextNode(text));
      metaRow.appendChild(span);
    };
    addMetaItem(`ID #${task.id}`);
    if (task.deadline) {
      addMetaItem(`Дедлайн: ${task.deadline}`);
    }
    if (task.completed_at) {
      addMetaItem(`Завершено: ${String(task.completed_at).slice(0, 10)}`);
    }
    card.appendChild(metaRow);

    if (Array.isArray(task.tags) && task.tags.length > 0) {
      const tagsWrap = document.createElement("div");
      tagsWrap.className = "task-tags";
      for (const tag of task.tags) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "tag-chip";
        chip.title = `Фильтровать по тегу: ${tag}`;
        chip.appendChild(document.createTextNode(String(tag)));
        chip.addEventListener("click", () => {
          dom.filterTagInput.value = String(tag);
          void loadTasks();
        });
        tagsWrap.appendChild(chip);
      }
      card.appendChild(tagsWrap);
    }

    const actionsRow = document.createElement("div");
    actionsRow.className = "task-actions";

    if (task.status === "active") {
      const focusBtn = document.createElement("button");
      focusBtn.type = "button";
      focusBtn.className = isTimerTarget ? "btn btn-secondary btn-sm" : "btn btn-primary btn-sm";
      focusBtn.dataset.action = "focus";
      focusBtn.disabled = isTimerTarget;
      focusBtn.textContent = isTimerTarget ? "Таймер активен" : "Фокус 25:00";
      focusBtn.addEventListener("click", () => {
        startTimerForTask(task);
      });
      actionsRow.appendChild(focusBtn);
    }

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "btn btn-secondary btn-sm";
    toggleBtn.dataset.action = "toggle-status";
    toggleBtn.textContent = task.status === "active" ? "Выполнить" : "Вернуть в работу";
    toggleBtn.addEventListener("click", () => {
      void toggleTaskStatus(task);
    });
    actionsRow.appendChild(toggleBtn);

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "btn btn-secondary btn-sm";
    editBtn.dataset.action = "edit";
    editBtn.textContent = "Изменить";
    editBtn.addEventListener("click", () => {
      setEditMode(task);
    });
    actionsRow.appendChild(editBtn);

    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "btn btn-danger btn-sm";
    deleteBtn.dataset.action = "delete";
    deleteBtn.textContent = "Удалить";
    deleteBtn.addEventListener("click", () => {
      void deleteTask(task);
    });
    actionsRow.appendChild(deleteBtn);

    card.appendChild(actionsRow);
    return card;
  }

  function renderTasks() {
    renderStats(state.tasks);
    if (state.tasks.length === 0) {
      dom.tasksList.replaceChildren();
      const filters = getFiltersFromInputs();
      dom.tasksEmptyText.textContent = isDefaultFilters(filters)
        ? "Список задач пока пуст. Создайте первую задачу слева."
        : "По заданным фильтрам задачи не найдены.";
      dom.tasksEmpty.hidden = false;
      return;
    }

    dom.tasksEmpty.hidden = true;
    const cards = state.tasks.map((task) => createTaskCard(task));
    dom.tasksList.replaceChildren(...cards);
  }

  async function loadTasks() {
    const filters = getFiltersFromInputs();
    const unfiltered = isDefaultFilters(filters);
    dom.tasksLoading.hidden = false;

    try {
      const { data } = await apiRequest(buildTasksQuery(filters));
      const items = Array.isArray(data?.items) ? data.items : [];
      state.tasks = items;
      state.total = Number.isFinite(data?.total) ? data.total : items.length;

      if (state.timer) {
        const reconciled = reconcileTimerWithTasks(state.timer, items, unfiltered);
        if (!reconciled) {
          stopTimerInterval();
          state.timer = null;
          writeStoredTimer(null);
        } else {
          state.timer = reconciled;
          writeStoredTimer(state.timer);
        }
      }

      renderTimer();
      renderTasks();

      if (state.timer && state.timer.status === "running" && computeRemainingSec(state.timer) <= 0) {
        await completeActiveTimer();
      }
    } catch (err) {
      showError(err);
    } finally {
      dom.tasksLoading.hidden = true;
    }
  }

  async function handleTaskSubmit(event) {
    event.preventDefault();
    const payload = {
      title: dom.taskTitleInput.value,
      priority: dom.taskPriorityInput.value || "medium",
      tags: parseTagsInput(dom.taskTagsInput.value),
      deadline: normalizeDeadlineInput(dom.taskDeadlineInput.value),
    };

    dom.taskSubmitBtn.disabled = true;
    try {
      if (state.editingTaskId !== null) {
        const { data } = await apiRequest(`/api/tasks/${state.editingTaskId}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        if (state.timer && data?.task && state.timer.taskId === data.task.id) {
          state.timer = { ...state.timer, taskTitle: data.task.title };
          writeStoredTimer(state.timer);
          renderTimer();
        }
        hideError();
        setCreateMode();
        showToast("Задача обновлена");
      } else {
        await apiRequest("/api/tasks", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        hideError();
        setCreateMode();
        showToast("Задача добавлена");
      }
      await loadTasks();
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
        if (state.timer && state.timer.taskId === state.editingTaskId) {
          clearTimer();
        }
      }
      showError(err);
    } finally {
      dom.taskSubmitBtn.disabled = false;
    }
  }

  async function toggleTaskStatus(task) {
    const nextStatus = task.status === "active" ? "done" : "active";
    try {
      await apiRequest(`/api/tasks/${task.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      hideError();
      if (nextStatus === "done" && state.timer && state.timer.taskId === task.id) {
        clearTimer();
      }
      await loadTasks();
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
        if (state.timer && state.timer.taskId === task.id) {
          clearTimer();
        }
      }
      showError(err);
    }
  }

  async function deleteTask(task) {
    try {
      await apiRequest(`/api/tasks/${task.id}`, { method: "DELETE" });
      hideError();
      if (state.timer && state.timer.taskId === task.id) {
        clearTimer();
      }
      if (state.editingTaskId === task.id) {
        setCreateMode();
      }
      showToast(`Задача #${task.id} удалена`);
      await loadTasks();
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
        if (state.timer && state.timer.taskId === task.id) {
          clearTimer();
        }
      }
      showError(err);
    }
  }

  function resetFilters() {
    dom.filterStatusInput.value = "all";
    dom.filterTagInput.value = "";
    dom.filterQInput.value = "";
    hideError();
    void loadTasks();
  }

  function getExportFilterValues() {
    return {
      tag: dom.exportTagInput.value,
      from: dom.exportFromInput.value,
      to: dom.exportToInput.value,
    };
  }

  async function previewMarkdownExport() {
    const url = buildExportQuery({ ...getExportFilterValues(), download: false });
    try {
      const { data } = await apiRequest(url);
      hideError();
      dom.exportPreview.textContent = String(data ?? "");
      dom.exportPreviewWrap.hidden = false;
    } catch (err) {
      showError(err);
    }
  }

  async function copyMarkdownExport() {
    const url = buildExportQuery({ ...getExportFilterValues(), download: false });
    try {
      const { data } = await apiRequest(url);
      const mdText = String(data ?? "");
      hideError();
      dom.exportPreview.textContent = mdText;
      dom.exportPreviewWrap.hidden = false;

      let copied = false;
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        try {
          await navigator.clipboard.writeText(mdText);
          copied = true;
        } catch {
          copied = false;
        }
      }
      if (!copied) {
        const helper = document.createElement("textarea");
        helper.value = mdText;
        helper.setAttribute("readonly", "");
        helper.style.position = "fixed";
        helper.style.opacity = "0";
        document.body.appendChild(helper);
        helper.select();
        document.execCommand("copy");
        helper.remove();
      }
      showToast("Markdown-отчёт скопирован в буфер обмена");
    } catch (err) {
      showError(err);
    }
  }

  async function downloadMarkdownExport() {
    const url = buildExportQuery({ ...getExportFilterValues(), download: true });
    try {
      const { data, headers } = await apiRequest(url);
      hideError();
      const mdText = String(data ?? "");
      const filename = parseAttachmentFilename(headers.get("content-disposition"));
      const blob = new Blob([mdText], { type: "text/markdown;charset=utf-8" });
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      globalThis.setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
      showToast("Файл отчёта .md скачан");
    } catch (err) {
      showError(err);
    }
  }

  dom.errorDismissBtn.addEventListener("click", hideError);
  dom.taskForm.addEventListener("submit", (event) => void handleTaskSubmit(event));
  dom.taskCancelBtn.addEventListener("click", setCreateMode);

  dom.filtersForm.addEventListener("submit", (event) => {
    event.preventDefault();
    void loadTasks();
  });
  dom.filterStatusInput.addEventListener("change", () => {
    void loadTasks();
  });
  dom.filterResetBtn.addEventListener("click", resetFilters);
  dom.emptyResetFiltersBtn.addEventListener("click", resetFilters);

  dom.timerPauseBtn.addEventListener("click", () => {
    if (!state.timer || state.timer.status !== "running") {
      return;
    }
    stopTimerInterval();
    state.timer = pauseTimerState(state.timer);
    writeStoredTimer(state.timer);
    renderTimer();
  });

  dom.timerResumeBtn.addEventListener("click", () => {
    if (!state.timer || state.timer.status !== "paused") {
      return;
    }
    state.timer = resumeTimerState(state.timer);
    writeStoredTimer(state.timer);
    startTimerInterval();
    renderTimer();
  });

  dom.timerResetBtn.addEventListener("click", () => {
    clearTimer();
    showToast("Таймер сброшен");
  });

  dom.exportPreviewBtn.addEventListener("click", () => void previewMarkdownExport());
  dom.exportCopyBtn.addEventListener("click", () => void copyMarkdownExport());
  dom.exportDownloadBtn.addEventListener("click", () => void downloadMarkdownExport());
  dom.exportHideBtn.addEventListener("click", () => {
    dom.exportPreviewWrap.hidden = true;
  });

  globalThis.addEventListener("storage", (event) => {
    if (event.key !== TIMER_STORAGE_KEY) {
      return;
    }
    state.timer = readStoredTimer();
    if (state.timer && state.timer.status === "running") {
      if (computeRemainingSec(state.timer) <= 0) {
        void completeActiveTimer();
      } else {
        startTimerInterval();
      }
    } else {
      stopTimerInterval();
    }
    renderTimer();
    renderTasks();
  });

  if (state.timer && state.timer.status === "running" && computeRemainingSec(state.timer) > 0) {
    startTimerInterval();
  }
  renderTimer();
  void loadTasks();
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initApp, { once: true });
  } else {
    initApp();
  }
}
