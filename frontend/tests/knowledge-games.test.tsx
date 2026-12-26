import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { readPage } from "../src/hooks/usePage";
import { knowledgeGame, patchNotesAddress } from "../src/services/patchNotes";
import { sourceAddress, type SourceCard } from "../src/services/warhammerSources";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "api", API_BASE_URL: "http://localhost:8000/api" }));

const factory = 427520;
const farm = 413150;
const base = "/patch-notes/sources";
const source: SourceCard = {
  kind: "guide", key: "body:427520:train", title: "Train guide", url: "https://example.test/train",
  excerpt: "Place the signal on the right side.", author: "Wiki contributors (CC BY-NC-SA 3.0)",
  updated: "2026-01-01", version: "", status: "reference", passageCount: 2,
  reason: { zh: "仅供参考", en: "For reference" }, evidence: [], requirements: {},
};
const calls: { path: string; body: unknown }[] = [];
let replies: Record<string, unknown>;

function open(address: string) {
  window.history.replaceState(null, "", "/" + address);
  render(<App />);
}

beforeEach(() => {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "zh");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  calls.length = 0;
  const status = { counts: { guide: 3, wiki: 2, mod: 0 }, current: "2.0.1", summaries: true, mods: [] };
  replies = {
    [base + "?appId=" + factory]: { ...status, sync: { automatic: true, warnings: ["wiki"] } },
    [base + "?appId=" + farm]: status,
    [base + "/search"]: { total: 9, results: [source] },
    [base + "/read"]: { total: 2, results: [{ ...source, excerpt: "Chapter 1" }, { ...source, excerpt: "Chapter 2" }] },
    [base + "/check"]: { status: "unknown", reason: { zh: "待查证", en: "Check" }, evidence: [] },
    [base + "/summary"]: { text: "将信号灯放在右侧", key: source.key, quote: source.excerpt },
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace("http://localhost:8000/api", "");
    if (path === "/games") return new Response("[]");
    calls.push({ path, body: init?.body && JSON.parse(String(init.body)) });
    return new Response(JSON.stringify(await replies[path]));
  }));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

it.each([factory, farm])("selects the right examples, citations and summary for Steam app %i", async (appId) => {
  const game = knowledgeGame(appId)!;
  const url = "https://example.test/" + appId;
  const question = game.examples.official[0].zh;
  replies["/patch-notes?appId=" + appId] = { patches: 1, summaries: true };
  replies["/patch-notes/ask"] = {
    status: "answered", route: "version", items: [{ id: 15, kind: "change", version: "v2.0.1",
      section: "Changes", text: "Update", textZh: "", values: [], url }], related: [], notes: [], current: [],
    headline: { zh: "新版本" }, when: { zh: "" },
  };
  replies["/patch-notes/summary"] = { text: "变更摘要 [1]", sources: [15] };
  open(patchNotesAddress("", appId));
  expect(screen.getByRole("link", { name: game.nameZh, current: "page" })).toBeTruthy();
  expect(screen.queryByText("Mod 兼容性")).toBeNull();
  fireEvent.click(screen.getByRole("link", { name: question }));
  expect((await screen.findByRole("link", { name: "出处：v2.0.1" })).getAttribute("href")).toBe(url);
  expect(calls).toEqual([
    { path: "/patch-notes?appId=" + appId },
    { path: "/patch-notes/ask", body: { question, appId } },
    { path: "/patch-notes/summary", body: { language: "zh", question, appId } },
  ]);
});

it("keeps the game through filters, search, reading, summaries, paging and version checks", async () => {
  const search = { appId: factory, kind: "guide" as const, query: "信号灯 +1", bodiesOnly: true };
  open(sourceAddress(search));
  await screen.findByText(source.title);
  expect(screen.getByText(/Wiki 更新不完整/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "CC BY-NC-SA 3.0" })).toBeTruthy();
  expect(screen.queryByText(/战锤.*Wiki/)).toBeNull();
  expect(screen.getByRole("link", { name: "下一页" }).getAttribute("href")).toBe(sourceAddress({ ...search, offset: 8 }));
  expect(screen.getByRole("link", { name: "查看全部" }).getAttribute("href")).toBe(sourceAddress({ ...search, query: "" }));
  expect(calls).toEqual([{ path: base + "?appId=" + factory }, { path: base + "/search", body: search }]);
  fireEvent.click(screen.getByRole("button", { name: "阅读正文 · 2 段" }));
  await screen.findByText("Chapter 2");
  expect(calls.at(-1)?.body).toEqual({ appId: factory, key: source.key, offset: 0 });
  fireEvent.click(screen.getByRole("button", { name: "用本地 DeepSeek 总结" }));
  await screen.findByText("将信号灯放在右侧");
  expect(calls.at(-1)?.body).toEqual({ ...search, language: "zh" });
  fireEvent.click(screen.getByText("核查攻略原句"));
  expect(screen.queryByText("填入坐骑示例")).toBeNull();
  fireEvent.change(screen.getByLabelText("攻略原句"), { target: { value: "旧说法" } });
  fireEvent.change(screen.getByLabelText("攻略版本（可选）"), { target: { value: "1.0" } });
  fireEvent.click(screen.getByRole("button", { name: "核查原句" }));
  await screen.findByText("待查证");
  expect(calls.at(-1)?.body).toEqual({ appId: factory, text: "旧说法", version: "1.0" });
  expect(decodeURIComponent(window.location.hash)).not.toContain("旧说法");
  fireEvent.change(screen.getByLabelText("搜索社区攻略"), { target: { value: "总线" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索" }));
  await waitFor(() => expect(calls.at(-1)?.body).toEqual({ ...search, query: "总线" }));
});

it("drops a delayed entry when the URL switches games with the same query", async () => {
  const pending = Promise.withResolvers<unknown>();
  const shared = { kind: "wiki" as const, query: "铁" };
  replies[base + "/search"] = pending.promise;
  open(sourceAddress({ ...shared, appId: factory }));
  await waitFor(() => expect(calls.at(-1)?.path).toBe(base + "/search"));
  replies[base + "/search"] = { total: 1, results: [{ ...source, title: "Iron bar", author: "Game Discovery Lens" }] };
  window.location.hash = sourceAddress({ ...shared, appId: farm });
  await screen.findByText("Iron bar");
  await act(async () => pending.resolve({ total: 1, results: [source] }));
  expect(screen.queryByText(source.title)).toBeNull();
  expect(screen.queryByText(/Wiki 更新不完整/)).toBeNull();
  expect(calls.at(-1)?.body).toEqual({ ...shared, appId: farm });
});

it("never sends unsupported game IDs or Workshop deep links to another game's API", () => {
  expect(readPage(sourceAddress({ appId: farm, kind: "mod", query: "", mod: "x" })).sourceSearch).toBeUndefined();
  open("#player/patches?appId=999&kind=wiki&q=mounts");
  expect(screen.getByText(/暂未收录这款游戏/)).toBeTruthy();
  expect(calls).toEqual([]);
});
