/**
 * Deterministic recipe sorting (REQ-005, AC-005.2):
 * is_usual DESC, is_favorite DESC, updated_at DESC, id ASC
 */

export interface SortableRecipe {
  id: number;
  is_usual: boolean;
  is_favorite: boolean;
  updated_at: string;
}

export function compareRecipesDeterministic(a: SortableRecipe, b: SortableRecipe): number {
  const usualDiff = Number(b.is_usual) - Number(a.is_usual);
  if (usualDiff !== 0) {
    return usualDiff;
  }

  const favDiff = Number(b.is_favorite) - Number(a.is_favorite);
  if (favDiff !== 0) {
    return favDiff;
  }

  const timeA = Date.parse(a.updated_at);
  const timeB = Date.parse(b.updated_at);
  if (Number.isFinite(timeA) && Number.isFinite(timeB) && timeA !== timeB) {
    return timeB - timeA;
  }

  if (a.updated_at !== b.updated_at) {
    return b.updated_at.localeCompare(a.updated_at);
  }

  return a.id - b.id;
}

export function sortRecipesDeterministic<T extends SortableRecipe>(recipes: readonly T[]): T[] {
  return [...recipes].sort(compareRecipesDeterministic);
}
