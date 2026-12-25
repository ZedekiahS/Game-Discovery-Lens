import { useMemo, useSyncExternalStore } from "react";

export type WorkspaceView = "player" | "developer";
export type AppPage = WorkspaceView | "library" | "profile" | "vibe";

const navigationGuards = new Set<() => boolean>();
export function registerNavigationGuard(guard: () => boolean) {
  navigationGuards.add(guard);
  return () => { navigationGuards.delete(guard); };
}

export function confirmPageExit() {
  return [...navigationGuards].every((guard) => guard());
}

const pages: Record<string, AppPage> = {
  "#player": "player", "#developer": "developer", "#player/library": "library", "#player/profile": "profile", "#player/vibe": "vibe",
};

// A page can carry a question, as in #player/vibe?q=…, so links, refresh and Back lead to its answer.
function readPage(hash: string) {
  const [path, parameters] = hash.split("?", 2);
  return { page: pages[path] ?? null, question: new URLSearchParams(parameters).get("q")?.trim() ?? "" };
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
