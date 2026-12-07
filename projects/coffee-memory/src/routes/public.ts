import fs from "node:fs/promises";
import path from "node:path";
import { Hono } from "hono";
import { AppError, methodNotAllowedError } from "../domain/errors.js";
import type { AppEnv } from "../middleware/auth.js";
import type { PublicRecipeView, PublicShareView } from "../domain/types.js";
import type { ShareService } from "../services/shareService.js";

/**
 * Public read-only share JSON API & SSR HTML routes (/api/public/share/:token, /my, /my/:token)
 * enforcing XSS escaping, strict allowlist DTOs, 404 on revoked/erased tokens, and 405 on mutations (REQ-005, REQ-007, NFR-002, NFR-003).
 */

export interface PublicRoutesDeps {
  shareService: ShareService;
  publicDir: string;
}

export function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderRecipeCardHtml(recipe: PublicRecipeView): string {
  const badges: string[] = [];
  if (recipe.is_usual) {
    badges.push('<span class="badge badge-usual">Как обычно</span>');
  }
  if (recipe.is_favorite) {
    badges.push('<span class="badge badge-favorite">Избранное</span>');
  }
  const notesHtml =
    recipe.custom_notes.length > 0
      ? `<p class="recipe-notes">${escapeHtml(recipe.custom_notes)}</p>`
      : "";

  return `<article class="recipe-card">
  <header class="recipe-header">
    <h2>${escapeHtml(recipe.name)}</h2>
    ${badges.length > 0 ? `<div class="badges">${badges.join(" ")}</div>` : ""}
  </header>
  <dl class="recipe-params">
    <div><dt>Основа</dt><dd>${escapeHtml(recipe.base)}</dd></div>
    <div><dt>Объём</dt><dd>${escapeHtml(recipe.volume)}</dd></div>
    <div><dt>Молоко</dt><dd>${escapeHtml(recipe.milk)}</dd></div>
    <div><dt>Шоты</dt><dd>${escapeHtml(String(recipe.shots))}</dd></div>
    <div><dt>Сироп</dt><dd>${escapeHtml(recipe.syrup)}</dd></div>
    <div><dt>Сахар</dt><dd>${escapeHtml(recipe.sugar)}</dd></div>
    <div><dt>Температура</dt><dd>${escapeHtml(recipe.temperature)}</dd></div>
    <div><dt>Топпинги</dt><dd>${escapeHtml(recipe.toppings)}</dd></div>
  </dl>
  ${notesHtml}
</article>`;
}

function renderPublicShareHtml(payload: PublicShareView): string {
  const safeName = escapeHtml(payload.customer_name);
  const recipesHtml =
    payload.recipes.length > 0
      ? payload.recipes.map(renderRecipeCardHtml).join("\n")
      : '<p class="empty-state">У вас пока нет сохранённых рецептов.</p>';

  return `<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Мои рецепты — Coffee Memory</title>
  <link rel="stylesheet" href="/styles.css" />
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; margin: 0; padding: 16px; background: #faf7f2; color: #2b2118; }
    .share-container { max-width: 680px; margin: 0 auto; }
    .recipe-card { background: #fff; border: 1px solid #e5ddd3; border-radius: 12px; padding: 16px; margin-bottom: 12px; }
    .recipe-header { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
    .recipe-header h2 { margin: 0; font-size: 1.125rem; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }
    .badge-usual { background: #4a2c18; color: #fff; }
    .badge-favorite { background: #efe4d6; color: #4a2c18; }
    .recipe-params { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 8px; margin: 12px 0 0; }
    .recipe-params dt { font-size: 0.75rem; color: #6d5c4d; }
    .recipe-params dd { margin: 2px 0 0; font-weight: 600; }
    .recipe-notes { margin: 12px 0 0; padding-top: 8px; border-top: 1px dashed #e5ddd3; font-size: 0.9rem; }
  </style>
</head>
<body>
  <main class="share-container" data-readonly="true">
    <header>
      <p class="brand">Coffee Memory</p>
      <h1>Рецепты гостя: ${safeName}</h1>
    </header>
    <section aria-label="Сохранённые рецепты">
      ${recipesHtml}
    </section>
  </main>
</body>
</html>`;
}

function renderNotFoundHtml(): string {
  return `<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Ссылка недоступна — Coffee Memory</title>
  <link rel="stylesheet" href="/styles.css" />
</head>
<body>
  <main class="share-container">
    <h1>Ссылка не найдена или больше не активна</h1>
    <p>Обратитесь к бариста у стойки, чтобы получить новую персональную ссылку.</p>
  </main>
</body>
</html>`;
}

function renderMyLandingHtml(): string {
  return `<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Coffee Memory — Мои рецепты</title>
  <link rel="stylesheet" href="/styles.css" />
</head>
<body>
  <main class="share-container">
    <h1>Персональные рецепты Coffee Memory</h1>
    <p>Откройте персональную ссылку или отсканируйте QR-код у бариста.</p>
  </main>
</body>
</html>`;
}

const MUTATING_METHODS = ["POST", "PUT", "PATCH", "DELETE"] as const;

export function createPublicRoutes({ shareService, publicDir }: PublicRoutesDeps): Hono<AppEnv> {
  const routes = new Hono<AppEnv>();

  routes.get("/api/public/share/:token", (c) => {
    const token = c.req.param("token");
    const data = shareService.getPublicShare(token);
    c.header("Cache-Control", "no-store");
    return c.json(data, 200);
  });

  routes.on([...MUTATING_METHODS], "/api/public/share/:token", (c) => {
    c.header("Allow", "GET");
    throw methodNotAllowedError("Public share endpoint is read-only");
  });

  routes.on([...MUTATING_METHODS], "/api/public/share/*", (c) => {
    c.header("Allow", "GET");
    throw methodNotAllowedError("Public share endpoint is read-only");
  });

  routes.get("/my", async (c) => {
    try {
      const html = await fs.readFile(path.join(publicDir, "my.html"), "utf-8");
      c.header("Content-Type", "text/html; charset=utf-8");
      return c.body(html, 200);
    } catch {
      c.header("Content-Type", "text/html; charset=utf-8");
      return c.body(renderMyLandingHtml(), 200);
    }
  });

  routes.on([...MUTATING_METHODS], "/my", (c) => {
    c.header("Allow", "GET");
    throw methodNotAllowedError("Public share page is read-only");
  });

  routes.get("/my/:token", (c) => {
    const token = c.req.param("token");
    c.header("Cache-Control", "no-store");
    c.header("Content-Type", "text/html; charset=utf-8");
    try {
      const payload = shareService.getPublicShare(token);
      return c.body(renderPublicShareHtml(payload), 200);
    } catch (err) {
      if (err instanceof AppError && err.status === 404) {
        return c.body(renderNotFoundHtml(), 404);
      }
      throw err;
    }
  });

  routes.on([...MUTATING_METHODS], "/my/:token", (c) => {
    c.header("Allow", "GET");
    throw methodNotAllowedError("Public share page is read-only");
  });

  routes.on([...MUTATING_METHODS], "/my/*", (c) => {
    c.header("Allow", "GET");
    throw methodNotAllowedError("Public share page is read-only");
  });

  return routes;
}
