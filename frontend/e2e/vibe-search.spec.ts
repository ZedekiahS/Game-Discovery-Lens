import { test, expect } from '@playwright/test';

test('a comparison typed into the search box is answered, adjusted, refreshed and returned to', async ({ page }) => {
  const asked: string[] = [];
  page.on('request', (request) => {
    if (request.url().endsWith('/vibe-search') && request.method() === 'POST') asked.push(request.postDataJSON().query);
  });
  await page.goto('/?mode=api#player');
  await page.getByRole('button', { name: 'English', exact: true }).click();
  const box = page.getByRole('textbox', { name: 'Search games', exact: true });
  await box.fill('Like Terraria, but darker');
  await box.press('Enter');
  await expect(page.getByRole('heading', { name: 'Like Terraria, but darker' })).toBeVisible();
  const cards = page.locator('.vibe-card');
  await expect(cards).toHaveCount(5);
  await expect(cards.first().locator('blockquote').first()).not.toBeEmpty();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  await page.getByRole('button', { name: 'Harder', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Like Terraria, but harder' })).toBeVisible();
  await expect(box).toHaveValue('Like Terraria, but harder');
  await page.goBack();
  await expect(page.getByRole('heading', { name: 'Like Terraria, but darker' })).toBeVisible();
  expect(asked).toEqual(['Like Terraria, but darker', 'Like Terraria, but harder']);

  await page.reload();
  await expect(page.getByRole('heading', { name: 'Like Terraria, but darker' })).toBeVisible();
  const details = page.getByRole('button', { name: /^Details: / }).first();
  const game = (await details.getAttribute('aria-label'))!.replace('Details: ', '');
  await details.click();
  await expect(page.getByRole('heading', { name: game, exact: true, level: 2 })).toBeInViewport();
  await page.goBack();
  await expect(cards).toHaveCount(5);

  // An ordinary search from here still filters the catalog.
  await box.fill('Celeste');
  await box.press('Enter');
  await expect(page.getByRole('heading', { name: 'Celeste', exact: true, level: 2 })).toBeVisible();
  await expect(box).toHaveValue('Celeste');
});

test('the home page example and a misspelled name both lead to an answer', async ({ page }) => {
  await page.goto('/?mode=api');
  await page.getByRole('button', { name: '中文', exact: true }).click();
  await page.getByRole('link', { name: /像泰拉瑞亚，但更阴暗/ }).click();
  await expect(page.getByRole('heading', { name: '和 Terraria 相近，但更阴暗' })).toBeVisible();
  const box = page.getByRole('textbox', { name: '搜索游戏', exact: true });
  await box.fill('像星露古物语，但更温馨');
  await box.press('Enter');
  await expect(page.getByRole('alert')).toContainText('没认出你说的是哪款游戏');
  await page.getByRole('link', { name: '星露谷物语', exact: true }).click();
  await expect(page.getByRole('button', { name: '更温馨', exact: true })).toHaveAttribute('aria-pressed', 'true');
});
