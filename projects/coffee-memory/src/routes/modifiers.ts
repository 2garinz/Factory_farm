import { Hono } from "hono";
import { MODIFIER_DICTIONARY } from "../domain/modifiers.js";
import { requireAuth, type AppEnv } from "../middleware/auth.js";

/**
 * Curated coffee modifier dictionary endpoint (REQ-004, AC-004.1).
 */

export function createModifierRoutes(): Hono<AppEnv> {
  const routes = new Hono<AppEnv>();

  routes.get("/api/modifiers", requireAuth(), (c) => {
    return c.json({ modifiers: MODIFIER_DICTIONARY }, 200);
  });

  return routes;
}
