import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { VibeCard } from "../src/components/VibeCard";
import { LanguageProvider, LANGUAGE_STORAGE_KEY } from "../src/i18n";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "demo", API_BASE_URL: "http://localhost:8000/api" }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

it("links a Warhammer review card to its own notes without treating them as demo data", async () => {
  const address = "#player/patches?appId=1142710";
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Demo mode must not use the network"); }));
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "zh");
  render(<LanguageProvider><ol><VibeCard result={{ appId: 1142710, name: "Total War: WARHAMMER III", nameZh: null, reviews: 2 }}
    details={null} catalog={[]} renderSaveMenu={() => null} onOpenGame={() => {}}>Example</VibeCard></ol></LanguageProvider>);
  expect(screen.getByRole("link", { name: "版本情报" }).getAttribute("href")).toBe(address);
  cleanup();
  window.history.replaceState(null, "", "/?mode=demo" + address + "&q=v6.0.1");
  render(<App />);
  expect(await screen.findByText(/体验模式仅收录了/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "切换到 API 模式" }).getAttribute("href")).toBe("?mode=api" + address + "&q=v6.0.1");
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
});
