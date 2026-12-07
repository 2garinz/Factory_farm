import { describe, expect, it } from "vitest";
import { DEFAULT_COOKIE_MAX_AGE_SEC, loadEnv, MAX_COOKIE_MAX_AGE_SEC } from "../../src/config/env.js";

describe("REQ-009 / NFR-003 Runtime Env Configuration (env.ts)", () => {
  it("REQ-009 AC-009.1 loads default configuration values when env vars are omitted", () => {
    const cfg = loadEnv({});
    expect(cfg.PORT).toBe(3000);
    expect(cfg.DB_PATH).toBe("./data/coffee-memory.db");
    expect(cfg.BARISTA_PIN).toBe("1234");
    expect(cfg.ADMIN_PIN).toBe("9999");
    expect(cfg.SESSION_SECRET).toBeUndefined();
    expect(cfg.AUDIT_SALT).toBeUndefined();
    expect(cfg.COOKIE_MAX_AGE_SEC).toBe(DEFAULT_COOKIE_MAX_AGE_SEC);
    expect(cfg.COOKIE_MAX_AGE_SEC).toBeLessThanOrEqual(43200);
    expect(cfg.COOKIE_SECURE).toBe(false);
  });

  it("REQ-009 AC-009.1 loads explicit overrides cleanly", () => {
    const cfg = loadEnv({
      PORT: "8080",
      DB_PATH: ":memory:",
      BARISTA_PIN: "5678",
      ADMIN_PIN: "4321",
      SESSION_SECRET: "super-secret-value",
      AUDIT_SALT: "audit-salt-value",
      COOKIE_MAX_AGE_SEC: "3600",
      COOKIE_SECURE: "true",
    });

    expect(cfg.PORT).toBe(8080);
    expect(cfg.DB_PATH).toBe(":memory:");
    expect(cfg.BARISTA_PIN).toBe("5678");
    expect(cfg.ADMIN_PIN).toBe("4321");
    expect(cfg.SESSION_SECRET).toBe("super-secret-value");
    expect(cfg.AUDIT_SALT).toBe("audit-salt-value");
    expect(cfg.COOKIE_MAX_AGE_SEC).toBe(3600);
    expect(cfg.COOKIE_SECURE).toBe(true);
  });

  it("REQ-009 AC-009.1 NFR-003 rejects COOKIE_MAX_AGE_SEC greater than 43200 (12h) or non-positive", () => {
    expect(MAX_COOKIE_MAX_AGE_SEC).toBe(43200);
    expect(() => loadEnv({ COOKIE_MAX_AGE_SEC: "43201" })).toThrow();
    expect(() => loadEnv({ COOKIE_MAX_AGE_SEC: "0" })).toThrow();
    expect(() => loadEnv({ COOKIE_MAX_AGE_SEC: "-60" })).toThrow();
    expect(() => loadEnv({ COOKIE_MAX_AGE_SEC: "abc" })).toThrow();
    expect(() => loadEnv({ COOKIE_MAX_AGE_SEC: "12.5" })).toThrow();
  });

  it("REQ-009 rejects invalid PORT values", () => {
    expect(() => loadEnv({ PORT: "0" })).toThrow();
    expect(() => loadEnv({ PORT: "65536" })).toThrow();
    expect(() => loadEnv({ PORT: "not-a-port" })).toThrow();
  });
});
