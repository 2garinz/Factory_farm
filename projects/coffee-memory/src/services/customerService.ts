import QRCode from "qrcode";
import type { EnvConfig } from "../config/env.js";
import { notFoundError } from "../domain/errors.js";
import type {
  AuditLog,
  ConsentLog,
  Customer,
  CustomerSearchResult,
  CustomerWithStats,
  OrderWithCafe,
  Recipe,
  StaffRole,
} from "../domain/types.js";
import type { CreateCustomerInput, CustomerRepo } from "../repositories/customerRepo.js";
import type { OrderRepo } from "../repositories/orderRepo.js";
import type { RecipeRepo } from "../repositories/recipeRepo.js";
import type { StaffRepo } from "../repositories/staffRepo.js";

/**
 * Customer profile, fast search, consent registration, QR/share token rotation, and Admin PD erasure (REQ-001..REQ-003, REQ-007, REQ-008).
 */

export interface CustomerSearchResponse {
  items: CustomerSearchResult[];
  query: string;
  elapsedMs: number;
}

export interface CustomerProfileResponse {
  customer: CustomerWithStats;
  recipes: Recipe[];
  recentOrders: OrderWithCafe[];
}

export interface RotateShareTokenResponse {
  customer_id: number;
  share_token: string;
  share_url: string;
  updated_at: string;
}

export interface CustomerService {
  search(query: string): CustomerSearchResponse;
  createWithConsent(input: CreateCustomerInput): { customer: Customer; consentLog: ConsentLog };
  getProfile(id: number): CustomerProfileResponse;
  update(id: number, patch: { name?: unknown; phone?: unknown; notes?: unknown }): Customer;
  rotateShareToken(id: number): RotateShareTokenResponse;
  generateQrSvg(id: number, origin: string): Promise<string>;
  eraseHybrid(params: { customerId: number; actorRole: StaffRole; cafeId?: number | null }): AuditLog;
}

export interface CreateCustomerServiceDeps {
  customerRepo: CustomerRepo;
  recipeRepo: RecipeRepo;
  orderRepo: OrderRepo;
  staffRepo: StaffRepo;
  env: EnvConfig;
  nowMs?: () => number;
}

export function createCustomerService({
  customerRepo,
  recipeRepo,
  orderRepo,
  staffRepo,
  env,
  nowMs = () => Date.now(),
}: CreateCustomerServiceDeps): CustomerService {
  return {
    search(query: string): CustomerSearchResponse {
      const start = performance.now();
      const items = customerRepo.search(query);
      const elapsedMs = Number((performance.now() - start).toFixed(3));
      return { items, query, elapsedMs };
    },

    createWithConsent(input: CreateCustomerInput): { customer: Customer; consentLog: ConsentLog } {
      return customerRepo.createWithConsent(input, new Date(nowMs()).toISOString());
    },

    getProfile(id: number): CustomerProfileResponse {
      const customer = customerRepo.getByIdWithStats(id);
      if (!customer) {
        throw notFoundError("Customer not found");
      }
      const recipes = recipeRepo.listByCustomerId(id);
      const recentOrders = orderRepo.listRecentActiveByCustomerId(id, 20);
      return { customer, recipes, recentOrders };
    },

    update(id: number, patch: { name?: unknown; phone?: unknown; notes?: unknown }): Customer {
      return customerRepo.update(id, patch, new Date(nowMs()).toISOString());
    },

    rotateShareToken(id: number): RotateShareTokenResponse {
      const rotated = customerRepo.rotateShareToken(id, new Date(nowMs()).toISOString());
      return {
        customer_id: rotated.customer_id,
        share_token: rotated.share_token,
        share_url: `/my/${rotated.share_token}`,
        updated_at: rotated.updated_at,
      };
    },

    async generateQrSvg(id: number, origin: string): Promise<string> {
      const customer = customerRepo.findById(id);
      if (!customer) {
        throw notFoundError("Customer not found");
      }
      const shareUrl = `${origin}/my/${customer.share_token}`;
      return QRCode.toString(shareUrl, { type: "svg", margin: 1 });
    },

    eraseHybrid({
      customerId,
      actorRole,
      cafeId,
    }: {
      customerId: number;
      actorRole: StaffRole;
      cafeId?: number | null;
    }): AuditLog {
      const { auditSalt } = staffRepo.getResolvedSecrets(env);
      return customerRepo.eraseCustomerHybrid(
        {
          customerId,
          actorRole,
          cafeId,
          auditSalt,
        },
        new Date(nowMs()).toISOString(),
      );
    },
  };
}
