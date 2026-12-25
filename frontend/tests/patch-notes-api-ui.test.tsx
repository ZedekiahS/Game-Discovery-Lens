import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import demo from "../src/data/patchNotesDemo.json";
import { LanguageProvider, LANGUAGE_STORAGE_KEY } from "../src/i18n";
import { PatchNotesPage } from "../src/components/PatchNotesPage";

vi.mock("../src/services/runtime", () => ({ DATA_MODE: "api", API_BASE_URL: "http://localhost:8000/api" }));

const [hyperbeam, acrobatics] = demo.answers.map((entry) => entry.answer);
type Reply = { status?: number; body: unknown } | Error;
let replies: Record<string, Reply | Promise<Reply>>;
const calls: { path: string; body: unknown }[] = [];

beforeEach(() => {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "en");
  calls.length = 0;
  replies = { "/patch-notes": { body: demo.status }, "/patch-notes/ask": { body: hyperbeam } };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace("http://localhost:8000/api", "");
    calls.push({ path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const reply = await replies[path];
    if (reply instanceof Error) throw reply;
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200 });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

const page = (question: string) => <LanguageProvider><PatchNotesPage question={question} /></LanguageProvider>;

describe("patch notes with the API", () => {
  it("asks the question in the address and puts new ones there", async () => {
    render(page("Hyperbeam?"));
    expect(await screen.findByRole("heading", { name: /^Hyperbeam has changed 3 times/ })).toBeTruthy();
    expect(calls).toEqual([{ path: "/patch-notes", body: undefined }, { path: "/patch-notes/ask", body: { question: "Hyperbeam?" } }]);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "  When was Acrobatics changed?  " } });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter" });
    expect(window.location.hash).toBe("#player/patches?q=When%20was%20Acrobatics%20changed%3F");
  });

  it("does not show an old answer under a new question", async () => {
    const view = render(page("first"));
    await screen.findByRole("heading", { name: /^Hyperbeam/ });
    let answer: (reply: Reply) => void = () => undefined;
    replies["/patch-notes/ask"] = new Promise<Reply>((resolve) => { answer = resolve; });
    view.rerender(page("second"));
    expect(await screen.findByText("Looking through the patch notes...")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: /^Hyperbeam/ })).toBeNull();
    answer({ body: acrobatics });
    expect(await screen.findByRole("heading", { name: /Acrobatics/ })).toBeTruthy();
  });

  it("explains how to import the notes when there are none", async () => {
    replies["/patch-notes"] = { body: { ...demo.status, patches: 0, changes: 0, first: null, main: null, beta: null, searchMode: null } };
    render(page("Hyperbeam?"));
    expect(await screen.findByText("python -m app.scripts.sync_patch_notes")).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(calls).toHaveLength(1);
  });

  it("offers a retry after a failed question", async () => {
    replies["/patch-notes/ask"] = new Error("offline");
    render(page("Hyperbeam?"));
    expect((await screen.findByRole("alert")).textContent).toContain("Cannot reach the API");
    replies["/patch-notes/ask"] = { body: hyperbeam };
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: /^Hyperbeam/ })).toBeTruthy();
  });

  it("says when search by meaning is off", async () => {
    replies["/patch-notes"] = { body: { ...demo.status, searchMode: "keyword" } };
    render(page(""));
    expect(await screen.findByText(/Search by meaning is off/)).toBeTruthy();
  });

  it("adds a written summary with links to its sources, and does without one", async () => {
    replies["/patch-notes"] = { body: { ...demo.status, summaries: true } };
    replies["/patch-notes/summary"] = { body: { text: "Reworked in v0.111.0.[1]", sources: [hyperbeam.answerId] } };
    const view = render(page("Hyperbeam?"));
    expect(await screen.findByText("AI summary")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Source: v0.111.0" }).getAttribute("href")).toBe(hyperbeam.items.at(-1)!.url);
    replies["/patch-notes/summary"] = { status: 500, body: {} };
    view.rerender(page("Hyperbeam again?"));
    await waitFor(() => expect(calls.filter((call) => call.path === "/patch-notes/summary")).toHaveLength(2));
    expect(await screen.findByRole("heading", { name: /^Hyperbeam/ })).toBeTruthy();
    expect(screen.queryByText("AI summary")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
