import { Hono, type Context } from "hono";
import { invalidCafeIdError } from "../domain/errors.js";
import { requireAuth, type AppEnv } from "../middleware/auth.js";
import {
  parsePositiveIntParam,
  readJsonObject,
  readOptionalJsonObject,
} from "../middleware/request.js";
import type { CustomerService } from "../services/customerService.js";

/**
 * Customer search, registration with PD consent, profile, QR SVG, token rotation, and Admin PD erasure routes.
 */

function resolveRequestOrigin(c: Context): string {
  const parsed = new URL(c.req.url);
  const rawProto = c.req.header("x-forwarded-proto")?.split(",")[0]?.trim().toLowerCase();
  const parsedProto = parsed.protocol.replace(":", "").toLowerCase();
  const fallbackProto = parsedProto === "https" || parsedProto === "http" ? parsedProto : "http";
  const proto = rawProto === "http" || rawProto === "https" ? rawProto : fallbackProto;

  const rawForwardedHost = c.req.header("x-forwarded-host")?.split(",")[0]?.trim();
  const candidateHost = rawForwardedHost || c.req.header("host") || parsed.host;
  const host =
    candidateHost && !/[\s/\\@]/.test(candidateHost) ? candidateHost : parsed.host;

  return host ? `${proto}://${host}` : parsed.origin;
}

function parseOptionalCafeIdFromDelete(
  queryRaw: string | undefined,
  body: Record<string, unknown>,
): number | null {
  let queryCafeId: number | undefined;
  if (queryRaw !== undefined) {
    const trimmed = queryRaw.trim();
    if (!/^[1-9]\d*$/.test(trimmed)) {
      throw invalidCafeIdError();
    }
    queryCafeId = Number.parseInt(trimmed, 10);
  }

  if ("cafe_id" in body && body.cafe_id !== undefined) {
    if (
      queryCafeId !== undefined &&
      body.cafe_id !== null &&
      body.cafe_id !== queryCafeId
    ) {
      throw invalidCafeIdError();
    }
    return body.cafe_id as number | null;
  }

  return queryCafeId ?? null;
}

export function createCustomerRoutes(customerService: CustomerService): Hono<AppEnv> {
  const routes = new Hono<AppEnv>();

  routes.get("/api/customers", requireAuth(), (c) => {
    const query = c.req.query("q") ?? "";
    const result = customerService.search(query);
    return c.json(result, 200);
  });

  routes.post("/api/customers", requireAuth(), async (c) => {
    const body = await readJsonObject(c);
    const actorRole = c.get("staffRole");
    const result = customerService.createWithConsent({
      name: body.name as string,
      phone: body.phone as string,
      notes: body.notes as string | undefined,
      consent_accepted: body.consent_accepted as boolean,
      consent_version: body.consent_version as string | undefined,
      cafe_id: body.cafe_id as number,
      actor_role: actorRole,
    });
    return c.json(result, 201);
  });

  routes.get("/api/customers/:id", requireAuth(), (c) => {
    const id = parsePositiveIntParam(c.req.param("id"), "id");
    const profile = customerService.getProfile(id);
    return c.json(profile, 200);
  });

  routes.patch("/api/customers/:id", requireAuth(), async (c) => {
    const id = parsePositiveIntParam(c.req.param("id"), "id");
    const body = await readJsonObject(c);
    const customer = customerService.update(id, {
      name: body.name,
      phone: body.phone,
      notes: body.notes,
    });
    return c.json({ customer }, 200);
  });

  routes.post("/api/customers/:id/rotate-share-token", requireAuth(), (c) => {
    const id = parsePositiveIntParam(c.req.param("id"), "id");
    const rotated = customerService.rotateShareToken(id);
    return c.json(rotated, 200);
  });

  routes.get("/api/customers/:id/qr.svg", requireAuth(), async (c) => {
    const id = parsePositiveIntParam(c.req.param("id"), "id");
    const origin = resolveRequestOrigin(c);
    const svg = await customerService.generateQrSvg(id, origin);
    c.header("Content-Type", "image/svg+xml; charset=utf-8");
    c.header("Cache-Control", "no-store");
    return c.body(svg, 200);
  });

  routes.delete("/api/customers/:id", requireAuth("admin"), async (c) => {
    const id = parsePositiveIntParam(c.req.param("id"), "id");
    const body = await readOptionalJsonObject(c);
    const cafeId = parseOptionalCafeIdFromDelete(c.req.query("cafe_id"), body);
    const actorRole = c.get("staffRole");
    const auditLog = customerService.eraseHybrid({
      customerId: id,
      actorRole,
      cafeId,
    });
    return c.json({ auditLog }, 200);
  });

  return routes;
}
