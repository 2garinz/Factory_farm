import type { DatabaseSync } from "node:sqlite";
import { createCafeRepo, type CafeRepo } from "./cafeRepo.js";
import { createCustomerRepo, type CustomerRepo } from "./customerRepo.js";
import { createLogRepo, type LogRepo } from "./logRepo.js";
import { createOrderRepo, type OrderRepo } from "./orderRepo.js";
import { createRecipeRepo, type RecipeRepo } from "./recipeRepo.js";
import { createStaffRepo, type StaffRepo } from "./staffRepo.js";

export * from "./cafeRepo.js";
export * from "./staffRepo.js";
export * from "./customerRepo.js";
export * from "./recipeRepo.js";
export * from "./orderRepo.js";
export * from "./logRepo.js";

export interface Repositories {
  cafeRepo: CafeRepo;
  staffRepo: StaffRepo;
  customerRepo: CustomerRepo;
  recipeRepo: RecipeRepo;
  orderRepo: OrderRepo;
  logRepo: LogRepo;
}

export function createRepositories(db: DatabaseSync): Repositories {
  return {
    cafeRepo: createCafeRepo(db),
    staffRepo: createStaffRepo(db),
    customerRepo: createCustomerRepo(db),
    recipeRepo: createRecipeRepo(db),
    orderRepo: createOrderRepo(db),
    logRepo: createLogRepo(db),
  };
}
