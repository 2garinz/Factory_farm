import { Hono } from "hono";
import { requireAuth, type AppEnv } from "../middleware/auth.js";
import { parsePositiveIntParam, readJsonObject } from "../middleware/request.js";
import type { RecipeService } from "../services/recipeService.js";

/**
 * Guest coffee recipe CRUD routes (REQ-004, REQ-005).
 */

export function createRecipeRoutes(recipeService: RecipeService): Hono<AppEnv> {
  const routes = new Hono<AppEnv>();

  routes.post("/api/customers/:id/recipes", requireAuth(), async (c) => {
    const customerId = parsePositiveIntParam(c.req.param("id"), "id");
    const body = await readJsonObject(c);
    const result = recipeService.create(customerId, body);
    return c.json(result, 201);
  });

  routes.patch("/api/recipes/:id", requireAuth(), async (c) => {
    const recipeId = parsePositiveIntParam(c.req.param("id"), "id");
    const body = await readJsonObject(c);
    const result = recipeService.update(recipeId, body);
    return c.json(result, 200);
  });

  routes.delete("/api/recipes/:id", requireAuth(), (c) => {
    const recipeId = parsePositiveIntParam(c.req.param("id"), "id");
    const result = recipeService.delete(recipeId);
    return c.json(result, 200);
  });

  return routes;
}
