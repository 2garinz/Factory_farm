import fsSync from "node:fs";
import fs from "node:fs/promises";
import type { DatabaseSync } from "node:sqlite";
import path from "node:path";
import { Hono } from "hono";
import type { ContentfulStatusCode } from "hono/utils/http-status";
import { loadEnv, type EnvConfig } from "./config/env.js";
import { AppError } from "./domain/errors.js";
import type { AppEnv } from "./middleware/auth.js";
import { createRepositories } from "./repositories/index.js";
import { createAuthRoutes } from "./routes/auth.js";
import { createCafeRoutes } from "./routes/cafes.js";
import { createCustomerRoutes } from "./routes/customers.js";
import { createHealthRoutes } from "./routes/health.js";
import { createModifierRoutes } from "./routes/modifiers.js";
import { createOrderRoutes } from "./routes/orders.js";
import { createPublicRoutes } from "./routes/public.js";
import { createRecipeRoutes } from "./routes/recipes.js";
import { createAuthService } from "./services/authService.js";
import { createCafeService } from "./services/cafeService.js";
import { createCustomerService } from "./services/customerService.js";
import { createOrderService } from "./services/orderService.js";
import { createRecipeService } from "./services/recipeService.js";
import { createShareService } from "./services/shareService.js";

/**
 * Main Hono application factory wiring services, middleware, REST/SSR routes, and static tablet assets.
 */

export interface CreateAppOptions {
  db: DatabaseSync;
  env?: EnvConfig;
  publicDir?: string;
  nowMs?: () => number;
}

function resolveDefaultPublicDir(): string {
  const localPublic = path.resolve(import.meta.dirname, "public");
  if (fsSync.existsSync(localPublic)) {
    return localPublic;
  }
  const sourcePublic = path.resolve(import.meta.dirname, "..", "src", "public");
  if (fsSync.existsSync(sourcePublic)) {
    return sourcePublic;
  }
  return localPublic;
}

const FALLBACK_INDEX_HTML = `<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Coffee Memory</title>
</head>
<body>
  <main id="app"><h1>Coffee Memory</h1></main>
</body>
</html>`;

export function createApp(options: CreateAppOptions): Hono<AppEnv> {
  const { db } = options;
  const env = options.env ?? loadEnv();
  const nowMs = options.nowMs ?? (() => Date.now());
  const publicDir = options.publicDir ?? resolveDefaultPublicDir();

  const repos = createRepositories(db);

  const authService = createAuthService({
    staffRepo: repos.staffRepo,
    env,
    nowMs,
  });
  const cafeService = createCafeService({
    cafeRepo: repos.cafeRepo,
    nowMs,
  });
  const customerService = createCustomerService({
    customerRepo: repos.customerRepo,
    recipeRepo: repos.recipeRepo,
    orderRepo: repos.orderRepo,
    staffRepo: repos.staffRepo,
    env,
    nowMs,
  });
  const recipeService = createRecipeService({
    recipeRepo: repos.recipeRepo,
    nowMs,
  });
  const orderService = createOrderService({
    cafeRepo: repos.cafeRepo,
    customerRepo: repos.customerRepo,
    orderRepo: repos.orderRepo,
    nowMs,
  });
  const shareService = createShareService({
    customerRepo: repos.customerRepo,
    recipeRepo: repos.recipeRepo,
  });

  const app = new Hono<AppEnv>();

  app.onError((err, c) => {
    if (err instanceof AppError) {
      const errorPayload: {
        code: string;
        message: string;
        fieldErrors?: Record<string, string>;
        details?: Record<string, unknown>;
      } = {
        code: err.code,
        message: err.message,
      };
      if (err.fieldErrors && Object.keys(err.fieldErrors).length > 0) {
        errorPayload.fieldErrors = err.fieldErrors;
      }
      if (err.details && Object.keys(err.details).length > 0) {
        errorPayload.details = err.details;
      }
      return c.json({ error: errorPayload }, err.status as ContentfulStatusCode);
    }

    return c.json(
      {
        error: {
          code: "INTERNAL_SERVER_ERROR",
          message: "Internal server error",
        },
      },
      500,
    );
  });

  app.notFound((c) => {
    return c.json(
      {
        error: {
          code: "NOT_FOUND",
          message: "Resource not found",
        },
      },
      404,
    );
  });

  app.use("*", async (c, next) => {
    c.set("authService", authService);
    await next();
  });

  app.route("/", createHealthRoutes(db));
  app.route("/", createAuthRoutes({ authService, logRepo: repos.logRepo, env }));
  app.route("/", createCafeRoutes(cafeService));
  app.route("/", createCustomerRoutes(customerService));
  app.route("/", createModifierRoutes());
  app.route("/", createRecipeRoutes(recipeService));
  app.route("/", createOrderRoutes(orderService));
  app.route("/", createPublicRoutes({ shareService, publicDir }));

  const serveStaticAsset = async (
    fileName: string,
    contentType: string,
    fallbackHtml?: string,
  ) => {
    const filePath = path.join(publicDir, fileName);
    try {
      const content = await fs.readFile(filePath, "utf-8");
      return new Response(content, {
        status: 200,
        headers: { "Content-Type": contentType },
      });
    } catch {
      if (fallbackHtml !== undefined) {
        return new Response(fallbackHtml, {
          status: 200,
          headers: { "Content-Type": contentType },
        });
      }
      return new Response("Not Found", {
        status: 404,
        headers: { "Content-Type": "text/plain; charset=utf-8" },
      });
    }
  };

  app.get("/", () => serveStaticAsset("index.html", "text/html; charset=utf-8", FALLBACK_INDEX_HTML));
  app.get("/index.html", () =>
    serveStaticAsset("index.html", "text/html; charset=utf-8", FALLBACK_INDEX_HTML),
  );
  app.get("/styles.css", () => serveStaticAsset("styles.css", "text/css; charset=utf-8"));
  app.get("/app.js", () => serveStaticAsset("app.js", "application/javascript; charset=utf-8"));
  app.get("/my.js", () => serveStaticAsset("my.js", "application/javascript; charset=utf-8"));

  return app;
}
