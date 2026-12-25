import { describe, expect, it } from "vitest";
import fixture from "../../tests/fixtures/vibe-search.json";
import { createVibeSearch, type VibeIndexData } from "../src/lib/vibeSearch";

const search = createVibeSearch(fixture.index as unknown as VibeIndexData);

describe("shared vibe-search contract", () => {
  it.each(fixture.cases)("$query", ({ query, expected }) => {
    expect(search(query)).toEqual(expected);
  });
});
