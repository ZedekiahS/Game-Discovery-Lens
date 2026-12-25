import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { vibeLink } from "../src/lib/vibeSentence";
import { reviewExamples, searchReviews } from "../src/services/reviewSearch";
import { searchByVibe } from "../src/services/vibeSearch";
import type { ReviewSearchResponse, VibeSearchResponse } from "../src/types";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "demo", API_BASE_URL: "http://localhost:8000/api" }));
vi.mock("../src/services/vibeSearch", () => ({ searchByVibe: vi.fn() }));
vi.mock("../src/services/reviewSearch", async (original) => ({ ...await original<object>(), searchReviews: vi.fn() }));

const source = { provider: "Steam", language: "en", games: 500, reviews: 187792, fetchedOn: "2026-12-25" };
const found: ReviewSearchResponse = {
  ready: true, source: { ...source, sentences: 973617 },
  results: [
    { appId: 504230, name: "Celeste", nameZh: "蔚蓝", reviews: 300, mentions: 4,
      quotes: [{ text: "You climb a mountain in the rain.", positive: true }, { text: "Rain again.", positive: false }] },
    { appId: 1, name: "Moss Farm", nameZh: null, reviews: 200, mentions: 1, quotes: [{ text: "It rains on the moss.", positive: true }] },
  ],
};
const unknown: VibeSearchResponse = { reference: null, suggestions: [], direction: null, unrecognized: null, results: [], source };
const sentence = "climbing in the rain with nobody around";
const heading = "What players wrote";
const search = vi.mocked(searchReviews);
const compare = vi.mocked(searchByVibe);

function open(hash: string, language: "en" | "zh" = "en") {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
  window.history.replaceState(null, "", `/?mode=demo${hash}`);
  return render(<App />);
}
const box = () => screen.getByRole("textbox", { name: "Search games" }) as HTMLTextAreaElement;
async function type(text: string) {
  const submit = screen.getByRole("button", { name: /^(Run Search|Searching…)$/ });
  await waitFor(() => expect(submit.hasAttribute("disabled")).toBe(false));
  fireEvent.change(box(), { target: { value: text } });
  fireEvent.click(submit);
}
const cards = async () => within((await screen.findByRole("heading", { name: heading })).closest(".catalog-panel") as HTMLElement).getAllByRole("listitem");

