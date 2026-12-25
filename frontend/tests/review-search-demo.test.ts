import { expect, it, vi } from "vitest";
import { reviewExamples, searchReviews } from "../src/services/reviewSearch";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "demo", API_BASE_URL: "http://localhost:8000/api" }));

it.each(reviewExamples.flatMap(({ zh, en }) => [zh, en]))("has a stored answer in demo mode: %s", async (sentence) => {
  const { ready, results, source } = await searchReviews(`${sentence} `);
  expect(ready).toBe(true);
  expect(results).toHaveLength(5);
  for (const game of results) expect(game.quotes.length).toBeGreaterThan(0);
  expect(source!.sentences).toBeGreaterThan(900_000);
});

it("does not pretend to have searched for anything else", async () => {
  expect(await searchReviews("a sentence nobody stored")).toEqual({ ready: false, results: [], source: null });
});
