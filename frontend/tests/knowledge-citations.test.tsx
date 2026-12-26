import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { KnowledgeSources } from "../src/components/WarhammerSources";
import { LanguageProvider, LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { knowledgeGame } from "../src/services/patchNotes";
import { summarizeSources, type SourceSummary } from "../src/services/warhammerSources";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "api", API_BASE_URL: "http://localhost:8000/api" }));

const tower = {
  key: "body:427520:tower", url: "https://wiki.factorio.com/Tower?oldid=10", title: "Tower",
  excerpt: "A tower provides heat. It burns fuel.", quote: "It burns fuel.",
};
const second = { ...tower, excerpt: "The tower is available on the planet.", quote: "The tower is available on the planet." };
const power = {
  key: "body:427520:power", url: "https://wiki.factorio.com/Power?oldid=15", title: "Power",
  excerpt: "It can supply power.", quote: "It can supply power.",
};
const answer: SourceSummary = {
  text: "供热塔燃烧燃料，可以供电。", key: tower.key, quote: tower.quote, method: "deepseek", citations: [tower, second, power, second],
};

async function open(summary: SourceSummary | Response, language = "zh", active = true, reranker?: boolean | null) {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
  const status = { counts: { guide: 2 }, summaries: true, reranker: { active, model: "local-cross-encoder" },
    wikiSync: { fresh: 2, configured: 2, missing: 0, cached: 0, notes: 0, license: "" } };
  const card = { ...tower, kind: "guide", author: "Wiki", requirements: {}, status: "reference", evidence: [],
    reason: { zh: "仅供参考", en: "For reference" } };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/summary")) return summary instanceof Response ? summary : Response.json(summary);
    return Response.json(url.endsWith("/search") ? { total: 1, results: [card], reranker } : status);
  }));
  const game = knowledgeGame(427520)!;
  render(<LanguageProvider><KnowledgeSources game={game} search={{ appId: game.appId, kind: "guide", query: "Tower" }} /></LanguageProvider>);
  fireEvent.click(await screen.findByRole("button", { name: language === "zh" ? "从资料中回答" : "Answer from sources" }));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

it("cites both passages of one article and an off-page article once, in order", async () => {
  await open(answer);
  const panel = (await screen.findByText(answer.text!)).closest("aside")!;
  const list = within(panel).getByRole("list", { name: "引用依据" });
  expect(screen.getByText("本地重排已启用").title).toBe("local-cross-encoder");
  const items = within(list).getAllByRole("listitem");
  expect(items).toHaveLength(3);
  [tower, second, power].forEach((item, index) => {
    const source = within(items[index]);
    expect(source.getByRole("link", { name: item.title }).getAttribute("href")).toBe(item.url);
    expect(source.getByText(item.quote).getAttribute("cite")).toBe(item.url);
  });
});

it.each([
  { quote: "Unsupported." },
  { key: "body:413150:other" },
  { key: "wiki:427520:power" },
  { url: "https://wiki.factorio.com.untrusted.test/article" },
  { url: "https://stardewvalleywiki.com/article" },
  { url: "http://wiki.factorio.com/article" },
  { url: "javascript:alert(1)" },
  { url: "relative/path" },
])("withholds the entire answer when one citation is invalid: %j", async (patch) => {
  await open({ ...answer, citations: [tower, { ...power, ...patch }] });
  await screen.findByText(/暂时没有可核实的回答/);
  expect(screen.queryByText(answer.text!)).toBeNull();
  expect(screen.queryByRole("link", { name: "Power" })).toBeNull();
});

it("keeps local search available when reranking is off and no answer is supported", async () => {
  await open({ key: null, text: null, quote: null, citations: [] }, "en", false);
  await screen.findByText(/No verified answer/);
  expect(screen.getByText("Local reranking off")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Tower" }).getAttribute("href")).toBe(tower.url);
});

it("shows the search fallback even if the reranker was available on page load", async () => {
  await open(answer, "zh", true, false);
  await screen.findByText(answer.text!);
  expect(screen.getByText("本地重排未启用")).toBeTruthy();
  expect(screen.queryByText("本地重排已启用")).toBeNull();
});

it("offers retry on request failure without reporting missing evidence", async () => {
  await open(new Response(null, { status: 503 }));
  expect((await screen.findByRole("alert")).textContent).toContain("请求失败");
  expect(screen.queryByText(/暂时没有可核实的回答/)).toBeNull();
  expect(screen.getByRole("link", { name: "Tower" })).toBeTruthy();
  vi.stubGlobal("fetch", vi.fn(async () => Response.json(answer)));
  fireEvent.click(screen.getByRole("button", { name: "重试回答" }));
  await screen.findByText(answer.text!);
  expect(screen.queryByRole("alert")).toBeNull();
});

it("allows two 55-second local model calls for generation and verification", async () => {
  vi.useFakeTimers();
  try {
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
      vi.advanceTimersByTime(110_000);
      if (init.signal?.aborted) throw new Error("Aborted");
      return Response.json(answer);
    }));
    const query = { appId: 427520, kind: "guide", query: "Tower" } as const;
    await expect(summarizeSources(query, "zh", new AbortController().signal)).resolves.toEqual(answer);
  } finally {
    vi.useRealTimers();
  }
});
