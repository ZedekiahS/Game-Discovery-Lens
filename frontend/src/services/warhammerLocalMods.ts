import type { Bilingual } from "./patchNotes";
import { DATA_MODE } from "./runtime";

export interface LocalPack {
  key: string;
  pack: string;
  title: string;
  enabled: boolean | null;
  position: number | null;
  movie: boolean;
  known: boolean;
  url: string;
}

export interface LocalIssue {
  kind: "conflict" | "missing" | "disabled" | "order" | "patch" | "outdated" | "duplicate"
    | "overlap" | "dependency" | "compatible" | "unknown";
  severity: "error" | "warning" | "info";
  packs: string[];
  reason: Bilingual;
  evidence: string;
  url: string;
}

export interface ModReport {
  status: "ok";
  scannedAt: string;
  source: "launcher" | "used_mods" | "wh3mm" | "none";
  current: string;
  previousMatch: boolean | null;
  rows: LocalPack[];
  issues: LocalIssue[];
  warnings: Bilingual[];
  pairs: { checked: number; confirmed: number; unknown: number };
}

type ScanResult = ModReport | { status: "no_steam" | "not_installed" | "unavailable" };

export function supportsLocalScan() {
  return DATA_MODE === "api" && ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
}

// The host scanner is served by the local frontend, independently of the public knowledge API.
export async function scanLocalMods(signal: AbortSignal): Promise<ScanResult> {
  // Let a cancelled mount (including StrictMode's first effect) exit before starting a host process.
  await Promise.resolve();
  signal.throwIfAborted();
  const response = await fetch("/__local/warhammer-mods", {
    mode: "same-origin", credentials: "omit", redirect: "error", referrerPolicy: "no-referrer", cache: "no-store",
    signal: AbortSignal.any([signal, AbortSignal.timeout(60_000)]),
  });
  if (!response.ok) throw new Error("Local scan unavailable.");
  return response.json();
}
