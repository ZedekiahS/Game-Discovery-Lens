import { StrictMode } from "react";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WarhammerSources } from "../src/components/WarhammerSources";
import { LANGUAGE_STORAGE_KEY, LanguageProvider } from "../src/i18n";
import type { ModReport } from "../src/services/warhammerLocalMods";

const runtime = vi.hoisted(() => ({ DATA_MODE: "api", API_BASE_URL: "https://catalog.example/api" }));
vi.mock("../src/services/runtime", () => runtime);

const scanner = "/__local/warhammer-mods";
const workshop = "https://steamcommunity.com/sharedfiles/filedetails/?id=123";
const report: ModReport = {
  status: "ok", scannedAt: "2026-07-01T12:00:00Z", source: "launcher", current: "9.0.1", previousMatch: false,
  rows: [
    { key: "base", pack: "base.pack", title: "Base", enabled: true, position: 2, movie: false, known: true, url: workshop },
    { key: "map", pack: "map.pack", title: "Map", enabled: true, position: 1, movie: false, known: true, url: "" },
    { key: "text", pack: "text.pack", title: "Translation", enabled: false, position: null, movie: false, known: false, url: "" },
    { key: "movie", pack: "movie.pack", title: "", enabled: null, position: null, movie: true, known: false, url: "" },
  ],
  issues: [
    { kind: "order", severity: "warning", packs: ["map.pack", "base.pack"], evidence: "Base must load first.", url: workshop,
      reason: { zh: "将 Base 排在 Map 前面。", en: "Load Base before Map." } },
    { kind: "disabled", severity: "error", packs: ["text.pack"], evidence: "", url: "javascript:alert()",
      reason: { zh: "请启用翻译。", en: "Enable Translation." } },
    { kind: "unknown", severity: "info", packs: ["movie.pack"], evidence: "", url: "https://example.org",
      reason: { zh: "状态待确认。", en: "Unknown state." } },
  ],
  warnings: [{ zh: "本次未获取完整资料。", en: "Partial coverage." }],
  pairs: { checked: 1, confirmed: 0, unknown: 1 },
};

const read = vi.fn<() => Response>();
const fetcher = vi.fn(async (url: string, _init?: RequestInit) => {
  if (url === scanner) return read();
  return Response.json({ counts: { wiki: 0, guide: 0, mod: 0 }, mods: [] });
});
function open(kind: "mod" | "guide" = "mod") {
  return render(<StrictMode><LanguageProvider><WarhammerSources search={{ kind, query: "" }} /></LanguageProvider></StrictMode>);
}
beforeEach(() => {
  window.localStorage.clear();
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "zh");
  runtime.DATA_MODE = "api";
  vi.stubGlobal("fetch", fetcher);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

it("scans once, keeps local data separate from the catalog, and shows ordered packs, warnings and cited findings", async () => {
  read.mockReturnValueOnce(Response.json(report));
  open();
  const summary = await screen.findByText(/扫描报告/);
  expect(summary.closest("details")?.open).toBe(false);
  expect(summary.textContent).toMatch(/4 个包.*已启用 2.*状态未知 1.*2 项需关注/);
  expect(read).toHaveBeenCalledTimes(1);
  expect(fetcher).toHaveBeenCalledWith(scanner, expect.objectContaining({
    cache: "no-store", mode: "same-origin", credentials: "omit", redirect: "error", referrerPolicy: "no-referrer",
  }));
  for (const [url, init] of fetcher.mock.calls) {
    expect([scanner, "https://catalog.example/api/patch-notes/sources"]).toContain(url);
    expect(init?.body).toBeUndefined();
  }
  fireEvent.click(summary);
  expect(screen.getByText("与上次启动顺序不同")).toBeTruthy();
  expect(screen.getByText("本次未获取完整资料。")).toBeTruthy();
  expect(screen.getByText(/没有作者声明的组合仍无法确认兼容性/)).toBeTruthy();
  const findings = within(screen.getByRole("list", { name: "检查结果与依据" }));
  expect(findings.getByText("前置未启用")).toBeTruthy();
  expect(findings.getByText("将 Base 排在 Map 前面。")).toBeTruthy();
  expect(findings.getByText("Base must load first.")).toBeTruthy();
  expect(findings.getByRole("link").getAttribute("href")).toBe(workshop);
  fireEvent.click(screen.getByText(/安装清单与加载顺序/));
  const packs = screen.getByText("Map").closest("ul")!;
  expect(within(packs).getAllByRole("listitem").slice(0, 2).map((row) => row.textContent)).toMatchObject([
    expect.stringContaining("#1Map"), expect.stringContaining("#2Base"),
  ]);
  expect(within(packs).getByText("Movie 包可能自动加载")).toBeTruthy();
  expect(within(packs).getByText("未启用")).toBeTruthy();
  expect(JSON.stringify(window.localStorage) + window.location.href).not.toContain("base.pack");
});

it("removes obsolete findings on rescan and keeps host errors out of the UI", async () => {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "en");
  read.mockReturnValueOnce(Response.json(report))
    .mockReturnValueOnce(new Response("private scanner path", { status: 503 }))
    .mockReturnValueOnce(Response.json({ status: "no_steam" }))
    .mockReturnValueOnce(Response.json({ status: "not_installed" }));
  open();
  fireEvent.click(await screen.findByText(/Scan report/));
  expect(screen.getByText("Load Base before Map.")).toBeTruthy();
  const again = screen.getByRole("button", { name: "Scan again" });
  fireEvent.click(again);
  expect(await screen.findByText(/Local scan unavailable/)).toBeTruthy();
  expect(screen.queryByText(/private scanner path|base\.pack/)).toBeNull();
  fireEvent.click(again);
  expect(await screen.findByText(/Steam was not found/)).toBeTruthy();
  fireEvent.click(again);
  expect(await screen.findByText(/Warhammer III was not found/)).toBeTruthy();
  expect(read).toHaveBeenCalledTimes(4);
  expect(screen.getByText(/This collection has no entries yet/)).toBeTruthy();
});

it("does not access local mods from guides or in demo mode", async () => {
  const view = open("guide");
  await screen.findByText(/该分类暂无资料/);
  view.unmount();
  runtime.DATA_MODE = "demo";
  open();
  await screen.findByText(/该分类暂无资料/);
  expect(screen.queryByText("本机 Mod 检查")).toBeNull();
  expect(read).not.toHaveBeenCalled();
});
