import { Hono } from "hono";
import { methodNotAllowedError } from "../domain/errors.js";
import { requireAuth, type AppEnv } from "../middleware/auth.js";
import { parsePositiveIntParam, readJsonObject } from "../middleware/request.js";
import type { CafeService } from "../services/cafeService.js";

/**
 * Cafe listing and Admin metadata editing routes (REQ-001, REQ-009, AC-001.1, AC-009.2, AC-009.3).
 */

export function createCafeRoutes(cafeService: CafeService): Hono<AppEnv> {
  const routes = new Hono<AppEnv>();

  routes.get("/api/cafes", requireAuth(), (c) => {
    return c.json({ cafes: cafeService.list() }, 200);
  });

  routes.post("/api/cafes", requireAuth("admin"), (c) => {
    c.header("Allow", "GET");
    throw methodNotAllowedError("Adding cafes is not supported in MVP");
  });

  routes.patch("/api/cafes/:id", requireAuth("admin"), async (c) => {
    const id = parsePositiveIntParam(c.req.param("id"), "id");
    const body = await readJsonObject(c);
    const cafe = cafeService.updateMetadata(id, {
      name: body.name,
      address: body.address,
    });
    return c.json({ cafe }, 200);
  });

  routes.delete("/api/cafes/:id", requireAuth("admin"), (c) => {
    c.header("Allow", "PATCH");
    throw methodNotAllowedError("Deleting cafes is not supported in MVP");
  });

  return routes;
}
