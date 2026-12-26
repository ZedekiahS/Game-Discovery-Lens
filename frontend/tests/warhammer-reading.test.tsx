import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { readSourceSearch, sourceAddress } from "../src/services/warhammerSources";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "api", API_BASE_URL: "http://localhost:8000/api" }));

const entry = {
  kind: "guide", key: "body:tactics:Kislev:Campaign", title: "Kislev / Campaign",
  url: "https://2d4chan.org/mediawiki/index.php?oldid=123#Campaign", author: "Contributors",
  excerpt: "Hold the pass.", status: "unknown", reason: { zh: "未知", en: "Unknown" },
  updated: "2024-01-01", version: "", passageCount: 10, evidence: [], requirements: {},
};
const status = {
  current: "9.0.6", releaseDate: "2026-12-08", syncedAt: "2026-12-09", mods: [],
  counts: { guide: 20, wiki: 10, mod: 2 }, guideBodies: 12, guidePassages: 42,
  sync: { automatic: true, official: { lastSuccess: 1770000000, failed: false, running: false },
    community: { lastSuccess: 1770000000, failed: true, running: false }, warnings: ["steam-body"] },
};

let bodies: Record<string, unknown>[];
let patches: Record<string, string>;
beforeEach(() => {
  bodies = [];
  patches = {};
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "zh");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const body = init?.body && JSON.parse(String(init.body));
    if (body) bodies.push(body);
    let result: unknown = [];
    if (url.endsWith("/sources")) result = status;
    if (url.endsWith("/search")) result = { total: 1, results: [entry], patches };
    if (url.endsWith("/read")) result = { total: 10, results: [{ ...entry, excerpt: body.offset ? "Further down." : "First passage." }] };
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

it("persists the guide body filter and pages through a locally indexed chapter on demand", async () => {
  const search = { kind: "guide" as const, query: "基斯里夫", bodiesOnly: true };
  const url = sourceAddress(search);
  expect(readSourceSearch(new URLSearchParams(url.split("?")[1]))).toEqual(search);
  window.history.replaceState(null, "", "/" + url);
  render(<App />);
  const button = await screen.findByRole("button", { name: "阅读正文 · 10 段" });
  expect(bodies).toEqual([search]);
  expect(screen.getByText("42 段")).toBeTruthy();
  expect(screen.getByText("只看正文").getAttribute("aria-current")).toBe("page");
  expect(screen.getByText(/部分 Steam 指南/)).toBeTruthy();
  expect(screen.getByText("CC BY-NC-SA 3.0").getAttribute("href")).toContain("by-nc-sa/3.0");
  fireEvent.click(button);
  expect(await screen.findByText(/First passage/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "下一组" }));
  expect(await screen.findByText(/Further down/)).toBeTruthy();
  expect(bodies.slice(1)).toEqual([{ key: entry.key, offset: 0 }, { key: entry.key, offset: 8 }]);
  fireEvent.click(screen.getByRole("button", { name: "收起正文" }));
  expect(screen.queryByText(/Further down/)).toBeNull();
  fireEvent.click(screen.getByText(/自动同步/));
  expect(screen.getByText(/更新失败，保留上次资料/)).toBeTruthy();
});

it("offers related Workshop links without declaring them mandatory", async () => {
  patches = { "Example submod": "https://steamcommunity.com/sharedfiles/filedetails/?id=5" };
  window.history.replaceState(null, "", "/" + sourceAddress({ kind: "mod", query: "", mod: "a", other: "b" }));
  render(<App />);
  const patch = await screen.findByRole("link", { name: "Example submod" });
  expect(patch.getAttribute("href")).toBe(patches["Example submod"]);
  expect(screen.getByText("相关适配补丁")).toBeTruthy();
});
