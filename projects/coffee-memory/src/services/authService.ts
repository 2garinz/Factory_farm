import { MAX_COOKIE_MAX_AGE_SEC, type EnvConfig } from "../config/env.js";
import {
  hashPin,
  isValidPinFormat,
  signSessionToken,
  verifyPin,
  verifySessionToken,
  type SessionTokenPayload,
} from "../domain/crypto.js";
import { unauthorizedError, validationError } from "../domain/errors.js";
import type { StaffRole } from "../domain/types.js";
import type { StaffRepo } from "../repositories/staffRepo.js";

/**
 * Staff PIN authentication, signed session cookies (<= 12h), and Barista PIN rotation (REQ-009, NFR-003).
 */

export interface LoginResult {
  role: StaffRole;
  expiresAt: string;
  token: string;
  maxAgeSec: number;
}

export interface AuthService {
  login(input: { pin: unknown; role?: unknown }): LoginResult;
  verifyCookie(token: string | undefined): SessionTokenPayload | null;
  rotateBaristaPin(pin: unknown): { ok: true };
}

export interface CreateAuthServiceDeps {
  staffRepo: StaffRepo;
  env: EnvConfig;
  nowMs?: () => number;
}

export function createAuthService({
  staffRepo,
  env,
  nowMs = () => Date.now(),
}: CreateAuthServiceDeps): AuthService {
  function resolveMatchingRole(pin: string, roleHint: unknown): StaffRole {
    if (roleHint !== undefined) {
      if (roleHint !== "barista" && roleHint !== "admin") {
        throw validationError("Invalid role", { role: "Role must be barista or admin" });
      }
      const storedHash = staffRepo.getPinHash(roleHint);
      if (!storedHash || !verifyPin(pin, storedHash)) {
        throw unauthorizedError("Invalid role or PIN", "INVALID_CREDENTIALS");
      }
      return roleHint;
    }

    const baristaHash = staffRepo.getPinHash("barista");
    const adminHash = staffRepo.getPinHash("admin");

    const matchesBarista = baristaHash ? verifyPin(pin, baristaHash) : false;
    const matchesAdmin = adminHash ? verifyPin(pin, adminHash) : false;

    if (matchesBarista) {
      return "barista";
    }
    if (matchesAdmin) {
      return "admin";
    }

    throw unauthorizedError("Invalid PIN", "INVALID_CREDENTIALS");
  }

  return {
    login({ pin, role }): LoginResult {
      if (typeof pin !== "string" || pin.length === 0) {
        throw validationError("PIN is required", { pin: "PIN is required" });
      }

      const matchedRole = resolveMatchingRole(pin, role);
      const { sessionSecret } = staffRepo.getResolvedSecrets(env);
      const maxAgeSec = Math.max(1, Math.min(env.COOKIE_MAX_AGE_SEC, MAX_COOKIE_MAX_AGE_SEC));
      const { token, expiresAt } = signSessionToken(matchedRole, sessionSecret, maxAgeSec, nowMs());

      return {
        role: matchedRole,
        expiresAt,
        token,
        maxAgeSec,
      };
    },

    verifyCookie(token: string | undefined): SessionTokenPayload | null {
      if (!token) {
        return null;
      }
      const { sessionSecret } = staffRepo.getResolvedSecrets(env);
      return verifySessionToken(token, sessionSecret, nowMs());
    },

    rotateBaristaPin(pin: unknown): { ok: true } {
      if (!isValidPinFormat(pin)) {
        throw validationError("Barista PIN must be 4..16 digits", {
          pin: "Barista PIN must be 4..16 digits",
        });
      }
      const nextHash = hashPin(pin);
      staffRepo.setPinHash("barista", nextHash, new Date(nowMs()).toISOString());
      return { ok: true };
    },
  };
}
