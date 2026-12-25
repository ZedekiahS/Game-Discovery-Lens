import { createVibeSearch, type VibeIndexData } from "../lib/vibeSearch";
import type { VibeSearchResponse } from "../types";
import { requestApi } from "./http";
import { DATA_MODE } from "./runtime";

let demoSearch: Promise<(query: string) => VibeSearchResponse> | undefined;
// Answers only change with a new release, so Back shows earlier results at once.
const answers = new Map<string, Promise<VibeSearchResponse>>();

export function searchByVibe(query: string): Promise<VibeSearchResponse> {
  const known = answers.get(query);
  if (known) return known;
  const answer = (DATA_MODE === "api" ? askApi(query) : askBrowser(query)).catch((error) => {
    answers.delete(query);
    throw error;
  });
  answers.set(query, answer);
  return answer;
}

function askApi(query: string) {
  return requestApi<VibeSearchResponse>("/vibe-search", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query }),
  });
}

async function askBrowser(query: string) {
  // The review index is only downloaded once someone searches with it.
  demoSearch ??= import("../../../catalog/vibe-index.json")
    .then((module) => createVibeSearch(module.default as unknown as VibeIndexData))
    .catch(() => {
      demoSearch = undefined;
      throw new Error("Unable to load the review index.");
    });
  return (await demoSearch)(query);
}
