import { useCallback, useEffect, useState } from "react";
import { useI18n } from "../i18n";
import {
  askPatchNotes, knowledgeGame, loadPatchNotesStatus, summarizePatchNotes,
  type PatchAnswer, type PatchNotesStatus, type PatchSummary,
} from "../services/patchNotes";

const messageOf = (error: unknown) => error instanceof Error ? error.message : "Unable to load patch notes.";

export function usePatchNotesStatus(appId?: number) {
  const [status, setStatus] = useState<PatchNotesStatus | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    loadPatchNotesStatus(controller.signal, appId)
      .then((next) => { if (!controller.signal.aborted) setStatus(next); })
      .catch((reason) => { if (!controller.signal.aborted) setError(messageOf(reason)); });
    return () => controller.abort();
  }, [attempt, appId]);
  return { status, error, retry: useCallback(() => setAttempt((n) => n + 1), []) };
}

type Asked = { question: string; answer: PatchAnswer | null };

/** The answer to the question in the address. An answer to an earlier question is never shown. */
export function usePatchNotesAnswer(question: string, ready: boolean, summaries: boolean, appId?: number) {
  const { language } = useI18n();
  const [asked, setAsked] = useState<Asked | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [summary, setSummary] = useState<{ key: string; data: PatchSummary | null } | null>(null);
  const [summaryAttempt, setSummaryAttempt] = useState(0);
  const current = asked?.question === question ? asked : null;

  useEffect(() => {
    setError("");
    if (!question || !ready) return;
    const controller = new AbortController();
    askPatchNotes(question, controller.signal, appId)
      .then((answer) => { if (!controller.signal.aborted) setAsked({ question, answer }); })
      .catch((reason) => { if (!controller.signal.aborted) setError(messageOf(reason)); });
    return () => controller.abort();
  }, [question, ready, attempt, appId]);

  // A slow or failed summary must leave the original entries available.
  const key = `${appId}:${language}:${summaryAttempt}:${question}`;
  const wanted = summaries && current?.answer?.status === "answered";
  useEffect(() => {
    setSummary(null);
    if (!wanted) return;
    const controller = new AbortController();
    summarizePatchNotes(question, language, controller.signal, appId)
      .then((data) => { if (!controller.signal.aborted) setSummary({ key, data: data.text?.trim() ? data : null }); })
      .catch(() => { if (!controller.signal.aborted) setSummary({ key, data: null }); });
    return () => controller.abort();
  }, [wanted, key, question, language, appId]);

  const finished = wanted && summary?.key === key ? summary : null;
  const local = !!knowledgeGame(appId);
  return {
    answer: current?.answer ?? null,
    /** Demo mode has nothing stored for this question. */
    notStored: current !== null && current.answer === null,
    loading: !!question && ready && !current && !error,
    error,
    retry: useCallback(() => setAttempt((n) => n + 1), []),
    summary: {
      data: finished?.data,
      loading: local && wanted && !finished,
      retry: local && finished?.data === null ? () => setSummaryAttempt((n) => n + 1) : null,
    },
  };
}
