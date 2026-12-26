import { useMemo, useSyncExternalStore } from "react";
import { readSourceSearch, type SourceSearch } from "../services/warhammerSources";

export type WorkspaceView = "player" | "developer";
export type AppPage = WorkspaceView | "library" | "profile" | "patches" | "vibe";

const navigationGuards = new Set<() => boolean>();
export function registerNavigationGuard(guard: () => boolean) {
  navigationGuards.add(guard);
  return () => { navigationGuards.delete(guard); };
}

export function confirmPageExit() {
  return [...navigationGuards].every((guard) => guard());
}

const PAGES: Record<string, AppPage> = {
  "#player": "player",
  "#player/vibe": "vibe",
  "#player/patches": "patches",
  "#player/library": "library",
  "#player/profile": "profile",
  "#developer": "developer",
};

/** The page an address opens, and the question it carries, as in #player/vibe?q=...&in=reviews */
export function readPage(hash: string): { page: AppPage | null; question: string; inReviews: boolean; patchAppId?: number; sourceSearch?: SourceSearch } {
  const [path, query = ""] = hash.split(/\?(.*)/s);
  const parameters = new URLSearchParams(query);
  const page = PAGES[path] ?? null;
  const appId = page === "patches" && parameters.has("appId") ? Number(parameters.get("appId")) : undefined;
  return { page, question: (parameters.get("q") ?? "").trim(), inReviews: parameters.get("in") === "reviews",
    ...(appId !== undefined && appId !== 2868840 && { patchAppId: appId,
      sourceSearch: readSourceSearch(parameters) }) };
}

function subscribe(onChange: () => void) {
  let acceptedHash = window.location.hash;
  function navigate() {
    if (window.location.hash === acceptedHash) return;
    if (!confirmPageExit()) {
      window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}${acceptedHash}`);
      return;
    }
    acceptedHash = window.location.hash;
    onChange();
  }
  window.addEventListener("hashchange", navigate);
  window.addEventListener("popstate", navigate);
  return () => {
    window.removeEventListener("hashchange", navigate);
    window.removeEventListener("popstate", navigate);
  };
}

// Native links retain refresh, deep links and browser Back without a routing dependency.
// These public views never assign an account role or change API authorization.
export function usePage() {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  return useMemo(() => readPage(hash), [hash]);
}
