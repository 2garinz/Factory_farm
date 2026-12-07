import { notFoundError, validationError } from "../domain/errors.js";
import type { OrderWithCafe } from "../domain/types.js";
import { parsePositiveIntField } from "../middleware/request.js";
import type { CafeRepo } from "../repositories/cafeRepo.js";
import type { CustomerRepo } from "../repositories/customerRepo.js";
import type { OrderMutationResult, OrderRepo } from "../repositories/orderRepo.js";

/**
 * 1-click usual/recipe/historical orders, 10-second soft undo, and cross-cafe history (REQ-001, REQ-006, REQ-010).
 */

export interface CreateOrderInput {
  customerId: unknown;
  cafeId: unknown;
  recipeId?: unknown;
  sourceOrderId?: unknown;
}

export interface OrderService {
  createUsualOrder(params: { customerId: number; cafeId: unknown }): OrderMutationResult;
  createOrder(input: CreateOrderInput): OrderMutationResult;
  undoOrder(orderId: number): OrderMutationResult;
  listRecentActive(customerId: number, limit?: number): OrderWithCafe[];
}

export interface CreateOrderServiceDeps {
  cafeRepo: CafeRepo;
  customerRepo: CustomerRepo;
  orderRepo: OrderRepo;
  nowMs?: () => number;
}

export function createOrderService({
  cafeRepo,
  customerRepo,
  orderRepo,
  nowMs = () => Date.now(),
}: CreateOrderServiceDeps): OrderService {
  return {
    createUsualOrder({ customerId, cafeId }): OrderMutationResult {
      const cafe = cafeRepo.requireExists(cafeId);
      return orderRepo.createUsualOrder(
        { customerId, cafeId: cafe.id },
        new Date(nowMs()).toISOString(),
      );
    },

    createOrder({ customerId, cafeId, recipeId, sourceOrderId }): OrderMutationResult {
      const cafe = cafeRepo.requireExists(cafeId);
      const validCustomerId = parsePositiveIntField(customerId, "customer_id");

      const hasRecipe = recipeId !== undefined;
      const hasSourceOrder = sourceOrderId !== undefined;
      if (hasRecipe === hasSourceOrder) {
        throw validationError("Provide exactly one of recipe_id or source_order_id", {
          recipe_id: "Provide either recipe_id or source_order_id",
        });
      }

      const nowIso = new Date(nowMs()).toISOString();
      if (hasRecipe) {
        const validRecipeId = parsePositiveIntField(recipeId, "recipe_id");
        return orderRepo.createFromRecipe(
          { customerId: validCustomerId, cafeId: cafe.id, recipeId: validRecipeId },
          nowIso,
        );
      }

      const validSourceOrderId = parsePositiveIntField(sourceOrderId, "source_order_id");
      return orderRepo.createFromSourceOrder(
        { customerId: validCustomerId, cafeId: cafe.id, sourceOrderId: validSourceOrderId },
        nowIso,
      );
    },

    undoOrder(orderId: number): OrderMutationResult {
      return orderRepo.undoOrder(orderId, nowMs());
    },

    listRecentActive(customerId: number, limit = 20): OrderWithCafe[] {
      const customer = customerRepo.findById(customerId);
      if (!customer) {
        throw notFoundError("Customer not found");
      }
      return orderRepo.listRecentActiveByCustomerId(customerId, limit);
    },
  };
}
