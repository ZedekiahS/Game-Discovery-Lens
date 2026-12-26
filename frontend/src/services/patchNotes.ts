import games from "../../../catalog/patch-notes/knowledge-games.json";
import examples from "../data/patchNotesExamples.json";
import { requestApi } from "./http";
import { DATA_MODE } from "./runtime";

export type Bilingual = { zh: string; en: string };
export type PatchBranch = "main" | "beta";
export type PatchVersion = { version: string; date: string };
export type PatchRelease = PatchVersion & { branch: PatchBranch; url: string; title: string };
export const WARHAMMER_3 = 1142710;

export interface PatchNotesStatus {
  patches: number;
  changes: number;
  first: PatchVersion | null;
  main: PatchVersion | null;
  beta: PatchVersion | null;
  searchMode: "hybrid" | "keyword" | null;
  summaries: boolean;
  timeline?: PatchRelease[];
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
export const warhammerExamples: Bilingual[] = [
  { zh: "6.0.1 对溅射攻击做了什么改动？", en: "How did 6.0.1 change splash attacks?" },
  { zh: "猎颅者改了什么？", en: "What changed for Skulltaker?" },
  { zh: "5.3.1 修复了蒸汽坦克近战后无法开炮的问题吗？", en: "Did 5.3.1 fix the Steam Tank failing to fire after melee combat?" },
];

export interface KnowledgeGame {
  appId: number;
  name: string;
  nameZh: string;
  domains?: string[];
  examples: { official: Bilingual[]; wiki: Bilingual[]; guide: Bilingual[] };
}

export const knowledgeGames: KnowledgeGame[] = [{
  appId: WARHAMMER_3, name: "Warhammer III", nameZh: "战锤 3",
  examples: {
    official: warhammerExamples,
    wiki: [
      { zh: "矮人清算时代有多少回合", en: "How long is the Dwarfs' Age of Reckoning?" },
      { zh: "坐骑解锁", en: "Unlocking mounts" },
    ],
    guide: [
      { zh: "震旦商队", en: "Caravan Master" },
      { zh: "矮人清算时代", en: "Dwarfs' Age of Reckoning" },
      { zh: "路障补充弹药", en: "Barricades and ammunition" },
      { zh: "攻城时怎么登墙", en: "How to climb walls in a siege" },
    ],
  },
}, ...games];

export const knowledgeGame = (appId?: number) => knowledgeGames.find((game) => game.appId === appId);
export const QUESTION_LIMIT = 200;

/** Omitting the game keeps the original Slay the Spire 2 addresses and requests unchanged. */
export function patchNotesAddress(question: string, appId?: number) {
  const query = [appId && `appId=${appId}`, question && `q=${encodeURIComponent(question)}`].filter(Boolean).join("&");
  return `#player/patches${query ? `?${query}` : ""}`;
}

const loadDemo = async () => (await import("../data/patchNotesDemo.json")).default as unknown as {
  status: PatchNotesStatus; answers: { question: Bilingual; answer: PatchAnswer }[];
};
const comparable = (question: string) => question.toLowerCase().replace(/[\s?？。.!！]/g, "");

export async function loadPatchNotesStatus(signal?: AbortSignal, appId?: number): Promise<PatchNotesStatus> {
  return DATA_MODE === "demo" ? (await loadDemo()).status : requestApi<PatchNotesStatus>(`/patch-notes${appId ? `?appId=${appId}` : ""}`, { signal });
}

/** Null when demo mode has no stored answer for the question. */
export async function askPatchNotes(question: string, signal?: AbortSignal, appId?: number): Promise<PatchAnswer | null> {
  if (DATA_MODE === "demo") {
    const asked = comparable(question);
    const stored = (await loadDemo()).answers.find((entry) => comparable(entry.question.zh) === asked || comparable(entry.question.en) === asked);
    return stored?.answer ?? null;
  }
  return requestApi<PatchAnswer>("/patch-notes/ask", post({ question, appId }, signal));
}

export function summarizePatchNotes(question: string, language: "zh" | "en", signal?: AbortSignal, appId?: number): Promise<PatchSummary> {
  // Local generation can take up to 55 seconds on the server.
  return requestApi<PatchSummary>("/patch-notes/summary", post({ question, language, appId }, signal), knowledgeGame(appId) ? 65_000 : undefined);
}

const post = (body: object, signal?: AbortSignal): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
});

export function latestVersion(status: PatchNotesStatus): PatchVersion | null {
  const { main, beta } = status;
  return main && beta ? (beta.date > main.date ? beta : main) : main ?? beta;
}
