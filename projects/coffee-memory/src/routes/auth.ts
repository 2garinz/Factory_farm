import { Hono } from "hono";
import { deleteCookie, setCookie } from "hono/cookie";
import type { EnvConfig } from "../config/env.js";
import { SESSION_COOKIE_NAME } from "../domain/crypto.js";
import { requireAuth, type AppEnv } from "../middleware/auth.js";
import { parseOptionalLimitQuery, readJsonObject } from "../middleware/request.js";
import type { LogRepo } from "../repositories/logRepo.js";
import type { AuthService } from "../services/authService.js";

/**
 * Authentication and Admin PIN / log endpoints (REQ-008, REQ-009, NFR-003).
 */

export interface AuthRoutesDeps {
  authService: AuthService;
  logRepo: LogRepo;
  env: EnvConfig;
}

export function createAuthRoutes({ authService, logRepo, env }: AuthRoutesDeps): Hono<AppEnv> {
  const routes = new Hono<AppEnv>();

  routes.post("/api/auth/login", async (c) => {
    const body = await readJsonObject(c);
    const result = authService.login({ pin: body.pin, role: body.role });

    setCookie(c, SESSION_COOKIE_NAME, result.token, {
      httpOnly: true,
      sameSite: "Lax",
      path: "/",
      maxAge: result.maxAgeSec,
      secure: env.COOKIE_SECURE,
    });

    return c.json({ role: result.role, expiresAt: result.expiresAt }, 200);
  });

  routes.post("/api/auth/logout", (c) => {
    deleteCookie(c, SESSION_COOKIE_NAME, {
      path: "/",
      httpOnly: true,
      sameSite: "Lax",
      secure: env.COOKIE_SECURE,
    });
    return c.json({ ok: true }, 200);
  });

  routes.get("/api/auth/me", requireAuth(), (c) => {
    return c.json({ authenticated: true, role: c.get("staffRole") }, 200);
  });

  routes.post("/api/admin/barista-pin", requireAuth("admin"), async (c) => {
    const body = await readJsonObject(c);
    const result = authService.rotateBaristaPin(body.pin);
    return c.json(result, 200);
  });

  routes.get("/api/admin/consent-logs", requireAuth("admin"), (c) => {
    const limit = parseOptionalLimitQuery(c.req.query("limit"), 100);
    const items = logRepo.listConsentLogs(limit);
    return c.json({ items }, 200);
  });

  routes.get("/api/admin/audit-logs", requireAuth("admin"), (c) => {
    const limit = parseOptionalLimitQuery(c.req.query("limit"), 100);
    const items = logRepo.listAuditLogs(limit);
    return c.json({ items }, 200);
  });

  return routes;
}
