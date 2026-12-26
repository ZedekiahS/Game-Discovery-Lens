import { expect, test } from "@playwright/test";
import type { ModReport } from "../src/services/warhammerLocalMods";

test("a long local mod report fits beside the catalog controls and stays out of guide searches", async ({ page }) => {
  const pack = "long_filename_".repeat(10) + ".pack";
  const report: ModReport = {
    status: "ok", scannedAt: "2026-07-01T12:00:00Z", source: "none", current: "9.0.1", previousMatch: null,
    rows: [{ key: "abc", pack, title: "Example", enabled: null, position: null, movie: false, known: false, url: "" }],
    issues: [{ kind: "unknown", severity: "info", packs: [pack], evidence: "", url: "",
      reason: { en: "No evidence.", zh: "暂无依据。" } }],
    warnings: [], pairs: { checked: 0, confirmed: 0, unknown: 0 },
  };
  let scans = 0;
  await page.route("**/__local/warhammer-mods", (route) => {
    scans++;
    return route.fulfill({ json: report });
  });
  await page.route("**/api/games", (route) => route.fulfill({ json: [] }));
  await page.route("**/patch-notes/sources", (route) => route.fulfill({ json: {
    current: "9.0.1", counts: { wiki: 0, guide: 1, mod: 2 }, mods: [],
    sync: { automatic: false, warnings: ["steam-body", "tactics-host"] },
  } }));
  await page.route("**/patch-notes/sources/search", (route) => route.fulfill({ json: { total: 0, results: [] } }));
  await page.goto("/?mode=api#player/patches?appId=1142710&kind=mod");
  await page.getByRole("button", { name: "中文", exact: true }).click();
  await page.getByText(/扫描报告/).click();
  await page.getByText(/安装清单与加载顺序/).click();
  await expect(page.getByText("未收录作者说明")).toBeVisible();
  await expect(page.getByRole("button", { name: "对比 Mod" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("link", { name: "社区攻略", exact: true }).click();
  await expect(page.getByText(/战术站快照/)).toBeVisible();
  await expect(page.getByText(/部分 Steam 指南/)).toBeVisible();
  await expect(page.getByText("本机 Mod 检查")).toHaveCount(0);
  expect(page.url()).not.toContain(pack);
  expect(scans).toBe(1);
});
