import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { patchNotesAddress, summarizePatchNotes, WARHAMMER_3, type PatchAnswer, type PatchNotesStatus } from "../src/services/patchNotes";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "api", API_BASE_URL: "http://localhost:8000/api" }));

const address = "#player/patches?appId=1142710";
const source = "https://example.test/patch";
const status: PatchNotesStatus = {
  patches: 2, changes: 3, searchMode: "hybrid", summaries: true,
  first: { version: "v6.0.1", date: "2025-01-01" }, main: { version: "v6.0.1", date: "2025-01-01" },
  beta: { version: "v6.0.3", date: "2025-01-02" },
  timeline: [
    { version: "v6.0.3", branch: "beta", date: "2025-01-02", title: "Test beta", url: source + "/beta" },
    { version: "v6.0.1", branch: "main", date: "2025-01-01", title: "Test release", url: source },
  ],
};
const answer: PatchAnswer = {
  question: "v6.0.1", status: "answered", route: "version", explained: false,
  headline: { zh: "测试公告的改动", en: "Changes in the test patch" },
  when: { zh: "", en: "" }, detail: { zh: "", en: "" }, current: [], answerId: 17, notes: [], related: [],
  items: [{ id: 17, version: "v6.0.1", branch: "main", date: "2025-01-01", url: source,
    section: "Battle mechanics", kind: "change", text: "Test entry.", textZh: "", textZhFrom: null,
    shippedVersion: null, shippedDate: null, repeatsBeta: false, values: [] }],
};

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
  replies = {
    "/patch-notes": { ...status, timeline: [], summaries: false },
    "/patch-notes?appId=1142710": status, "/patch-notes/ask": answer,
    "/patch-notes/summary": { text: "测试总结。[1]", sources: [17] },
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace("http://localhost:8000/api", "");
    if (path === "/games") return new Response("[]");
    calls.push({ path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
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

it("opens a Warhammer deep link, cites the right announcement and keeps the game on follow-up questions", async () => {
  const question = "猎颅者 +2 & 100%？";
  open(address + "&q=" + encodeURIComponent(question));
  expect((await screen.findByRole("link", { name: "出处：v6.0.1" })).getAttribute("href")).toBe(source);
  expect(screen.getByRole("link", { name: "看公告原文" }).getAttribute("href")).toBe(source);
  expect(screen.getByText("Battle mechanics（1）")).toBeTruthy();
  expect(screen.getByText("Test entry.").getAttribute("lang")).toBe("en");
  expect(calls).toEqual([
    { path: "/patch-notes?appId=1142710", body: undefined },
    { path: "/patch-notes/ask", body: { question, appId: 1142710 } },
    { path: "/patch-notes/summary", body: { question, appId: 1142710, language: "zh" } },
  ]);
  replies["/patch-notes/ask"] = { ...answer, status: "not_found", headline: { zh: "没有这条记录。", en: "No entry." }, items: [], answerId: null };
  const box = screen.getByRole("textbox");
  fireEvent.change(box, { target: { value: "  下一款 DLC 呢？  " } });
  fireEvent.keyDown(box, { key: "Enter" });
  await screen.findByRole("heading", { name: "没有这条记录。" });
  expect(window.location.hash).toBe(patchNotesAddress("下一款 DLC 呢？", WARHAMMER_3));
  expect(screen.queryByText("AI 总结")).toBeNull();
  expect(calls.filter((call) => call.path.endsWith("/summary"))).toHaveLength(1);
});

it("switches games and opens main and beta releases with native Back navigation", async () => {
  open("#player/patches");
  fireEvent.click(screen.getByRole("link", { name: "战锤 3" }));
  const history = within(await screen.findByRole("navigation", { name: "版本时间线" }));
  expect(history.getByRole("link", { name: /看 v6.0.1 公告原文/ }).getAttribute("href")).toBe(source);
  expect(screen.getByRole("link", { name: "猎颅者改了什么？" }).getAttribute("href")).toBe(patchNotesAddress("猎颅者改了什么？", WARHAMMER_3));
  fireEvent.click(history.getByRole("link", { name: /^v6.0.1/ }));
  await screen.findByText("AI 总结");
  expect(window.location.hash).toBe(address + "&q=v6.0.1");
  fireEvent.click(history.getByRole("link", { name: /^v6.0.3 测试版/ }));
  await waitFor(() => expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("v6.0.3 beta"));
  expect(window.location.hash).toBe(address + "&q=v6.0.3%20beta");
  fireEvent.click(screen.getByRole("link", { name: "杀戮尖塔 2" }));
  await screen.findByRole("link", { name: /超能光束/ });
  expect(window.location.hash).toBe("#player/patches");
  expect(screen.queryByText("AI 总结")).toBeNull();
  expect(screen.queryByText("版本时间线")).toBeNull();
  act(() => window.history.back());
  await screen.findByText("AI 总结");
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("v6.0.3 beta");
  fireEvent.click(screen.getByRole("button", { name: "English" }));
  await waitFor(() => expect(calls.at(-1)?.body).toEqual({ question: "v6.0.3 beta", appId: 1142710, language: "en" }));
  expect(screen.getByRole("link", { name: /splash attacks/ }).getAttribute("href")).toContain("appId=1142710");
});

it("offers the Warhammer import when only the other game's data is available", async () => {
  replies["/patch-notes?appId=1142710"] = { ...status, patches: 0, first: null, main: null, beta: null, timeline: [] };
  open(address + "&q=v6.0.1");
  await screen.findByText("python -m app.scripts.sync_patch_notes --app-id 1142710");
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(calls).toHaveLength(1);
});

it("keeps the unit from the section and identifies a beta entry without a known main release", async () => {
  replies["/patch-notes/ask"] = { ...answer, route: "entity", items: [
    { ...answer.items[0], branch: "beta", section: "Steam Tank", version: "v6.0.3" },
  ] };
  open(address);
  fireEvent.click(screen.getByRole("link", { name: /蒸汽坦克/ }));
  await screen.findByText(/未查到转正公告/);
  expect(screen.getByRole("heading", { name: "Steam Tank" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "看公告原文" }).getAttribute("href")).toBe(source);
});

it("does not show a late Warhammer summary for a different game with the same question", async () => {
  const late = Promise.withResolvers<unknown>();
  replies["/patch-notes/summary"] = late.promise;
  open(address + "&q=v6.0.1");
  await waitFor(() => expect(calls.at(-1)?.path).toBe("/patch-notes/summary"));
  replies["/patch-notes/ask"] = { ...answer, headline: { zh: "另一款游戏的公告", en: "A different game" } };
  window.location.hash = "#player/patches?q=v6.0.1";
  await screen.findByText("另一款游戏的公告");
  await act(async () => late.resolve({ text: "过期总结。[1]", sources: [17] }));
  expect(screen.queryByText("AI 总结")).toBeNull();
  expect(calls.at(-1)).toEqual({ path: "/patch-notes/ask", body: { question: "v6.0.1" } });
});

it("keeps each entry's own link available while generating, then retries only the summary", async () => {
  const pending = Promise.withResolvers<unknown>();
  replies["/patch-notes/summary"] = pending.promise;
  replies["/patch-notes/ask"] = { ...answer, items: [
    ...answer.items, { ...answer.items[0], id: 18, text: "Second entry.", url: source + "/second" },
  ] };
  open(address + "&q=v6.0.1");
  await screen.findByText(/本地 DeepSeek 正在生成总结/);
  expect(screen.getAllByRole("link", { name: "看公告原文" }).map((link) => link.getAttribute("href"))).toEqual([source, source + "/second"]);
  await act(async () => pending.reject(new Error("offline")));
  expect(screen.getByText(/仍可查看下方公告原文/)).toBeTruthy();
  replies["/patch-notes/summary"] = { text: "总结。[1]", sources: [18] };
  fireEvent.click(screen.getByRole("button", { name: "重试总结" }));
  expect((await screen.findByRole("link", { name: "出处：v6.0.1" })).getAttribute("href")).toBe(source + "/second");
  expect(screen.queryByRole("button", { name: "重试总结" })).toBeNull();
  expect(calls.map(({ path }) => path)).toEqual(["/patch-notes?appId=1142710", "/patch-notes/ask", "/patch-notes/summary", "/patch-notes/summary"]);
});

it("offers a retry for an empty response and ignores a late summary in another language", async () => {
  const pending = Promise.withResolvers<unknown>();
  replies["/patch-notes/summary"] = pending.promise;
  open(address + "&q=v6.0.1");
  await screen.findByText(/本地 DeepSeek 正在生成总结/);
  replies["/patch-notes/summary"] = { text: null, sources: [] };
  fireEvent.click(screen.getByRole("button", { name: "English" }));
  const retry = await screen.findByRole("button", { name: "Retry summary" });
  await act(async () => pending.resolve({ text: "过期总结。[1]", sources: [17] }));
  expect(screen.queryByText("AI summary")).toBeNull();
  expect(screen.getByRole("link", { name: "Read the announcement" }).getAttribute("href")).toBe(source);
  replies["/patch-notes/summary"] = { text: "Updated summary.[1]", sources: [17] };
  fireEvent.click(retry);
  await screen.findByText("AI summary");
  expect(calls.at(-1)?.body).toEqual({ question: "v6.0.1", language: "en", appId: 1142710 });
});

it("extends only the Warhammer summary deadline to 65 seconds", async () => {
  vi.useFakeTimers();
  try {
    const stalled = vi.fn((_url, init: RequestInit) => new Promise((_resolve, reject) => {
      init.signal!.addEventListener("abort", () => reject(new Error("aborted")));
    }));
    vi.stubGlobal("fetch", stalled);
    const original = summarizePatchNotes("v0.1", "zh").catch((error) => error);
    const warhammer = summarizePatchNotes("v6.0.1", "zh", undefined, WARHAMMER_3).catch((error) => error);
    await vi.advanceTimersByTimeAsync(30_000);
    expect((await original).message).toContain("timed out");
    await vi.advanceTimersByTimeAsync(34_999);
    expect(stalled.mock.calls[1][1].signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    expect((await warhammer).message).toContain("timed out");
  } finally {
    vi.useRealTimers();
  }
});
