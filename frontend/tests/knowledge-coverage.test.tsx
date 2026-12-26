import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LanguageProvider, LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { KnowledgeSources } from "../src/components/WarhammerSources";
import { knowledgeGame } from "../src/services/patchNotes";
import type { SourceSummary, WikiSync } from "../src/services/warhammerSources";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "api", API_BASE_URL: "http://localhost:8000/api" }));

const coverage: WikiSync = { configured: 30, fresh: 20, cached: 7, missing: 3, notes: 14,
  license: "https://creativecommons.org/licenses/by-nc-sa/4.0/" };
const article = { key: "wiki:413150:sprinkler", kind: "wiki", title: "Sprinkler", author: "Wiki contributors",
  url: "https://example.test/Sprinkler", excerpt: "The device waters adjacent tiles.",
  requirements: {}, reason: { zh: "仅供参考", en: "For reference" }, status: "reference", evidence: [] };
const answer: SourceSummary = { key: article.key, quote: article.excerpt, text: article.excerpt, method: "extractive" };

function open({ wikiSync = coverage, summary = answer, author = article.author, language = "zh", failed = false } = {}) {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
  const status = { counts: { wiki: 1 }, summaries: true, wikiSync, sync: { automatic: true, warnings: ["wiki"],
    community: { failed, lastSuccess: 1720000000 } } };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(
    url.endsWith("/search") ? { total: 1, results: [{ ...article, author }] } : url.endsWith("/summary") ? summary : status)));
  const game = knowledgeGame(413150)!;
  render(<LanguageProvider><KnowledgeSources game={game} search={{ appId: game.appId, query: "sprinkler", kind: "wiki" }} /></LanguageProvider>);
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

it("separates verified, cached and unavailable pages from bilingual notes without a duplicate warning", async () => {
  open();
  await screen.findByText("已核实 20 / 30 页");
  expect(screen.getByText("沿用缓存 7 页")).toBeTruthy();
  expect(screen.getByText("暂缺 3 页")).toBeTruthy();
  expect(screen.getByText("双语整理 14 条")).toBeTruthy();
  expect(screen.queryByText(/本次 Wiki 更新不完整/)).toBeNull();
  expect(screen.getByRole("link", { name: /CC BY-NC-SA 4.0/ }).getAttribute("href")).toBe(coverage.license);
});

it("labels the last saved snapshot on failure and ignores an unexpected attribution URL", async () => {
  open({ language: "en", failed: true, wikiSync: { ...coverage, license: "https://example.test/licenses/by-nc-sa/3.0/" } });
  await screen.findByText("Wiki & guides · last saved");
  expect(screen.getByText("Sync failed")).toBeTruthy();
  expect(screen.getByText("7 cached")).toBeTruthy();
  expect(screen.queryByRole("link", { name: /CC BY-NC-SA/ })).toBeNull();
});

it.each([
  [article.author, "原文摘录"],
  ["Game Discovery Lens · bilingual notes / 双语整理", "摘自双语整理"],
])("attributes a direct answer from %s to its actual source", async (author, label) => {
  open({ author });
  fireEvent.click(await screen.findByRole("button", { name: "从资料中回答" }));
  const panel = (await screen.findByText(label)).closest("aside")!;
  expect(within(panel).getByText(article.excerpt)).toBeTruthy();
  expect(within(panel).getByRole("link").getAttribute("href")).toBe(article.url);
  expect(screen.queryByText(/DeepSeek/)).toBeNull();
});

it("shows the local model label once without repeating a verbatim answer", async () => {
  open({ summary: { ...answer, method: "deepseek" } });
  fireEvent.click(await screen.findByRole("button", { name: "从资料中回答" }));
  const panel = (await screen.findByText("本地 DeepSeek 总结")).closest("aside")!;
  expect(within(panel).getAllByText(article.excerpt)).toHaveLength(1);
  expect(within(panel).getByRole("link").getAttribute("href")).toBe(article.url);
});

it("does not present a direct answer without matching local evidence", async () => {
  open({ summary: { ...answer, quote: "Missing sentence." } });
  fireEvent.click(await screen.findByRole("button", { name: "从资料中回答" }));
  await screen.findByText(/暂时没有可核实的回答/);
  expect(screen.queryByText("原文摘录")).toBeNull();
  expect(screen.queryByText("Missing sentence.")).toBeNull();
});
