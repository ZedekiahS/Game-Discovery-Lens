import { useEffect, useState } from "react";
import { searchByVibe } from "../services/vibeSearch";
import type { VibeSearchResponse } from "../types";

/** The answer to the question in the address. The previous answer stays while the next one loads. */
export function useVibeSearch(question: string) {
  const [response, setResponse] = useState<VibeSearchResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    setError("");
    setLoading(question !== "");
    if (!question) {
      setResponse(null);
      return;
    }
    searchByVibe(question).then((next) => {
      if (current) setResponse(next);
    }).catch((cause) => {
      if (!current) return;
      setResponse(null);
      setError(cause instanceof Error ? cause.message : "Unable to run search.");
    }).finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [question, attempt]);

  return { response, error, loading, retry: () => setAttempt((value) => value + 1) };
}
