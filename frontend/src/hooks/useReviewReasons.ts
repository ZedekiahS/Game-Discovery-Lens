import { useEffect, useState } from "react";
import { useI18n, type Language } from "../i18n";
import { loadReviewReasons } from "../services/reviewSearch";
import type { ReviewReason, ReviewResult, ReviewSearchResponse } from "../types";

/** The second search may return different games or quotes. Every source must still be on this card. */
function matchReasons(results: ReviewResult[], reasons: ReviewReason[]) {
  const matches = new Map<number, { text: string; citations: number[] }>();
  for (const { appId, reason, sources } of reasons) {
    const game = results.find((entry) => entry.appId === appId);
    if (!game || !reason.trim() || !sources.length) continue;
    const numbers = sources.map((source) => game.quotes.findIndex((quote) => quote.text === source) + 1);
    if (!numbers.includes(0)) matches.set(appId, { text: reason, citations: [...new Set(numbers)].sort((a, b) => a - b) });
  }
  return matches;
}

interface Batch {
  question: string;
  language: Language;
  response: ReviewSearchResponse;
  reasons: ReturnType<typeof matchReasons> | null;
}

export function useReviewReasons(question: string, response: ReviewSearchResponse | null) {
  const { language } = useI18n();
  const [batch, setBatch] = useState<Batch | null>(null);
  const [attempt, setAttempt] = useState(0);
  const enabled = response?.ready && response.reasonsEnabled === true && response.results.length > 0;
  useEffect(() => {
    setBatch(null);
    if (!enabled) return;
    const controller = new AbortController();
    const { signal } = controller;
    loadReviewReasons(question, language, signal).then(({ reasons }) => {
      if (!signal.aborted) setBatch({ question, language, response, reasons: matchReasons(response.results, reasons) });
    }).catch(() => {
      if (!signal.aborted) setBatch({ question, language, response, reasons: null });
    });
    return () => controller.abort();
  }, [enabled, response, question, language, attempt]);
  const current = batch?.question === question && batch.language === language && batch.response === response ? batch : null;
  return {
    loading: enabled && !current, failed: current?.reasons === null, matches: current?.reasons,
    retry: () => setAttempt((n) => n + 1),
  };
}
