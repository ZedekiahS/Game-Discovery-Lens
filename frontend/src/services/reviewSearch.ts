import examples from "../data/reviewSearchExamples.json";
import type { Language } from "../i18n";
import type { ReviewReason, ReviewSearchResponse } from "../types";
import { requestApi } from "./http";
import { DATA_MODE } from "./runtime";

/** Sentences offered on the page. Demo mode has stored answers for exactly these. */
export const reviewExamples: { zh: string; en: string }[] = examples;

const comparable = (sentence: string) => sentence.toLowerCase().replace(/[\s,，.。!！?？]/g, "");

export async function searchReviews(query: string): Promise<ReviewSearchResponse> {
  if (DATA_MODE === "api") return requestApi<ReviewSearchResponse>("/review-search", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query }),
  });
  const demo = (await import("../data/reviewSearchDemo.json")).default as unknown as {
    source: ReviewSearchResponse["source"]; answers: ({ sentence: string } & Pick<ReviewSearchResponse, "results">)[];
  };
  const stored = demo.answers.find((answer) => comparable(answer.sentence) === comparable(query));
  return stored ? { ready: true, results: stored.results, source: demo.source } : { ready: false, results: [], source: null };
}

export function loadReviewReasons(query: string, language: Language, signal: AbortSignal) {
  return requestApi<{ reasons: ReviewReason[] }>("/review-search/reasons", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query, language }), signal,
  });
}
