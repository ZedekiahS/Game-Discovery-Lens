import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { vibeLink } from "../src/lib/vibeSentence";
import { searchByVibe } from "../src/services/vibeSearch";
import type { VibeResult, VibeSearchResponse } from "../src/types";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "demo", API_BASE_URL: "http://localhost:8000/api" }));
vi.mock("../src/services/vibeSearch", () => ({ searchByVibe: vi.fn() }));

const celeste: VibeResult = {
  appId: 504230, name: "Celeste", nameZh: "蔚蓝", reviews: 300,
  shared: [{ key: "farming", en: "farming", zh: "种田" }],
  share: { side: "more", game: 20, reference: 5 },
  quotes: ["Like Stardew, but the woods want you dead."],
};
const outside: VibeResult = { ...celeste, appId: 1, name: "Moss Farm", nameZh: null, shared: [], quotes: ["You grow moss."] };
const answer: VibeSearchResponse = {
  reference: { appId: 413150, name: "Stardew Valley", nameZh: "星露谷物语", reviews: 400 }, suggestions: [],
  direction: { axis: "dark", sign: 1 }, unrecognized: null, results: [celeste, outside],
  source: { provider: "Steam", language: "en", games: 500, reviews: 190000, fetchedOn: "2026-12-25" },
};
const question = "like stardew valley but darker";
const heading = "Like Stardew Valley, but darker";
const search = vi.mocked(searchByVibe);

function open(hash = vibeLink(question), language: "en" | "zh" = "en") {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
  window.history.replaceState(null, "", `/?mode=demo${hash}`);
  return render(<App />);
}
async function type(text: string) {
  const submit = screen.getByRole("button", { name: /^(Run Search|Searching…)$/ });
  await waitFor(() => expect(submit.hasAttribute("disabled")).toBe(false));
  fireEvent.change(box(), { target: { value: text } });
  fireEvent.click(submit);
}
const box = () => screen.getByRole("textbox", { name: /^(Search games|搜索游戏)$/ }) as HTMLTextAreaElement;
const asked = () => new URLSearchParams(window.location.hash.split("?")[1]).get("q");

