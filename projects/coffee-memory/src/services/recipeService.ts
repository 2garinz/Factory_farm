import type { Recipe } from "../domain/types.js";
import type { RecipeRepo } from "../repositories/recipeRepo.js";

/**
 * Recipe CRUD, curated dictionary validation, atomic is_usual swap, and deterministic sorting (REQ-004, REQ-005).
 */

export interface RecipeMutationResult {
  recipe: Recipe;
  recipes: Recipe[];
}

export interface RecipeService {
  create(customerId: number, input: unknown): RecipeMutationResult;
  update(recipeId: number, patch: unknown): RecipeMutationResult;
  delete(recipeId: number): { deleted: true };
}

export interface CreateRecipeServiceDeps {
  recipeRepo: RecipeRepo;
  nowMs?: () => number;
}

export function createRecipeService({
  recipeRepo,
  nowMs = () => Date.now(),
}: CreateRecipeServiceDeps): RecipeService {
  return {
    create(customerId: number, input: unknown): RecipeMutationResult {
      const recipe = recipeRepo.create(customerId, input, new Date(nowMs()).toISOString());
      const recipes = recipeRepo.listByCustomerId(customerId);
      return { recipe, recipes };
    },

    update(recipeId: number, patch: unknown): RecipeMutationResult {
      const recipe = recipeRepo.update(recipeId, patch, new Date(nowMs()).toISOString());
      const recipes = recipeRepo.listByCustomerId(recipe.customer_id);
      return { recipe, recipes };
    },

    delete(recipeId: number): { deleted: true } {
      recipeRepo.delete(recipeId);
      return { deleted: true };
    },
  };
}
