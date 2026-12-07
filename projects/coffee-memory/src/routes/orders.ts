import { Hono } from "hono";
import { requireAuth, type AppEnv } from "../middleware/auth.js";
import { parsePositiveIntParam, readJsonObject } from "../middleware/request.js";
import type { OrderService } from "../services/orderService.js";

/**
 * 1-click order creation, 10s soft undo, and active recent order history routes (REQ-001, REQ-006, REQ-010).
 */

export function createOrderRoutes(orderService: OrderService): Hono<AppEnv> {
  const routes = new Hono<AppEnv>();

  routes.post("/api/customers/:id/usual-order", requireAuth(), async (c) => {
    const customerId = parsePositiveIntParam(c.req.param("id"), "id");
    const body = await readJsonObject(c);
    const result = orderService.createUsualOrder({
      customerId,
      cafeId: body.cafe_id,
    });
    return c.json(result, 201);
  });

  routes.post("/api/orders", requireAuth(), async (c) => {
    const body = await readJsonObject(c);
    const result = orderService.createOrder({
      customerId: body.customer_id,
      cafeId: body.cafe_id,
      recipeId: body.recipe_id,
      sourceOrderId: body.source_order_id,
    });
    return c.json(result, 201);
  });

  routes.post("/api/orders/:id/undo", requireAuth(), (c) => {
    const orderId = parsePositiveIntParam(c.req.param("id"), "id");
    const result = orderService.undoOrder(orderId);
    return c.json(result, 200);
  });

  routes.get("/api/customers/:id/orders", requireAuth(), (c) => {
    const customerId = parsePositiveIntParam(c.req.param("id"), "id");
    const items = orderService.listRecentActive(customerId, 20);
    return c.json({ items }, 200);
  });

  return routes;
}
