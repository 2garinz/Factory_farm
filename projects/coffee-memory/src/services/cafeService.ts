import type { Cafe } from "../domain/types.js";
import type { CafeRepo } from "../repositories/cafeRepo.js";

/**
 * Cafe management service for the 3 pre-seeded locations (REQ-001, REQ-009).
 */

export interface CafeService {
  list(): Cafe[];
  updateMetadata(id: number, patch: { name?: unknown; address?: unknown }): Cafe;
}

export interface CreateCafeServiceDeps {
  cafeRepo: CafeRepo;
  nowMs?: () => number;
}

export function createCafeService({
  cafeRepo,
  nowMs = () => Date.now(),
}: CreateCafeServiceDeps): CafeService {
  return {
    list(): Cafe[] {
      return cafeRepo.list();
    },

    updateMetadata(id: number, patch: { name?: unknown; address?: unknown }): Cafe {
      return cafeRepo.updateMetadata(id, patch, new Date(nowMs()).toISOString());
    },
  };
}
