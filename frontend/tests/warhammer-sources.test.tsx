import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { sourceAddress, type SourceCard, type SourceStatus } from "../src/services/warhammerSources";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "api", API_BASE_URL: "http://localhost:8000/api" }));

const base = "/patch-notes/sources";
const status: SourceStatus = {
  current: "9.0.6", releaseDate: "2026-01-02", syncedAt: "2026-01-03",
  counts: { wiki: 9, guide: 2, mod: 3 }, summaries: true,
  mods: [
    { key: "iee", title: "Expanded map", aliases: ["IEE", "地图扩展"] },
    { key: "mix", title: "MIXER", aliases: ["混合器"] },
    { key: "other", title: "Other", aliases: [] },
  ],
};
const page: SourceCard = {
  kind: "wiki", key: "mount", title: "Mounts", url: "https://totalwarwarhammer.fandom.com/wiki/Mounts#坐骑_解锁",
  author: "Wiki contributors", updated: "", version: "", excerpt: "An example from the indexed source.",
  status: "reference", reason: { zh: "社区资料", en: "Community entry" }, evidence: [], requirements: {},
};
const evidence = { title: "Official release", url: "https://example.test/notes", version: "2.0", date: "", text: "A later change." };
const calls: { path: string; body: unknown }[] = [];
let replies: Record<string, unknown>;
function open(hash: string) {
  window.history.replaceState(null, "", "/" + hash);
  return render(<App />);
}
beforeEach(() => {
  window.localStorage.clear();
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "zh");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  calls.length = 0;
  replies = { "": status, "/search": { total: 1, results: [page] } };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace("http://localhost:8000/api", "");
    if (path === "/games") return new Response("[]");
    calls.push({ path, body: init?.body && JSON.parse(String(init.body)) });
    const result = await replies[path.slice(base.length)];
    if (result instanceof Error) throw result;
    return new Response(JSON.stringify(result));
  }));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

it("opens an encoded search and requests a cited summary only on demand", async () => {
  const query = "坐骑 +2 & #1";
  open(sourceAddress({ kind: "wiki", query }));
  expect((await screen.findByRole("link", { name: "Mounts" })).getAttribute("href")).toBe(page.url);
  expect(screen.getByRole("link", { name: "CC BY-NC-SA" }).getAttribute("href")).toBe("https://www.fandom.com/licensing");
  expect(screen.getByText(page.author)).toBeTruthy();
  expect(calls).toEqual([{ path: base, body: undefined }, { path: base + "/search", body: { kind: "wiki", query } }]);
  replies["/summary"] = { key: page.key, quote: "indexed source", text: "可追溯的总结" };
  fireEvent.click(screen.getByRole("button", { name: /用本地 DeepSeek/ }));
  const summary = (await screen.findByText("可追溯的总结")).closest("aside")!;
  expect(within(summary).getByText("indexed source")).toBeTruthy();
  expect(within(summary).getByRole("link").getAttribute("href")).toBe(page.url);
  expect(calls.at(-1)?.body).toEqual({ kind: "wiki", query, language: "zh" });
});

it("keeps patch evidence visible without offering a summary of outdated advice", async () => {
  replies["/search"] = { total: 1, results: [{ ...page, kind: "guide", status: "outdated", evidence: [evidence] }] };
  open(sourceAddress({ kind: "guide", query: "mounts" }));
  expect(await screen.findByText(/已暂停生成总结/)).toBeTruthy();
  expect(screen.getByText(evidence.text)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /用本地 DeepSeek/ })).toBeNull();
});

it("rejects mismatched quotes and keys, labels digests, and keeps Wiki attribution on guide results", async () => {
  const digest = { ...page, key: "digest:1", kind: "guide", url: "https://example.test/guide", status: "changed" };
  replies["/search"] = { total: 2, results: [digest, { ...page, kind: "guide", title: "Wiki Strategy", excerpt: "A separate strategy." }] };
  open(sourceAddress({ kind: "guide", query: "map" }));
  await screen.findByText("社区观点摘编");
  expect(screen.getByText("后续有调整，待核实")).toBeTruthy();
  expect(screen.getByRole("link", { name: "CC BY-NC-SA" })).toBeTruthy();
  expect(screen.getByText(page.excerpt).tagName).toBe("P");
  replies["/summary"] = { key: page.key, text: "跨条目总结", quote: page.excerpt };
  fireEvent.click(screen.getByRole("button", { name: /用本地 DeepSeek/ }));
  const retry = await screen.findByRole("button", { name: "重试总结" });
  expect(screen.queryByText("跨条目总结")).toBeNull();
  replies["/summary"] = { key: digest.key, text: "摘编总结", quote: page.excerpt };
  fireEvent.click(retry);
  const summary = (await screen.findByText("摘编总结")).closest("aside")!;
  expect(within(summary).getByText("社区观点摘编")).toBeTruthy();
  expect(within(summary).getByRole("link").getAttribute("href")).toBe(digest.url);
  expect(calls.filter((call) => call.path.endsWith("/search"))).toHaveLength(1);
});

