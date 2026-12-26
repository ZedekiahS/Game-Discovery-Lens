import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const backend = fileURLToPath(new URL("../backend/", import.meta.url));
const python = join(backend, ".venv", "Scripts", "python.exe");
const automatic = join(backend, ".models", "warhammer-public", "sync-enabled");

function run(script, timeout) {
  return promisify(execFile)(python, ["-B", "-X", "utf8", "-m", "app.scripts." + script], {
    cwd: backend, windowsHide: true, timeout, maxBuffer: 2 * 1024 * 1024,
  });
}

export function allowScan({ socket, headers, method, url }) {
  const host = headers.host;
  return method === "GET" && url === "/__local/warhammer-mods"
    && ["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(socket.remoteAddress)
    && /^(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?$/i.test(host)
    && (!headers.origin || headers.origin === "http://" + host || headers.origin === "https://" + host)
    && (!headers["sec-fetch-site"] || headers["sec-fetch-site"] === "same-origin");
}

function configure(server) {
  let scanning;
  server.middlewares.use(async (req, res, next) => {
    if (!req.url?.startsWith("/__local/")) return next();
    res.setHeader("Cache-Control", "no-store");
    res.setHeader("Cross-Origin-Resource-Policy", "same-origin");
    if (!allowScan(req)) {
      res.writeHead(403).end();
      return;
    }
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    try {
      if (process.platform !== "win32" || !existsSync(python)) {
        res.end(JSON.stringify({ status: "unavailable" }));
        return;
      }
      scanning ??= run("scan_warhammer_mods", 50000).finally(() => { scanning = undefined; });
      const { stdout } = await scanning;
      res.end(stdout);
    } catch {
      res.writeHead(503).end(JSON.stringify({ status: "unavailable" }));
    }
  });

  if (process.platform === "win32" && !process.env.VITEST && existsSync(automatic)) {
    const refresh = () => run("refresh_warhammer_tactics", 150000).catch(() =>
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
