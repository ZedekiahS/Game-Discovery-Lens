import examples from "../data/patchNotesExamples.json";
import { requestApi } from "./http";
import { DATA_MODE } from "./runtime";

export type Bilingual = { zh: string; en: string };
export type PatchBranch = "main" | "beta";
export type PatchVersion = { version: string; date: string };

export interface PatchNotesStatus {
  patches: number;
  changes: number;
  first: PatchVersion | null;
  main: PatchVersion | null;
  beta: PatchVersion | null;
  searchMode: "hybrid" | "keyword" | null;
  summaries: boolean;
}

export interface PatchChange {
  id: number;
  version: string | null;
  branch: PatchBranch;
  date: string;
  url: string;
  kind: string;
  section: string;
  text: string;
  textZh: string;
  /** Set when the Chinese wording was published with a later version. */
  textZhFrom: string | null;
  shippedVersion: string | null;
  shippedDate: string | null;
  values: { label: Bilingual; old: Bilingual; new: Bilingual }[];
  /** A main-branch summary of beta changes that are listed on their own. */
  repeatsBeta: boolean;
}

export interface PatchBranchState {
  branch: PatchBranch;
  version: string;
  values: { label: Bilingual; value: Bilingual; since: string | null }[];
}

export interface PatchAnswer {
  question: string;
  status: "answered" | "not_found";
  route: "entity" | "version" | "pool" | "free" | "unknown_name";
  explained: boolean;
  headline: Bilingual;
  when: Bilingual;
  detail: Bilingual;
  items: PatchChange[];
  answerId: number | null;
  current: PatchBranchState[];
  notes: PatchChange[];
  related: PatchChange[];
}

export type PatchSummary = { text: string | null; sources: number[] };

/** Questions offered on the page. Demo mode has stored answers for exactly these. */
export const patchNotesExamples: Bilingual[] = examples;
export const QUESTION_LIMIT = 200;

export const patchNotesAddress = (question: string) => `#player/patches${question ? `?q=${encodeURIComponent(question)}` : ""}`;

const loadDemo = async () => (await import("../data/patchNotesDemo.json")).default as unknown as {
  status: PatchNotesStatus; answers: { question: Bilingual; answer: PatchAnswer }[];
};
const comparable = (question: string) => question.toLowerCase().replace(/[\s?？。.!！]/g, "");

export async function loadPatchNotesStatus(signal?: AbortSignal): Promise<PatchNotesStatus> {
  return DATA_MODE === "demo" ? (await loadDemo()).status : requestApi<PatchNotesStatus>("/patch-notes", { signal });
}

/** Null when demo mode has no stored answer for the question. */
export async function askPatchNotes(question: string, signal?: AbortSignal): Promise<PatchAnswer | null> {
  if (DATA_MODE === "demo") {
    const asked = comparable(question);
    const stored = (await loadDemo()).answers.find((entry) => comparable(entry.question.zh) === asked || comparable(entry.question.en) === asked);
    return stored?.answer ?? null;
  }
  return requestApi<PatchAnswer>("/patch-notes/ask", post({ question }, signal));
}

export function summarizePatchNotes(question: string, language: "zh" | "en", signal?: AbortSignal): Promise<PatchSummary> {
  return requestApi<PatchSummary>("/patch-notes/summary", post({ question, language }, signal));
}

const post = (body: object, signal?: AbortSignal): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
});

export function latestVersion(status: PatchNotesStatus): PatchVersion | null {
  const { main, beta } = status;
  return main && beta ? (beta.date > main.date ? beta : main) : main ?? beta;
}
