import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const backend = fileURLToPath(new URL("../backend/", import.meta.url));
const python = join(backend, ".venv", "Scripts", "python.exe");
const automatic = join(backend, ".models", "warhammer-public", "sync-enabled");

function configure(server) {
  if (process.platform === "win32" && !process.env.VITEST && existsSync(automatic)) {
    const refresh = () => promisify(execFile)(python, ["-B", "-X", "utf8", "-m", "app.scripts.refresh_warhammer_tactics"], {
      cwd: backend, windowsHide: true, timeout: 150000,
    }).catch(() =>
      server.config.logger.warn("WH3 tactics sync failed. Keeping the last verified response."));
    refresh();
    const timer = setInterval(refresh, 6 * 3600_000);
    timer.unref();
    server.httpServer?.once("close", () => clearInterval(timer));
  }
}

export default {
  name: "warhammer-host",
  configureServer: configure,
  configurePreviewServer: configure,
};