it("checks a pasted passage privately with optional version and hides the verdict when edited", async () => {
  replies["/search"] = { total: 0, results: [] };
  replies["/check"] = { status: "outdated", reason: { zh: "坐骑解锁规则已调整", en: "Rules changed." }, evidence: [evidence] };
  const hash = sourceAddress({ kind: "guide", query: "" });
  open(hash);
  fireEvent.click(await screen.findByText("核查攻略原句"));
  fireEvent.click(screen.getByRole("button", { name: "填入坐骑示例" }));
  fireEvent.click(screen.getByRole("button", { name: "核查原句" }));
  await screen.findByText("该段已过时");
  expect(screen.getByRole("link", { name: evidence.title }).getAttribute("href")).toBe(evidence.url);
  expect(calls.at(-1)).toEqual({ path: base + "/check", body: { text: "坐骑需要消耗技能点解锁", version: "1.1.0" } });
  fireEvent.change(screen.getByLabelText("攻略原句"), { target: { value: "  private note  " } });
  expect(screen.queryByText("该段已过时")).toBeNull();
  fireEvent.change(screen.getByLabelText("攻略版本（可选）"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "核查原句" }));
  await screen.findByText("该段已过时");
  expect(calls.at(-1)?.body).toEqual({ text: "private note" });
  expect(window.location.hash).toBe(hash);
});

it("selects different mods by alias and keyword, preserving the pair, requirements and evidence", async () => {
  replies["/search"] = { total: 0, results: [] };
  open(sourceAddress({ kind: "mod", query: "" }));
  const first = await screen.findByRole("combobox", { name: "第一个 Mod" });
  fireEvent.change(first, { target: { value: "地图扩" } });
  expect(screen.getAllByRole("option")).toHaveLength(1);
  fireEvent.keyDown(first, { key: "Enter" });
  const second = screen.getByRole("combobox", { name: "第二个 Mod" });
  fireEvent.focus(second);
  expect(screen.queryByRole("option", { name: "Expanded map" })).toBeNull();
  fireEvent.change(second, { target: { value: "mix" } });
  fireEvent.click(screen.getByRole("option", { name: "MIXER" }));
  replies["/search"] = { total: 2, results: [
    { ...page, kind: "mod", key: "iee", status: "requires", requirements: { MIXER: "https://example.test/mix" }, evidence: [evidence] },
    { ...page, kind: "mod", key: "mix", status: "unknown", reason: { zh: "未找到作者声明", en: "No author statement." } },
  ] };
  fireEvent.click(screen.getByRole("button", { name: "对比 Mod" }));
  await screen.findByText("存在前置依赖");
  expect(calls.at(-1)?.body).toEqual({ kind: "mod", query: "", mod: "iee", other: "mix" });
  expect(window.location.hash).toBe("#player/patches?appId=1142710&kind=mod&mod=iee&other=mix");
  expect(screen.getByRole("link", { name: "MIXER" }).getAttribute("href")).toBe("https://example.test/mix");
  expect(screen.getByText("证据不足")).toBeTruthy();
  expect(screen.getByText("未找到作者声明")).toBeTruthy();
  expect(screen.getByText(evidence.text)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /DeepSeek/ })).toBeNull();
});

it("keeps pagination in the address and drops a previous language's pending summary", async () => {
  replies["/search"] = { total: 9, results: Array.from({ length: 8 }, (_, i) => ({ ...page, key: String(i) })) };
  const late = Promise.withResolvers<unknown>();
  replies["/summary"] = late.promise;
  open(sourceAddress({ kind: "wiki", query: "mount" }));
  fireEvent.click(await screen.findByRole("button", { name: /用本地 DeepSeek/ }));
  fireEvent.click(screen.getByRole("button", { name: "English" }));
  await act(async () => late.resolve({ key: "0", quote: page.excerpt, text: "过期总结" }));
  expect(screen.queryByText("过期总结")).toBeNull();
  expect(calls.filter((call) => call.path.endsWith("/summary"))).toHaveLength(1);
  replies["/search"] = { total: 9, results: [{ ...page, title: "Last page" }] };
  fireEvent.click(screen.getByRole("link", { name: "Next page" }));
  await screen.findByText("Last page");
  expect(calls.at(-1)?.body).toEqual({ kind: "wiki", query: "mount", offset: 8 });
  act(() => window.history.back());
  await waitFor(() => expect(calls.at(-1)?.body).toEqual({ kind: "wiki", query: "mount" }));
});

it("retries a failed status, distinguishes missing imports and makes no search for an empty collection", async () => {
  replies[""] = new Error("offline");
  open(sourceAddress({ kind: "guide", query: "" }));
  const retry = await screen.findByRole("button", { name: "重试" });
  replies[""] = { ...status, counts: { ...status.counts, guide: 0 } };
  fireEvent.click(retry);
  await screen.findByText("docker compose exec backend python -m app.scripts.sync_warhammer_sources");
  expect(calls.every((call) => call.path === base)).toBe(true);
});

it("keeps browsing and empty searches distinct and does not generate a summary without entries", async () => {
  open(sourceAddress({ kind: "guide", query: "" }));
  await screen.findByText("Mounts");
  replies["/search"] = { total: 0, results: [] };
  fireEvent.click(screen.getByRole("link", { name: "路障补充弹药" }));
  await screen.findByText(/没有匹配的资料/);
  expect(screen.queryByRole("button", { name: /DeepSeek/ })).toBeNull();
  expect(calls.at(-1)?.body).toEqual({ kind: "guide", query: "路障补充弹药" });
  expect(screen.getByRole("link", { name: "查看全部" }).getAttribute("href")).toBe("#player/patches?appId=1142710&kind=guide");
});
