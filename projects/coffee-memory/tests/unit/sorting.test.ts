import { describe, expect, it } from "vitest";
import { sortRecipesDeterministic } from "../../src/domain/sorting.js";

describe("REQ-005 Deterministic Recipe Sorting (is_usual DESC, is_favorite DESC, updated_at DESC, id ASC)", () => {
  it("REQ-005 AC-005.2 sorts recipes strictly by usual, favorite, updated_at DESC, and id ASC without mutating input", () => {
    const items = [
      { id: 5, name: "Regular Old", is_usual: false, is_favorite: false, updated_at: "2026-12-01T10:00:00.000Z" },
      { id: 3, name: "Favorite Older Tie A", is_usual: false, is_favorite: true, updated_at: "2026-12-05T10:00:00.000Z" },
      { id: 2, name: "Favorite Older Tie B", is_usual: false, is_favorite: true, updated_at: "2026-12-05T10:00:00.000Z" },
      { id: 4, name: "Favorite Newer", is_usual: false, is_favorite: true, updated_at: "2026-12-06T10:00:00.000Z" },
      { id: 1, name: "Regular Newest", is_usual: false, is_favorite: false, updated_at: "2026-12-07T10:00:00.000Z" },
      { id: 6, name: "Usual Oldest", is_usual: true, is_favorite: false, updated_at: "2026-11-01T10:00:00.000Z" },
    ];

    const originalOrder = items.map((x) => x.id);
    const sorted = sortRecipesDeterministic(items);

    expect(items.map((x) => x.id)).toEqual(originalOrder);
    expect(sorted.map((x) => x.id)).toEqual([6, 4, 2, 3, 1, 5]);
  });
});