beforeEach(() => {
  window.localStorage.clear();
  search.mockReset().mockResolvedValue(found);
  compare.mockReset().mockResolvedValue(unknown);
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("leads from a catalog search without results to what players wrote", async () => {
  open("#player");
  await type(sentence);
  await screen.findByText("No games match these filters.");
  expect(search).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("link", { name: "Find this in what players wrote" }));
  const [inCatalog, elsewhere] = await cards();
  expect(search).toHaveBeenCalledWith(sentence);
  expect(compare).not.toHaveBeenCalled();
  expect(box().value).toBe(sentence);
  expect(within(inCatalog).getByText("4 close reviews")).toBeTruthy();
  expect(within(inCatalog).getByText("You climb a mountain in the rain.").getAttribute("lang")).toBe("en");
  expect(within(inCatalog).getAllByText("This player does not recommend the game")).toHaveLength(1);
  expect(within(inCatalog).getByRole("button", { name: "Save" })).toBeTruthy();
  expect(within(elsewhere).getByText("1 close review")).toBeTruthy();
  expect(within(elsewhere).getByRole("link", { name: /View on Steam/ }).getAttribute("href")).toBe("https://store.steampowered.com/app/1/");
  expect(screen.getByText(/Searches 973,617 sentences from 187,792 English reviews of 500 games, collected on 2026-12-25/)).toBeTruthy();
});

it("offers the reviews below catalog results, but not for a title that was found", async () => {
  open("#player");
  await type("story rich games");
  await screen.findByRole("heading", { name: "Matching Games" });
  expect(screen.getByRole("link", { name: "Find this in what players wrote" }).getAttribute("href")).toBe(vibeLink("story rich games", true));
  await type("Celeste");
  await screen.findByRole("heading", { name: "Celeste", level: 2 });
  expect(screen.queryByRole("link", { name: "Find this in what players wrote" })).toBeNull();
});

it("keeps searching reviews from there, until a comparison or the catalog is asked for", async () => {
  open(vibeLink(sentence, true));
  await cards();
  await type("a lonely lighthouse");
  await waitFor(() => expect(search).toHaveBeenLastCalledWith("a lonely lighthouse"));
  expect(window.location.hash).toBe(vibeLink("a lonely lighthouse", true).replace(/^#?/, "#"));
  await type("like stardew valley but darker");
  await waitFor(() => expect(compare).toHaveBeenCalledWith("like stardew valley but darker"));
  cleanup();
  open(vibeLink("Celeste", true));
  await cards();
  fireEvent.click(screen.getByRole("button", { name: "Search titles, genres and prices instead" }));
  await screen.findByRole("heading", { name: "Celeste", level: 2 });
  expect(window.location.hash).toBe("#player");
  expect(box().value).toBe("Celeste");
});

it("answers a comparison with an unknown game from the reviews, and says so", async () => {
  open(vibeLink("like moss simulator but darker"));
  await cards();
  const notice = screen.getByRole("alert").textContent;
  expect(notice).toContain("We could not tell which game you mean.");
  expect(notice).toContain("Below are games whose players wrote something close to your whole sentence.");
});

it("keeps the next sentence in reviews after an unknown comparison falls back to them", async () => {
  open(vibeLink("like moss simulator but darker"));
  await cards();
  await type("a lonely lighthouse");
  await waitFor(() => expect(search).toHaveBeenLastCalledWith("a lonely lighthouse"));
  expect(window.location.hash).toBe(vibeLink("a lonely lighthouse", true));
  expect(screen.queryByText(/We could not tell which game/)).toBeNull();
});

it("keeps spelling suggestions when the review fallback fails and retries the same sentence", async () => {
  const question = "like stardw vally but darker";
  const stardew = { appId: 413150, name: "Stardew Valley", nameZh: "星露谷物语", reviews: 400 };
  compare.mockResolvedValue({ ...unknown, direction: { axis: "dark", sign: 1 }, suggestions: [stardew] });
  search.mockRejectedValueOnce(new Error("Reviews unavailable."));
  open(vibeLink(question));
  await screen.findByText("Reviews unavailable.");
  expect(screen.getByRole("link", { name: "Stardew Valley" }).getAttribute("href")).toBe(vibeLink("Like Stardew Valley, but darker"));
  expect(screen.queryByText(/Below are games/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await cards();
  expect(search.mock.calls).toEqual([[question], [question]]);
  expect(screen.queryByText("Reviews unavailable.")).toBeNull();
  expect(screen.getByText(/Below are games/)).toBeTruthy();
});

it("offers the whole sentence when part of a comparison was not understood", async () => {
  const stardew = { appId: 413150, name: "Stardew Valley", nameZh: "星露谷物语", reviews: 400 };
  compare.mockResolvedValue({ ...unknown, reference: stardew, unrecognized: "in space" });
  open(vibeLink("like stardew valley but in space"));
  fireEvent.click(await screen.findByRole("link", { name: "Search player reviews for the whole sentence" }));
  await cards();
  expect(search).toHaveBeenCalledWith("like stardew valley but in space");
});

it("says when nothing is close, and when there is nothing to search yet", async () => {
  search.mockResolvedValueOnce({ ...found, results: [] });
  open(vibeLink(sentence, true));
  expect(await screen.findByText(/No review comes close to this/)).toBeTruthy();
  cleanup();
  search.mockResolvedValueOnce({ ready: false, results: [], source: null });
  open(vibeLink(sentence, true));
  expect(await screen.findByText(/Demo mode has stored answers for these sentences only/)).toBeTruthy();
  expect(screen.getByRole("link", { name: reviewExamples[1].en }).getAttribute("href")).toBe(vibeLink(reviewExamples[1].en, true));
});
