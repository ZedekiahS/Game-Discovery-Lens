import { test, expect, type Page } from '@playwright/test';

const fitsWidth = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

// The browser tests import a four-post fixture, so its versions are not real ones.
test('patch questions are answered with sources and survive refresh and Back', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/?mode=api#player');
  await page.getByRole('button', { name: '中文', exact: true }).click();
  await page.getByRole('link', { name: '版本情报', exact: true }).click();
  await expect(page.locator('.player-navigation a')).toHaveCount(4);
  expect(new Set(await page.locator('.player-navigation a').evaluateAll((links) => links.map((link) => link.getBoundingClientRect().top))).size).toBe(1);

  const box = page.getByRole('textbox', { name: '问版本改动', exact: true });
  await box.fill('扇舞什么时候被削弱的？');
  await box.press('Enter');
  const answer = page.getByRole('heading', { level: 3, name: /扇舞.*v0\.103\.0/ });
  await expect(answer).toBeVisible();
  await expect(page.locator('.patch-track li')).toHaveCount(2);
  await expect(page.locator('.patch-track li.cited .patch-delta')).toContainText('12(15)');
  await expect(page.locator('.patch-track li.cited').getByRole('link', { name: '看公告原文' })).toHaveAttribute('href', 'https://store.steampowered.com/news/app/1/view/4');
  expect(await fitsWidth(page)).toBe(true);

  await box.fill('什么时候加入成就系统的？');
  await page.getByRole('button', { name: '查公告', exact: true }).click();
  await expect(page.getByRole('heading', { level: 3, name: '官方补丁公告里没有找到写明这件事的记录。' })).toBeVisible();
  await page.goBack();
  await expect(answer).toBeVisible();
  await page.reload();
  await expect(answer).toBeVisible();
  await expect(box).toHaveValue('扇舞什么时候被削弱的？');
  await page.getByRole('button', { name: 'English', exact: true }).click();
  await expect(page.getByRole('heading', { level: 3, name: /Fan Dance.*v0\.103\.0/ })).toBeVisible();
  expect(await fitsWidth(page)).toBe(true);
  expect(errors).toEqual([]);
});

test('the home page and the first game lead to the updates page', async ({ page }) => {
  await page.goto('/?mode=demo');
  await page.getByRole('button', { name: 'English', exact: true }).click();
  await page.getByRole('link', { name: /How many times has Hyperbeam changed\?/ }).click();
  await expect(page.getByRole('heading', { level: 3, name: /^Hyperbeam has changed 3 times/ })).toBeVisible();
  await expect(page.locator('.patch-track li')).toHaveCount(3);
  expect(await fitsWidth(page)).toBe(true);

  await page.getByRole('link', { name: 'Discover', exact: true }).click();
  await page.getByRole('button', { name: 'Search games', exact: true }).click();
  const search = page.getByRole('textbox', { name: 'Search games', exact: true });
  await search.fill('Slay the Spire');
  await search.press('Enter');
  await page.getByRole('link', { name: /Updates for the sequel, Slay the Spire 2/ }).click();
  await expect(page.getByRole('link', { name: 'Updates', exact: true })).toHaveAttribute('aria-current', 'page');
});
