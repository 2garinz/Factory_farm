import type { DatabaseSync } from "node:sqlite";
import { Hono } from "hono";
import type { AppEnv } from "../middleware/auth.js";

/**
 * Healthcheck endpoint verifying live SQLite connectivity (NFR-004).
 */

export function createHealthRoutes(db: DatabaseSync): Hono<AppEnv> {
  const routes = new Hono<AppEnv>();

  routes.get("/api/health", (c) => {
    const row = db.prepare("SELECT COUNT(*) AS cnt FROM cafes").get() as { cnt: number };
    return c.json(
      {
        ok: true,
        db: "connected",
        cafes: Number(row.cnt),
      },
      200,
    );
  });

  return routes;
}
