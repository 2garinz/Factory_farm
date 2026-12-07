/**
 * Shared domain types for Coffee Memory MVP (REQ-001..REQ-010).
 */

export type StaffRole = "barista" | "admin";

export type SystemConfigKey = "session_secret" | "audit_salt";

export type CoffeeBase =
  | "espresso"
  | "americano"
  | "cappuccino"
  | "latte"
  | "flat_white"
  | "raf"
  | "filter";

export type CoffeeVolume = "200 ml" | "300 ml" | "400 ml";

export type CoffeeMilk =
  | "regular"
  | "oat"
  | "almond"
  | "coconut"
  | "soy"
  | "lactose_free"
  | "none";

export type CoffeeSyrup =
  | "none"
  | "vanilla"
  | "caramel"
  | "hazelnut"
  | "salted_caramel"
  | "lavender";

export type CoffeeSugar =
  | "none"
  | "1_spoon"
  | "2_spoons"
  | "3_spoons"
  | "sweetener";

export type CoffeeTemperature = "standard" | "extra_hot" | "warm" | "iced";

export type CoffeeTopping = "none" | "cinnamon" | "cocoa" | "chocolate" | "nutmeg";

export type OrderStatus = "active" | "cancelled";

export interface Cafe {
  id: number;
  slug: string;
  name: string;
  address: string;
  created_at: string;
  updated_at: string;
}

export interface Customer {
  id: number;
  name: string;
  name_folded: string;
  phone_normalized: string;
  notes: string;
  share_token: string;
  created_at: string;
  updated_at: string;
}

export interface CustomerWithStats extends Customer {
  order_count: number;
}

export interface RecipeParameters {
  base: CoffeeBase;
  volume: CoffeeVolume;
  milk: CoffeeMilk;
  shots: number;
  syrup: CoffeeSyrup;
  sugar: CoffeeSugar;
  temperature: CoffeeTemperature;
  toppings: CoffeeTopping;
}

export interface Recipe extends RecipeParameters {
  id: number;
  customer_id: number;
  name: string;
  custom_notes: string;
  is_favorite: boolean;
  is_usual: boolean;
  created_at: string;
  updated_at: string;
}

export interface ValidatedRecipeInput extends RecipeParameters {
  name: string;
  custom_notes: string;
  is_favorite: boolean;
  is_usual: boolean;
}

export interface RecipeSnapshot extends RecipeParameters {
  name: string;
  custom_notes: string;
}

export interface SanitizedRecipeSnapshot extends RecipeParameters {}

export interface CustomerSearchResult {
  id: number;
  name: string;
  phone_normalized: string;
  usual_recipe: Recipe | null;
  active_order_count: number;
}

export interface Order {
  id: number;
  customer_id: number | null;
  recipe_id: number | null;
  cafe_id: number;
  recipe_snapshot_json: string;
  recipe_snapshot: RecipeSnapshot | SanitizedRecipeSnapshot;
  status: OrderStatus;
  is_usual_order: boolean;
  created_at: string;
  cancelled_at: string | null;
}

export interface OrderWithCafe extends Order {
  cafe_name: string;
}

export interface ConsentLog {
  id: number;
  customer_id: number | null;
  consent_version: string;
  accepted: boolean;
  actor_role: StaffRole;
  cafe_id: number;
  created_at: string;
}

export interface ConsentLogWithCafe extends ConsentLog {
  cafe_name: string;
}

export interface AuditLog {
  id: number;
  event: string;
  actor_role: StaffRole;
  cafe_id: number | null;
  subject_hash: string;
  created_at: string;
  erased_at_utc: string;
}

export interface AuditLogWithCafe extends AuditLog {
  cafe_name: string | null;
}

export interface StaffConfigRow {
  role: StaffRole;
  pin_hash: string;
  updated_at: string;
}

export interface PublicRecipeView extends RecipeParameters {
  name: string;
  custom_notes: string;
  is_favorite: boolean;
  is_usual: boolean;
}

export interface PublicShareView {
  customer_name: string;
  recipes: PublicRecipeView[];
}
