import { useCallback, useEffect, useState } from "react";
import { useI18n } from "../i18n";
import {
  askPatchNotes, loadPatchNotesStatus, summarizePatchNotes,
  type PatchAnswer, type PatchNotesStatus, type PatchSummary,
} from "../services/patchNotes";

const messageOf = (error: unknown) => error instanceof Error ? error.message : "Unable to load patch notes.";

export function usePatchNotesStatus() {
  const [status, setStatus] = useState<PatchNotesStatus | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    loadPatchNotesStatus(controller.signal)
      .then((next) => { if (!controller.signal.aborted) setStatus(next); })
      .catch((reason) => { if (!controller.signal.aborted) setError(messageOf(reason)); });
    return () => controller.abort();
  }, [attempt]);
  return { status, error, retry: useCallback(() => setAttempt((n) => n + 1), []) };
}

type Asked = { question: string; answer: PatchAnswer | null };

/** The answer to the question in the address. An answer to an earlier question is never shown. */
export function usePatchNotesAnswer(question: string, ready: boolean, summaries: boolean) {
  const { language } = useI18n();
  const [asked, setAsked] = useState<Asked | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [summary, setSummary] = useState<(PatchSummary & { key: string }) | null>(null);
  const current = asked?.question === question ? asked : null;

  useEffect(() => {
    setError("");
    if (!question || !ready) return;
    const controller = new AbortController();
    askPatchNotes(question, controller.signal)
      .then((answer) => { if (!controller.signal.aborted) setAsked({ question, answer }); })
      .catch((reason) => { if (!controller.signal.aborted) setError(messageOf(reason)); });
    return () => controller.abort();
  }, [question, ready, attempt]);

  // The written summary comes later and is optional, so its failure is not an error on the page.
  const key = `${language}:${question}`;
  const wanted = summaries && current?.answer?.status === "answered";
  useEffect(() => {
    if (!wanted) return;
    const controller = new AbortController();
    summarizePatchNotes(question, language, controller.signal)
      .then((next) => { if (!controller.signal.aborted) setSummary({ ...next, key }); })
      .catch(() => undefined);
    return () => controller.abort();
  }, [wanted, key, question, language]);

  return {
    answer: current?.answer ?? null,
    /** Demo mode has nothing stored for this question. */
    notStored: current !== null && current.answer === null,
    loading: !!question && ready && !current && !error,
    error,
    retry: useCallback(() => setAttempt((n) => n + 1), []),
    summary: wanted && summary?.key === key && summary.text ? summary : null,
  };
}
