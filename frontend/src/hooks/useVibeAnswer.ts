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
    async function ask() {
      let partial: VibeAnswer | null = null;
      try {
        if (!inReviews) {
          const response = await searchByVibe(question);
          if (!current) return;
          if (response.reference) {
            setAnswer({ question, response });
            return;
          }
          // Spelling suggestions remain usable even if the review lookup is slow or fails.
          if (isVibeSentence(question)) {
            partial = { question, response };
            setAnswer(partial);
          }
        }
        const reviews = await searchReviews(question);
        if (current) setAnswer({ ...partial, question, reviews });
      } catch (cause) {
        if (!current) return;
        setAnswer(partial);
        setError(cause instanceof Error ? cause.message : "Unable to run search.");
      } finally {
        if (current) setLoading(false);
      }
    }
    void ask();
    return () => { current = false; };
  }, [question, inReviews, attempt]);

  return { answer, error, loading, retry: () => setAttempt((value) => value + 1) };
}
