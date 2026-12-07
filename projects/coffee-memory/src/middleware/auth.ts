import type { MiddlewareHandler } from "hono";
import { getCookie } from "hono/cookie";
import { SESSION_COOKIE_NAME } from "../domain/crypto.js";
import { forbiddenError, unauthorizedError } from "../domain/errors.js";
import type { StaffRole } from "../domain/types.js";
import type { AuthService } from "../services/authService.js";

/**
 * Signed HttpOnly cookie session & RBAC middleware (REQ-009, AC-009.1, AC-009.2, NFR-003).
 * Strictly ignores unsigned headers such as raw x-role.
 */

export type AppVariables = {
  authService: AuthService;
  staffRole: StaffRole;
};

export type AppEnv = {
  Variables: AppVariables;
};

/**
 * Enforce authenticated session cookie (`cm_session`) and optional role requirement.
 * Returns 401 when cookie is missing/invalid/expired and 403 when admin role is required for barista.
 */
export function requireAuth(requiredRole?: StaffRole): MiddlewareHandler<AppEnv> {
  return async (c, next) => {
    const authService = c.get("authService");
    if (!authService) {
      throw new Error("authService is not bound to request context");
    }

    const token = getCookie(c, SESSION_COOKIE_NAME);
    const session = authService.verifyCookie(token);
    if (!session) {
      throw unauthorizedError("Authentication required");
    }

    if (requiredRole === "admin" && session.role !== "admin") {
      throw forbiddenError("Admin role required");
    }

    c.set("staffRole", session.role);
    await next();
  };
}
