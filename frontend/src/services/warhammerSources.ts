import type { Language } from "../i18n";
import { requestApi } from "./http";
import { knowledgeGame, WARHAMMER_3, type Bilingual } from "./patchNotes";

export type SourceKind = "wiki" | "guide" | "mod";
export interface SourceSearch {
  /** Legacy Warhammer requests omit the app ID. */
  appId?: number;
  kind: SourceKind;
  query: string;
  mod?: string;
  other?: string;
  offset?: number;
  bodiesOnly?: boolean;
}
interface SyncJob { lastSuccess: number | null; next?: number; failed?: boolean; running: boolean }
export interface SyncStatus { automatic: boolean; official?: SyncJob | null; community?: SyncJob | null; warnings: string[] }
export interface WikiSync {
  configured: number;
  fresh: number;
  snapshot?: string;
  cached: number;
  missing: number;
  notes: number;
  license: string;
}
export interface SourceStatus {
  current: string;
  releaseDate: string;
  syncedAt: string;
  counts: Record<SourceKind, number>;
  summaries: boolean;
  guideBodies?: number;
  guidePassages?: number;
  sync?: SyncStatus;
  wikiSync?: WikiSync;
  reranker?: { active: boolean; model: string };
  mods: { key: string; title: string; aliases: string[] }[];
}
interface Evidence { title: string; url: string; text: string; version: string; date: string }
export interface SourceVerdict {
  status: "outdated" | "changed" | "current" | "unknown" | "compatible" | "conflict" | "requires_patch" | "requires" | "reference";
  reason: Bilingual;
  evidence: Evidence[];
}
export interface SourceCard extends SourceVerdict {
  kind: SourceKind;
  key: string;
  title: string;
  url: string;
  author: string;
  updated: string;
  version: string;
  excerpt: string;
  requirements: Record<string, string>;
  passageCount?: number;
  stale?: boolean;
}
export interface SourceResults {
  total: number;
  results: SourceCard[];
  patches?: Record<string, string>;
  reranker?: boolean | null;
}
type Citation = Pick<SourceCard, "key" | "title" | "url" | "excerpt"> & { quote: string };
export interface SourceSummary {
  text: string | null;
  key: string | null;
  quote: string | null;
  method?: "extractive" | "deepseek";
  citations?: Citation[];
}
export const SOURCE_PAGE_SIZE = 8;

/** Multiple passages may come from the same article, or from outside the visible results. */
export function citedPassages(summary: SourceSummary, search: SourceSearch, results: SourceCard[]): Citation[] {
  const { key, quote, citations } = summary;
  if (!key || typeof quote !== "string" || !quote.trim()) return [];
  if (citations != null && !Array.isArray(citations)) return [];
  if (!citations?.length) {
    const card = results.find((item) => item.key === key);
    return card?.excerpt.includes(quote) ? [{ ...card, quote }] : [];
  }

  const domains = knowledgeGame(search.appId)?.domains;
  const prefix = `${search.kind === "guide" ? "body" : "wiki"}:${search.appId}:`;
  if (!domains || citations[0]?.key !== key || citations[0]?.quote !== quote) return [];
  const checked: Citation[] = [];
  for (const item of citations) {
    if (typeof item?.key !== "string" || !item.key.startsWith(prefix) || !item.key.slice(prefix.length).trim()
        || typeof item.title !== "string" || !item.title.trim() || typeof item.quote !== "string" || !item.quote.trim()
        || typeof item.excerpt !== "string" || !item.excerpt.includes(item.quote)) return [];
    try {
      const url = new URL(item.url);
      if (url.protocol !== "https:" || url.username || url.password || url.port || !domains.includes(url.hostname)) return [];
    } catch {
      return [];
    }
    const visible = results.find((card) => card.key === item.key);
    if (visible && (visible.stale || visible.url !== item.url ||
        (visible.status === "outdated" && visible.excerpt === item.excerpt))) return [];
    if (!checked.some((ref) => ref.key === item.key && ref.quote === item.quote)) checked.push(item);
  }
  return checked;
}

/** Only public searches and Workshop selections belong in history. Pasted advice stays in the form. */
export function sourceAddress({ appId = WARHAMMER_3, kind, query, mod, other, offset, bodiesOnly }: SourceSearch) {
  const params = new URLSearchParams({ appId: String(appId), kind });
  if (query) params.set("q", query);
  if (mod) params.set("mod", mod);
  if (other) params.set("other", other);
  if (offset) params.set("offset", String(offset));
  if (kind === "guide" && bodiesOnly) params.set("body", "1");
  return `#player/patches?${params}`;
}

export function readSourceSearch(params: URLSearchParams): SourceSearch | undefined {
  const appId = Number(params.get("appId") ?? WARHAMMER_3);
  const kind = params.get("kind");
  if (!knowledgeGame(appId) || (kind === "mod" && appId !== WARHAMMER_3)) return;
  if (kind !== "wiki" && kind !== "guide" && kind !== "mod") return;
  const search: SourceSearch = { kind, query: (params.get("q") ?? "").trim() };
  if (appId !== WARHAMMER_3) search.appId = appId;
  const offset = Number(params.get("offset"));
  if (Number.isSafeInteger(offset) && offset > 0) search.offset = offset;
  if (kind === "guide" && params.get("body") === "1") search.bodiesOnly = true;
  if (kind === "mod" && params.get("mod")) {
    search.mod = params.get("mod")!;
    search.other = params.get("other") || undefined;
  }
  return search;
}

const base = "/patch-notes/sources";
const post = (body: object, signal: AbortSignal): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
});
export const getSourceStatus = (signal: AbortSignal, appId?: number) =>
  requestApi<SourceStatus>(appId ? `${base}?appId=${appId}` : base, { signal });
export const searchSources = (search: SourceSearch, signal: AbortSignal) =>
  requestApi<SourceResults>(`${base}/search`, post(search, signal));
export const readPassages = (key: string, offset: number, signal: AbortSignal, appId?: number) =>
  requestApi<SourceResults>(`${base}/read`, post({ key, offset, appId }, signal));
export const checkGuide = (text: string, version: string, signal: AbortSignal, appId?: number) =>
  requestApi<SourceVerdict>(`${base}/check`, post({ text, version: version || undefined, appId }, signal));
export function summarizeSources(search: SourceSearch, language: Language, signal: AbortSignal) {
  // Profile answers may spend up to 55 s each on generation and verification, plus retrieval.
  const timeout = search.appId && search.appId !== WARHAMMER_3 ? 120_000 : 65_000;
  return requestApi<SourceSummary>(`${base}/summary`, post({ ...search, language }, signal), timeout);
}
