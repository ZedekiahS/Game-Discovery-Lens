import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import profiles from "../../docs/examples/knowledge/knowledge-games.json";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";

const runtime = vi.hoisted(() => ({ DATA_MODE: "api", API_BASE_URL: "http://localhost:8000/api" }));
vi.mock("../src/services/runtime", () => runtime);
vi.mock("../../catalog/patch-notes/knowledge-games.json", () => import("../../docs/examples/knowledge/knowledge-games.json"));

const base = "#player/patches?appId=900001";

afterEach(() => {
  cleanup();
  runtime.DATA_MODE = "api";
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

it.each(["zh", "en"] as const)("switches to the documented game and scopes its %s examples to its app ID", async (language) => {
  const game = language === "zh" ? "灯谷" : "Lantern Valley";
  const guides = language === "zh" ? "社区攻略" : "Community guides";
  const { examples } = profiles[0];
  const official = examples.official[0][language];
  const searches: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/games")) return Response.json([]);
    if (url.endsWith("/sources?appId=900001")) return Response.json({ counts: { wiki: 1, guide: 1 } });
    if (url.endsWith("/sources/search")) {
      searches.push(JSON.parse(String(init?.body)));
      return Response.json({ results: [], total: 0 });
    }
    return Response.json({ patches: 1 });
  }));
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
  window.history.replaceState(null, "", "/?mode=api#player/patches");
  render(<App />);
  fireEvent.click(screen.getByRole("link", { name: game }));
  await screen.findByRole("link", { name: game, current: "page" });
  expect(window.location.hash).toBe(base);
  expect(fetch).toHaveBeenCalledWith(runtime.API_BASE_URL + "/patch-notes?appId=900001", expect.anything());
  expect(screen.queryByRole("link", { name: /Mod/ })).toBeNull();
  expect(screen.getByRole("link", { name: official }).getAttribute("href")).toBe(base + "&q=" + encodeURIComponent(official));

  for (const [kind, label] of [["wiki", "Wiki"], ["guide", guides]] as const) {
    const query = examples[kind][0][language];
    fireEvent.click(screen.getByRole("link", { name: label }));
    const example = await screen.findByRole("link", { name: query });
    expect(window.location.hash).toBe(base + "&kind=" + kind);
    fireEvent.click(example);
    await waitFor(() => expect(searches.at(-1)).toEqual({ appId: 900001, kind, query }));
    expect(new URLSearchParams(window.location.hash.split("?")[1]).get("q")).toBe(query);
  }
});

it("preserves the new game's guide query when opening API mode from the demo", () => {
  runtime.DATA_MODE = "demo";
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "en");
  const hash = base + "&kind=guide&q=lamp";
  window.history.replaceState(null, "", "/?mode=demo" + hash);
  render(<App />);
  expect(screen.getByRole("link", { name: "Open in API mode" }).getAttribute("href")).toBe("?mode=api" + hash);
});
