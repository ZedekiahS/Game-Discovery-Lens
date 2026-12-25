import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { readPage } from "../src/hooks/usePage";
import { askPatchNotes, patchNotesAddress, patchNotesExamples } from "../src/services/patchNotes";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "demo", API_BASE_URL: "http://localhost:8000/api" }));

function open(hash: string, language: "en" | "zh" = "zh") {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
  window.history.replaceState(null, "", `/?mode=demo${hash}`);
  return render(<App />);
}

beforeEach(() => {
  window.localStorage.clear();
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Demo mode must not use the network"); }));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("patch notes address", () => {
  it("carries the question and keeps the other pages unchanged", () => {
    const question = "墨影 +2 & 100% 是 #1？";
    expect(readPage(patchNotesAddress(question))).toEqual({ page: "patches", question, inReviews: false });
    expect(readPage("#player/patches")).toEqual({ page: "patches", question: "", inReviews: false });
    expect(readPage("#player")).toEqual({ page: "player", question: "", inReviews: false });
    expect(readPage("#player/unknown?q=x").page).toBeNull();
  });
});

describe("patch notes in demo mode", () => {
  it.each(patchNotesExamples)("has one stored answer for both languages: $en", async ({ zh, en }) => {
    const answer = await askPatchNotes(zh);
    expect(answer).not.toBeNull();
    expect(await askPatchNotes(en)).toBe(answer);
    for (const change of [...answer!.items, ...answer!.notes, ...answer!.related]) {
      expect(change.url).toMatch(/^https:\/\/store\.steampowered\.com\/news\/app\/2868840\/view\/\d+$/);
    }
  });

  it("opens the answer straight from the home page", async () => {
    open("", "en");
    fireEvent.click(screen.getByRole("link", { name: /How many times has Hyperbeam changed\?/ }));
    expect(await screen.findByRole("heading", { name: /^Hyperbeam has changed 3 times/ })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Updates" }).getAttribute("aria-current")).toBe("page");

    const stops = screen.getAllByRole("listitem").filter((item) => item.closest(".patch-track"));
    expect(stops.map((stop) => stop.querySelector("strong")?.textContent)).toEqual(["v0.105.0", "v0.109.0", "v0.111.0"]);
    expect(stops.map((stop) => stop.classList.contains("cited"))).toEqual([false, false, true]);
    expect(stops[2].querySelector(".patch-delta")?.textContent).toContain("30(38)→changed to24(30)");
    expect(within(stops[2]).getByRole("link", { name: "Read the announcement" }).getAttribute("href")).toContain("store.steampowered.com");
  });

  it("switches language without asking again and keeps the question", async () => {
    open(patchNotesAddress("巨像现在给多少格挡？"));
    expect(await screen.findByRole("heading", { name: "巨像（Colossus）现在的格挡：4(7)。" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByRole("heading", { name: "The current Block of Colossus: 4(7)." })).toBeTruthy();
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("巨像现在给多少格挡？");
  });

  it("goes back to the previous answer with the browser", async () => {
    open(patchNotesAddress(patchNotesExamples[0].zh));
    await screen.findByRole("heading", { name: /改过 3 次/ });
    fireEvent.click(screen.getByRole("link", { name: patchNotesExamples[1].zh }));
    await screen.findByRole("heading", { name: /稀有度改动在 v0\.103\.0/ });
    act(() => window.history.back());
    await screen.findByRole("heading", { name: /改过 3 次/ });
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe(patchNotesExamples[0].zh);
  });

  it("says when the notes hold no answer, and when demo mode does not", async () => {
    open(patchNotesAddress("什么时候出 Switch 版？"));
    expect(await screen.findByRole("heading", { name: "官方补丁公告里没有找到写明这件事的记录。" })).toBeTruthy();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "猎人最近削弱" } });
    fireEvent.click(screen.getByRole("button", { name: "查公告" }));
    expect(await screen.findByRole("heading", { name: "体验模式里没有这个问题的回答。" })).toBeTruthy();
  });

  it("lists the changes of a version by section", async () => {
    open(patchNotesAddress("v0.115.0 有哪些平衡改动？"));
    expect(await screen.findByText("内容与平衡（31）")).toBeTruthy();
    expect(document.querySelectorAll(".patch-sections li")).toHaveLength(31);
    expect(document.querySelector(".patch-track")).toBeNull();
  });

  it("leads from the first game to its sequel's changes, for players only", async () => {
    const search = (view: string) => encodeURIComponent(JSON.stringify({ v: 1, view, query: "slay the spire", selectedId: 17, edited: false,
      intent: { titleQuery: "slay the spire", maxPrice: null, minRating: 0, hasReviews: false, tags: [], excludedTags: [], sortBy: null, sortDirection: "asc", limit: null, offset: 0 } }));
    open(`&search=${search("player")}#player`);
    const link = await screen.findByRole("link", { name: /续作《杀戮尖塔 2》的版本改动/ });
    expect(link.getAttribute("href")).toBe("#player/patches");
    await waitFor(() => expect(link.textContent).toContain("最新 v0.115.0，2026-12-11"));
    cleanup();
    open(`&search=${search("developer")}#developer`);
    await screen.findByRole("heading", { level: 2, name: "Slay the Spire" });
    expect(screen.queryByRole("link", { name: /续作/ })).toBeNull();
  });
});
