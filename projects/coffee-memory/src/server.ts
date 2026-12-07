import { serve } from "@hono/node-server";
import { createApp } from "./app.js";
import { loadEnv } from "./config/env.js";
import { bootstrapDatabase } from "./db/seed.js";

/**
 * Coffee Memory HTTP server entrypoint with idempotent DB bootstrap and graceful shutdown.
 */

const env = loadEnv();
const includeDemoData =
  process.env.SEED_DEMO_DATA === "true" || process.env.SEED_DEMO_DATA === "1";

const { db } = bootstrapDatabase(env.DB_PATH, {
  baristaPin: env.BARISTA_PIN,
  adminPin: env.ADMIN_PIN,
  sessionSecret: env.SESSION_SECRET,
  auditSalt: env.AUDIT_SALT,
  includeDemoData,
});

const app = createApp({ db, env });

const server = serve(
  {
    fetch: app.fetch,
    port: env.PORT,
  },
  (info) => {
    console.log(`Coffee Memory listening on http://localhost:${info.port}`);
  },
);

let shuttingDown = false;
function shutdown(signal: string): void {
  if (shuttingDown) {
    return;
  }
  shuttingDown = true;
  console.log(`Received ${signal}, shutting down gracefully...`);
  server.close(() => {
    db.close();
    process.exit(0);
  });
}

process.on("SIGINT", () => shutdown("SIGINT"));
process.on("SIGTERM", () => shutdown("SIGTERM"));