beforeEach(() => {
  window.localStorage.clear();
  search.mockReset().mockResolvedValue(answer);
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("answers a link with reasons, and sends games outside the catalog to Steam", async () => {
  open();
  expect(await screen.findByRole("heading", { name: heading })).toBeTruthy();
  expect(search).toHaveBeenCalledWith(question);
  expect(box().value).toBe(question);
  expect(screen.getByRole("link", { name: "Discover" }).getAttribute("aria-current")).toBe("page");
  const [inCatalog, elsewhere] = within(screen.getByRole("heading", { name: heading }).closest(".catalog-panel") as HTMLElement).getAllByRole("listitem");
  expect(within(inCatalog).getByRole("img", { name: "20% of reviews of Celeste talk about a dark mood, against 5% for Stardew Valley" })).toBeTruthy();
  expect(within(inCatalog).getByText("farming")).toBeTruthy();
  expect(within(inCatalog).getByText(celeste.quotes[0]).getAttribute("lang")).toBe("en");
  expect(within(inCatalog).getByRole("button", { name: "Save" })).toBeTruthy();
  expect(within(elsewhere).queryByRole("button")).toBeNull();
  expect(within(elsewhere).getByRole("link", { name: /View on Steam/ }).getAttribute("href")).toBe("https://store.steampowered.com/app/1/");
  expect(within(elsewhere).getByText("Not in our catalog")).toBeTruthy();
});

it("recognizes the sentence in the ordinary search box and leaves other searches alone", async () => {
  open("#player");
  await type("像星露谷，但更阴暗一点");
  await screen.findByRole("heading", { name: heading });
  expect(asked()).toBe("像星露谷，但更阴暗一点");
  await type("Celeste");
  await screen.findByRole("heading", { name: "Matching Games" });
  expect(window.location.hash).toBe("#player");
  expect(box().value).toBe("Celeste");
  expect(screen.getByRole("heading", { name: "Celeste", level: 2 })).toBeTruthy();
  expect(search).toHaveBeenCalledTimes(1);
});

it("changes the direction with one click and keeps the sentence in step", async () => {
  open(undefined, "zh");
  await screen.findByRole("heading", { name: "和 Stardew Valley 相近，但更阴暗" });
  expect(screen.getByRole("button", { name: "更阴暗" }).getAttribute("aria-pressed")).toBe("true");
  search.mockResolvedValue({ ...answer, direction: null });
  fireEvent.click(screen.getByRole("button", { name: "只要相似" }));
  await screen.findByRole("heading", { name: "和 Stardew Valley 相近" });
  expect(search).toHaveBeenLastCalledWith("像星露谷物语");
  expect(box().value).toBe("像星露谷物语");
  search.mockResolvedValue({ ...answer, direction: { axis: "hard", sign: -1 } });
  fireEvent.click(screen.getByRole("button", { name: "更简单" }));
  await screen.findByRole("heading", { name: "和 Stardew Valley 相近，但更简单" });
  expect(asked()).toBe("像星露谷物语，但更简单");
});

it("opens details on Discover, and Back returns to the same results", async () => {
  open();
  fireEvent.click(await screen.findByRole("button", { name: "Details: Celeste" }));
  await screen.findByRole("heading", { name: "Celeste", level: 2 });
  expect(document.activeElement).toBe(screen.getByRole("region", { name: "Game details" }));
  await act(async () => window.history.back());
  expect(await screen.findByRole("heading", { name: heading })).toBeTruthy();
});

it("removes the reference to return to recommendations", async () => {
  open();
  fireEvent.click(await screen.findByRole("button", { name: "Remove Stardew Valley" }));
  await screen.findByRole("heading", { name: "Recommended games" });
  expect(window.location.hash).toBe("#player");
  expect(box().value).toBe("");
});

it("offers close titles when the game is not found, keeping the sentence and the direction", async () => {
  search.mockResolvedValueOnce({ ...answer, reference: null, results: [], unrecognized: "stardew vally", suggestions: [answer.reference!] });
  open(vibeLink("like stardw vally but darker"));
  expect((await screen.findByRole("alert")).textContent).toContain("We could not tell which game you mean.");
  expect(box().value).toBe("like stardw vally but darker");
  expect(screen.getByRole("link", { name: "Stardew Valley" }).getAttribute("href")).toBe(vibeLink("Like Stardew Valley, but darker"));
});

it("says what was not understood, and when nothing is clearly further", async () => {
  search.mockResolvedValueOnce({ ...answer, unrecognized: "with trains", results: [] });
  open();
  expect(await screen.findByText(/“with trains” was not understood, so these results do not take it into account/)).toBeTruthy();
  expect(screen.getByText(/No game here is clearly darker than Stardew Valley/)).toBeTruthy();
  search.mockResolvedValueOnce({ ...answer, direction: null, unrecognized: "sci-fi" });
  await type("like stardew valley but sci-fi");
  expect(await screen.findByText(/You can ask for darker, cozier, harder or easier/)).toBeTruthy();
});

it("retries a failed request with the same words", async () => {
  search.mockRejectedValueOnce(new Error("Cannot reach the API. Check the connection and try again."));
  open();
  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  await screen.findByRole("heading", { name: heading });
  expect(search.mock.calls).toEqual([[question], [question]]);
});

it("ignores a slow answer to an earlier question", async () => {
  let finishFirst!: (value: VibeSearchResponse) => void;
  search.mockImplementationOnce(() => new Promise((resolve) => { finishFirst = resolve; }))
    .mockResolvedValueOnce({ ...answer, direction: null });
  open();
  await type("like stardew valley");
  await screen.findByRole("heading", { name: "Similar to Stardew Valley" });
  await act(async () => finishFirst(answer));
  expect(screen.queryByRole("heading", { name: heading })).toBeNull();
});

it("leads from the home page and a game's details straight to an answer", async () => {
  open("");
  expect(screen.getByRole("link", { name: /Like Terraria, but darker/ }).getAttribute("href")).toBe(vibeLink("Like Terraria, but darker"));
  cleanup();
  open("#player");
  fireEvent.click(await screen.findByRole("button", { name: /^Stardew Valley / }));
  const row = await screen.findByRole("group", { name: "Find games like Stardew Valley" });
  expect(within(row).getAllByRole("link").map((link) => link.textContent)).toEqual(["darker", "cozier", "harder", "easier"]);
  fireEvent.click(within(row).getByRole("link", { name: "cozier" }));
  await waitFor(() => expect(search).toHaveBeenCalledWith("Like Stardew Valley, but cozier"));
});
