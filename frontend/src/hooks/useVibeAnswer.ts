import { useEffect, useState } from "react";
import { isVibeSentence } from "../lib/vibeSentence";
import { searchReviews } from "../services/reviewSearch";
import { searchByVibe } from "../services/vibeSearch";
import type { ReviewSearchResponse, VibeSearchResponse } from "../types";

export interface VibeAnswer {
  question: string;
  /** Absent when the sentence does not compare with a game. */
  response?: VibeSearchResponse;
  /** Absent when `response` names the game and has results of its own. */
  reviews?: ReviewSearchResponse;
}

async function ask(question: string, inReviews: boolean): Promise<VibeAnswer> {
  if (inReviews) return { question, reviews: await searchReviews(question) };
  const response = await searchByVibe(question);
  if (response.reference) return { question, response };
  const reviews = await searchReviews(question);
  return isVibeSentence(question) ? { question, response, reviews } : { question, reviews };
}

/** The answer to the question in the address. The previous answer stays while the next one loads. */
export function useVibeAnswer(question: string, inReviews: boolean) {
  const [answer, setAnswer] = useState<VibeAnswer | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    setError("");
    setLoading(question !== "");
    if (!question) {
      setAnswer(null);
      return;
    }
    ask(question, inReviews).then((next) => {
      if (current) setAnswer(next);
    }).catch((cause) => {
      if (!current) return;
      setAnswer(null);
      setError(cause instanceof Error ? cause.message : "Unable to run search.");
    }).finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [question, inReviews, attempt]);

  return { answer, error, loading, retry: () => setAttempt((value) => value + 1) };
}
