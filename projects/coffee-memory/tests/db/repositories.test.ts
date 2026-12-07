import { describe, expect, it } from "vitest";
import { AppError } from "../../src/domain/errors.js";
import { hashPin, verifyPin } from "../../src/domain/crypto.js";
import { openDatabase } from "../../src/db/connection.js";
import { applySchema } from "../../src/db/schema.js";
import { seedDatabase } from "../../src/db/seed.js";
import { createRepositories } from "../../src/repositories/index.js";

function setupRepoContext() {
  const db = openDatabase(":memory:");
  applySchema(db);
  const secrets = seedDatabase(db, {
    baristaPin: "1234",
    adminPin: "9999",
    sessionSecret: "test-session-secret",
    auditSalt: "test-audit-salt-secret",
  });
  const repos = createRepositories(db);
  return { db, repos, ...secrets };
}

describe("REQ-001..REQ-010 Transactional SQLite Repositories", () => {
  it("REQ-001 REQ-009 AC-001.2 AC-009.3 AC-009.4 lists 3 cafes, edits metadata, validates cafe_id, and rotates Barista PIN", () => {
    const { db, repos } = setupRepoContext();
    try {
      const cafes = repos.cafeRepo.list();
      expect(cafes).toHaveLength(3);
      expect(cafes.map((c) => c.id)).toEqual([1, 2, 3]);

      const updated = repos.cafeRepo.updateMetadata(2, {
        name: "Кофейня №2 — Покровка (обновл.)",
        address: "ул. Покровка, 30",
      });
      expect(updated.name).toBe("Кофейня №2 — Покровка (обновл.)");
      expect(updated.address).toBe("ул. Покровка, 30");

      expect(() => repos.cafeRepo.requireExists(999)).toThrow(AppError);
      try {
        repos.cafeRepo.requireExists(999);
      } catch (err) {
        expect((err as AppError).status).toBe(400);
        expect((err as AppError).code).toBe("INVALID_CAFE_ID");
      }

      const newHash = hashPin("5678");
      repos.staffRepo.setPinHash("barista", newHash);
      const fetched = repos.staffRepo.getPinHash("barista");
      expect(fetched).toBe(newHash);
      expect(verifyPin("5678", fetched!)).toBe(true);
      expect(verifyPin("1234", fetched!)).toBe(false);

      // System config & cafe error paths
      repos.staffRepo.setSystemConfig("session_secret", "updated-secret");
      expect(repos.staffRepo.getSystemConfig("session_secret")).toBe("updated-secret");
      expect(repos.staffRepo.getResolvedSecrets()).toEqual({
        sessionSecret: "updated-secret",
        auditSalt: "test-audit-salt-secret",
      });
      expect(repos.staffRepo.getResolvedSecrets({ SESSION_SECRET: "env-override" }).sessionSecret).toBe(
        "env-override",
      );

      expect(repos.cafeRepo.findById(-1)).toBeNull();
      expect(() => repos.cafeRepo.updateMetadata(999, { name: "Missing" })).toThrow(AppError);
      expect(() => repos.cafeRepo.updateMetadata(1, {})).toThrow(AppError);
      expect(() => repos.cafeRepo.updateMetadata(1, { name: "" })).toThrow(AppError);
    } finally {
      db.close();
    }
  });

  it("REQ-002 REQ-003 AC-002.1 AC-002.2 AC-002.3 AC-003.1 AC-003.2 AC-003.3 registers customer with consent, prevents duplicates, and searches by E.164 / last-4 / Cyrillic folded name", () => {
    const { db, repos } = setupRepoContext();
    try {
      const created = repos.customerRepo.createWithConsent({
        name: "Алёна Смирнова",
        phone: "8 (999) 123-45-67",
        notes: "Любит корицу",
        consent_accepted: true,
        consent_version: "v1.0-152fz",
        cafe_id: 1,
        actor_role: "barista",
      });

      expect(created.customer.phone_normalized).toBe("+79991234567");
      expect(created.customer.name_folded).toBe("алена смирнова");
      expect(created.customer.share_token.length).toBeGreaterThanOrEqual(22);
      expect(created.consentLog.customer_id).toBe(created.customer.id);
      expect(created.consentLog.cafe_id).toBe(1);
      expect(created.consentLog.actor_role).toBe("barista");

      // Duplicate phone rejects with 409 DUPLICATE_PHONE
      let dupErr: unknown;
      try {
        repos.customerRepo.createWithConsent({
          name: "Дубликат",
          phone: "9991234567",
          consent_accepted: true,
          cafe_id: 2,
          actor_role: "barista",
        });
      } catch (err) {
        dupErr = err;
      }
      expect(dupErr).toBeInstanceOf(AppError);
      expect((dupErr as AppError).status).toBe(409);
      expect((dupErr as AppError).code).toBe("DUPLICATE_PHONE");
      expect((dupErr as AppError).details?.existing_customer_id).toBe(created.customer.id);

      // Missing consent rejects with 400 CONSENT_REQUIRED
      let consentErr: unknown;
      try {
        repos.customerRepo.createWithConsent({
          name: "Без согласия",
          phone: "9990001122",
          consent_accepted: false,
          cafe_id: 1,
          actor_role: "barista",
        });
      } catch (err) {
        consentErr = err;
      }
      expect(consentErr).toBeInstanceOf(AppError);
      expect((consentErr as AppError).status).toBe(400);
      expect((consentErr as AppError).code).toBe("CONSENT_REQUIRED");

      // Invalid cafe_id rejects with 400 INVALID_CAFE_ID
      let cafeErr: unknown;
      try {
        repos.customerRepo.createWithConsent({
          name: "Плохая точка",
          phone: "9990001122",
          consent_accepted: true,
          cafe_id: 99,
          actor_role: "barista",
        });
      } catch (err) {
        cafeErr = err;
      }
      expect(cafeErr).toBeInstanceOf(AppError);
      expect((cafeErr as AppError).status).toBe(400);
      expect((cafeErr as AppError).code).toBe("INVALID_CAFE_ID");

      // International E.164 registration & search
      const intl = repos.customerRepo.createWithConsent({
        name: "John British",
        phone: "+447911123456",
        consent_accepted: true,
        cafe_id: 3,
        actor_role: "admin",
      });

      expect(repos.customerRepo.search("4567").map((c) => c.id)).toContain(created.customer.id);
      expect(repos.customerRepo.search("8 (999) 123").map((c) => c.id)).toContain(
        created.customer.id,
      );
      expect(repos.customerRepo.search("9991234567").map((c) => c.id)).toEqual([
        created.customer.id,
      ]);
      expect(repos.customerRepo.search("алена").map((c) => c.id)).toEqual([created.customer.id]);
      expect(repos.customerRepo.search("алёна").map((c) => c.id)).toEqual([created.customer.id]);
      expect(repos.customerRepo.search("+447911123456").map((c) => c.id)).toEqual([
        intl.customer.id,
      ]);
      expect(repos.customerRepo.search("несуществующий")).toEqual([]);
      expect(repos.customerRepo.search("а")).toEqual([]);

      // Update profile, lookup by phone/stats, and duplicate-phone guard on update
      expect(repos.customerRepo.findByPhone("8 (999) 123-45-67")?.id).toBe(created.customer.id);
      const withStats = repos.customerRepo.getByIdWithStats(created.customer.id);
      expect(withStats?.order_count).toBe(0);
      expect(repos.customerRepo.getByIdWithStats(99999)).toBeNull();

      const updatedCust = repos.customerRepo.update(created.customer.id, {
        name: "Алёна Обновлённая",
        notes: "Без сахара",
      });
      expect(updatedCust.name_folded).toBe("алена обновленная");
      expect(updatedCust.notes).toBe("Без сахара");
      expect(() =>
        repos.customerRepo.update(created.customer.id, { phone: "+447911123456" }),
      ).toThrow(AppError);
      expect(() => repos.customerRepo.update(99999, { name: "Ghost" })).toThrow(AppError);
      expect(() => repos.customerRepo.update(created.customer.id, {})).toThrow(AppError);
    } finally {
      db.close();
    }
  });

  it("REQ-004 REQ-005 AC-004.2 AC-005.1 AC-005.2 AC-005.3 performs atomic is_usual swap and deterministic sorting", () => {
    const { db, repos } = setupRepoContext();
    try {
      const { customer } = repos.customerRepo.createWithConsent({
        name: "Иван",
        phone: "9991112233",
        consent_accepted: true,
        cafe_id: 1,
        actor_role: "barista",
      });

      const r1 = repos.recipeRepo.create(
        customer.id,
        {
          name: "Капучино на овсяном",
          base: "cappuccino",
          volume: "300 ml",
          milk: "oat",
          shots: 2,
          sugar: "none",
          temperature: "standard",
          is_usual: true,
          is_favorite: false,
        },
        "2026-12-07T10:00:00.000Z",
      );

      const r2 = repos.recipeRepo.create(
        customer.id,
        {
          name: "Флэт уайт",
          base: "flat_white",
          volume: "200 ml",
          milk: "regular",
          shots: 2,
          sugar: "none",
          temperature: "standard",
          is_usual: false,
          is_favorite: true,
        },
        "2026-12-07T10:01:00.000Z",
      );

      const r3 = repos.recipeRepo.create(
        customer.id,
        {
          name: "Раф ванильный",
          base: "raf",
          volume: "300 ml",
          milk: "regular",
          shots: 1,
          syrup: "vanilla",
          sugar: "1_spoon",
          temperature: "warm",
          is_usual: false,
          is_favorite: false,
        },
        "2026-12-07T10:02:00.000Z",
      );

      expect(repos.recipeRepo.listByCustomerId(customer.id).map((r) => r.id)).toEqual([
        r1.id,
        r2.id,
        r3.id,
      ]);

      // Atomic swap is_usual to r3
      const swapped = repos.recipeRepo.update(
        r3.id,
        { is_usual: true },
        "2026-12-07T10:05:00.000Z",
      );
      expect(swapped.is_usual).toBe(true);
      expect(repos.recipeRepo.findById(r1.id)?.is_usual).toBe(false);
      expect(repos.recipeRepo.listByCustomerId(customer.id).map((r) => r.id)).toEqual([
        r3.id,
        r2.id,
        r1.id,
      ]);

      // Unset is_usual on r3 -> favorite r2 moves to top
      repos.recipeRepo.update(r3.id, { is_usual: false }, "2026-12-07T10:06:00.000Z");
      expect(repos.recipeRepo.findUsualByCustomerId(customer.id)).toBeNull();
      expect(repos.recipeRepo.listByCustomerId(customer.id).map((r) => r.id)).toEqual([
        r2.id,
        r3.id,
        r1.id,
      ]);

      // Delete recipe and verify 404 guards
      repos.recipeRepo.delete(r1.id);
      expect(repos.recipeRepo.findById(r1.id)).toBeNull();
      expect(() => repos.recipeRepo.delete(r1.id)).toThrow(AppError);
      expect(() => repos.recipeRepo.create(99999, {
        name: "Missing customer",
        base: "espresso",
        volume: "200 ml",
        milk: "none",
        shots: 1,
        sugar: "none",
        temperature: "standard",
      })).toThrow(AppError);
    } finally {
      db.close();
    }
  });

  it("REQ-006 REQ-010 AC-001.2 AC-004.2 AC-006.1..AC-006.5 AC-010.1..AC-010.3 handles 1-click orders, 409 USUAL_RECIPE_NOT_SET, 10s undo, snapshot immutability, and cross-cafe history", () => {
    const { db, repos } = setupRepoContext();
    try {
      const { customer } = repos.customerRepo.createWithConsent({
        name: "Мария",
        phone: "9992223344",
        consent_accepted: true,
        cafe_id: 1,
        actor_role: "barista",
      });

      const regularRecipe = repos.recipeRepo.create(
        customer.id,
        {
          name: "Латте на овсяном",
          base: "latte",
          volume: "300 ml",
          milk: "oat",
          shots: 1,
          sugar: "none",
          temperature: "standard",
          is_usual: false,
        },
        "2026-12-07T09:00:00.000Z",
      );

      // No usual recipe -> 409 USUAL_RECIPE_NOT_SET
      let noUsualErr: unknown;
      try {
        repos.orderRepo.createUsualOrder({ customerId: customer.id, cafeId: 1 });
      } catch (err) {
        noUsualErr = err;
      }
      expect(noUsualErr).toBeInstanceOf(AppError);
      expect((noUsualErr as AppError).status).toBe(409);
      expect((noUsualErr as AppError).code).toBe("USUAL_RECIPE_NOT_SET");

      // Create historical order from regular recipe in cafe 1
      const o1 = repos.orderRepo.createFromRecipe(
        { customerId: customer.id, cafeId: 1, recipeId: regularRecipe.id },
        "2026-12-07T09:10:00.000Z",
      );
      expect(o1.customerOrderCount).toBe(1);
      expect(o1.order.recipe_snapshot.milk).toBe("oat");

      // Edit recipe to almond milk -> past order snapshot remains oat (AC-004.2, AC-010.2)
      repos.recipeRepo.update(
        regularRecipe.id,
        { milk: "almond", is_usual: true },
        "2026-12-07T09:15:00.000Z",
      );
      expect(repos.orderRepo.findById(o1.order.id)?.recipe_snapshot.milk).toBe("oat");

      // Usual order in cafe 2
      const t2Iso = "2026-12-07T10:00:00.000Z";
      const t2Ms = Date.parse(t2Iso);
      const o2 = repos.orderRepo.createUsualOrder({ customerId: customer.id, cafeId: 2 }, t2Iso);
      expect(o2.customerOrderCount).toBe(2);
      expect(o2.order.is_usual_order).toBe(true);
      expect(o2.order.cafe_name).toBe("Кофейня №2 — Покровка");
      expect(o2.order.recipe_snapshot.milk).toBe("almond");

      // Undo within 10,000 ms fails if > 10,000 ms (AC-006.4)
      expect(() => repos.orderRepo.undoOrder(o2.order.id, t2Ms + 10_001)).toThrow(AppError);
      expect(repos.orderRepo.countActiveByCustomerId(customer.id)).toBe(2);

      // Undo within <= 10,000 ms succeeds (AC-006.3), and double-undo throws ORDER_ALREADY_CANCELLED
      const undone = repos.orderRepo.undoOrder(o2.order.id, t2Ms + 10_000);
      expect(undone.order.status).toBe("cancelled");
      expect(undone.order.cancelled_at).not.toBeNull();
      expect(undone.customerOrderCount).toBe(1);
      expect(() => repos.orderRepo.undoOrder(o2.order.id, t2Ms + 10_000)).toThrow(AppError);
      expect(() => repos.orderRepo.undoOrder(999999, t2Ms)).toThrow(AppError);

      // Repeat historical order o1 in cafe 3 (AC-010.3)
      const o3 = repos.orderRepo.createFromSourceOrder(
        { customerId: customer.id, cafeId: 3, sourceOrderId: o1.order.id },
        "2026-12-07T10:05:00.000Z",
      );
      expect(o3.customerOrderCount).toBe(2);
      expect(o3.order.cafe_id).toBe(3);
      expect(o3.order.recipe_snapshot.milk).toBe("oat");
      expect(() =>
        repos.orderRepo.createFromSourceOrder({
          customerId: customer.id,
          cafeId: 3,
          sourceOrderId: o2.order.id,
        }),
      ).toThrow(AppError);

      // Recent active orders excludes cancelled o2 and caps at 20 (AC-010.1)
      const recent = repos.orderRepo.listRecentActiveByCustomerId(customer.id, 20);
      expect(recent.map((o) => o.id)).toEqual([o3.order.id, o1.order.id]);
      expect(recent.every((o) => o.status === "active")).toBe(true);
    } finally {
      db.close();
    }
  });

  it("REQ-007 REQ-008 REQ-003 AC-007.4 AC-008.1 AC-008.2 AC-003.4 rotates share_token and executes hybrid PD erasure allowing phone reuse", () => {
    const { db, repos, auditSalt } = setupRepoContext();
    try {
      const { customer } = repos.customerRepo.createWithConsent({
        name: "Ольга Петрова",
        phone: "+79995556677",
        notes: "Внутренняя заметка с ПДн",
        consent_accepted: true,
        cafe_id: 1,
        actor_role: "barista",
      });

      const oldToken = customer.share_token;
      const rotated = repos.customerRepo.rotateShareToken(customer.id);
      expect(rotated.share_token).not.toBe(oldToken);
      expect(rotated.share_token.length).toBeGreaterThanOrEqual(22);
      expect(repos.customerRepo.findByShareToken(oldToken)).toBeNull();
      expect(repos.customerRepo.findByShareToken(rotated.share_token)?.id).toBe(customer.id);

      const recipe = repos.recipeRepo.create(customer.id, {
        name: "Именной Раф Ольги",
        base: "raf",
        volume: "300 ml",
        milk: "regular",
        shots: 2,
        syrup: "caramel",
        sugar: "1_spoon",
        temperature: "warm",
        toppings: "cinnamon",
        custom_notes: "без пенки, аллергия",
        is_usual: true,
      });

      const { order } = repos.orderRepo.createUsualOrder({
        customerId: customer.id,
        cafeId: 2,
      });

      // Execute hybrid PD erasure (REQ-008)
      const audit = repos.customerRepo.eraseCustomerHybrid({
        customerId: customer.id,
        actorRole: "admin",
        cafeId: 1,
        auditSalt,
      });

      expect(audit.event).toBe("CLIENT_ERASURE");
      expect(audit.actor_role).toBe("admin");
      expect(audit.cafe_id).toBe(1);
      expect(audit.subject_hash).toMatch(/^[0-9a-f]{64}$/);

      // Customer & recipes deleted; token returns null; search returns 0
      expect(repos.customerRepo.findById(customer.id)).toBeNull();
      expect(repos.customerRepo.findByShareToken(rotated.share_token)).toBeNull();
      expect(repos.recipeRepo.findById(recipe.id)).toBeNull();
      expect(repos.customerRepo.search("5556677")).toEqual([]);
      expect(repos.customerRepo.search("Ольга")).toEqual([]);

      // Order remains for analytics with customer_id=NULL, recipe_id=NULL, and zero PII in snapshot
      const erasedOrder = repos.orderRepo.findById(order.id);
      expect(erasedOrder).not.toBeNull();
      expect(erasedOrder!.customer_id).toBeNull();
      expect(erasedOrder!.recipe_id).toBeNull();
      expect(erasedOrder!.recipe_snapshot).toEqual({
        base: "raf",
        volume: "300 ml",
        milk: "regular",
        shots: 2,
        syrup: "caramel",
        sugar: "1_spoon",
        temperature: "warm",
        toppings: "cinnamon",
      });
      expect(erasedOrder!.recipe_snapshot_json).not.toContain("Ольги");
      expect(erasedOrder!.recipe_snapshot_json).not.toContain("аллергия");

      // Consent log preserved but unlinked
      const consents = repos.logRepo.listConsentLogs();
      expect(consents).toHaveLength(1);
      expect(consents[0].customer_id).toBeNull();

      // Audit logs queryable without PII
      const audits = repos.logRepo.listAuditLogs();
      expect(audits).toHaveLength(1);
      expect(audits[0].subject_hash).toBe(audit.subject_hash);

      // AC-003.4: freed phone can be re-registered without 409
      const reregistered = repos.customerRepo.createWithConsent({
        name: "Ольга Новая",
        phone: "+79995556677",
        consent_accepted: true,
        cafe_id: 3,
        actor_role: "barista",
      });
      expect(reregistered.customer.id).not.toBe(customer.id);
      expect(reregistered.customer.share_token).not.toBe(rotated.share_token);
    } finally {
      db.close();
    }
  });
});
