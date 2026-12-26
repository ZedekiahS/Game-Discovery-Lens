import { expect, test } from "@playwright/test";

test("a demo guide link opens its own API collection and game switches clear the old query", async ({ page }) => {
  const calls: string[] = [];
  await page.route(/\/api\/patch-notes(?:\/|\?|$)/, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.endsWith("/sources/search")) {
      const { appId, kind, query } = request.postDataJSON();
      calls.push(`${appId}/${kind}/${query}`);
      return route.fulfill({ json: { total: 0, results: [] } });
    }
    calls.push(url.search);
    return route.fulfill({ json: url.pathname.endsWith("/sources")
      ? { current: "1.0", counts: { wiki: 3, guide: 2, mod: 0 }, mods: [] }
      : { patches: 3, summaries: false } });
  });
  const hash = "#player/patches?appId=427520&kind=guide&q=train&body=1";
  await page.goto("/?mode=demo" + hash);
  await page.getByRole("button", { name: "English", exact: true }).click();
  const apiLink = page.getByRole("link", { name: "Open in API mode" });
  await expect(apiLink).toHaveAttribute("href", "?mode=api" + hash);
  expect(calls).toEqual([]);
  await apiLink.click();
  await expect(page.getByText(/No matching entries/)).toBeVisible();
  expect(calls).toContain("?appId=427520");
  expect(calls).toContain("427520/guide/train");
  await expect(page.getByRole("link", { name: "With full text" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("link", { name: "Mod compatibility" })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("link", { name: "Stardew Valley", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Ask about a change" })).toHaveValue("");
  await page.getByRole("link", { name: "Wiki", exact: true }).click();
  await expect(page.getByText(/No matching entries/)).toBeVisible();
  expect(calls).toContain("413150/wiki/");
  await page.getByRole("button", { name: "中文", exact: true }).click();
  await expect(page.getByRole("heading", { name: "星露谷物语 Wiki" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("link", { name: "战锤 3", exact: true }).click();
  await expect(page.getByRole("link", { name: "Mod 兼容性", exact: true })).toBeVisible();
});
