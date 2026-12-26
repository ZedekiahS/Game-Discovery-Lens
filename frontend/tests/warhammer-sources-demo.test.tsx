import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "demo", API_BASE_URL: "http://localhost:8000/api" }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

it("preserves the current source link when opening API mode, with no demo network requests", async () => {
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Unexpected network call"); }));
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "en");
  const hash = "#player/patches?appId=1142710&kind=guide&q=mount";
  window.history.replaceState(null, "", "/?mode=demo" + hash);
  render(<App />);
  expect(screen.getByRole("link", { name: "Open in API mode" }).getAttribute("href")).toBe("?mode=api" + hash);
  fireEvent.click(screen.getByRole("link", { name: "Wiki" }));
  await screen.findByRole("link", { name: "Wiki", current: "page" });
  expect(screen.getByRole("link", { name: "Open in API mode" }).getAttribute("href")).toBe("?mode=api#player/patches?appId=1142710&kind=wiki");
  expect(fetch).not.toHaveBeenCalled();
});
