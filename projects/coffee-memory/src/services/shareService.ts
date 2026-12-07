import { notFoundError } from "../domain/errors.js";
import type { PublicRecipeView, PublicShareView, Recipe } from "../domain/types.js";
import type { CustomerRepo } from "../repositories/customerRepo.js";
import type { RecipeRepo } from "../repositories/recipeRepo.js";

/**
 * Public read-only customer recipe sharing service with strict PII allowlist (REQ-005, REQ-007, NFR-003).
 */

export interface ShareService {
  getPublicShare(token: string): PublicShareView;
}

export interface CreateShareServiceDeps {
  customerRepo: CustomerRepo;
  recipeRepo: RecipeRepo;
}

/**
 * Strict allowlist DTO excluding id, customer_id, updated_at, phone, notes, orders, and share_token.
 */
export function pickPublicRecipeFields(recipe: Recipe): PublicRecipeView {
  return {
    name: recipe.name,
    base: recipe.base,
    volume: recipe.volume,
    milk: recipe.milk,
    shots: recipe.shots,
    syrup: recipe.syrup,
    sugar: recipe.sugar,
    temperature: recipe.temperature,
    toppings: recipe.toppings,
    custom_notes: recipe.custom_notes,
    is_favorite: recipe.is_favorite,
    is_usual: recipe.is_usual,
  };
}

export function createShareService({ customerRepo, recipeRepo }: CreateShareServiceDeps): ShareService {
  return {
    getPublicShare(token: string): PublicShareView {
      const customer = customerRepo.findByShareToken(token);
      if (!customer) {
        throw notFoundError("Share link not found or expired");
      }
      const sortedRecipes = recipeRepo.listByCustomerId(customer.id);
      return {
        customer_name: customer.name,
        recipes: sortedRecipes.map(pickPublicRecipeFields),
      };
    },
  };
}
