import { test, expect } from '@playwright/test';

// The server matches words here instead of meaning; see backend/tests/serve_e2e.py.
test('a sentence the catalog cannot answer is found in player reviews, refreshed and searched again', async ({ page }) => {
  await page.goto('/?mode=api#player');
  await page.getByRole('button', { name: 'English', exact: true }).click();
  const box = page.getByRole('textbox', { name: 'Search games', exact: true });
  await box.fill('quiet fishing after work');
  await box.press('Enter');
  await expect(page.getByText('No games match these filters.')).toBeVisible();
  await page.getByRole('link', { name: 'Find this in what players wrote' }).click();

  const heading = page.getByRole('heading', { name: 'What players wrote' });
  await expect(heading).toBeVisible();
  const cards = page.locator('.vibe-card');
  await expect(cards).toHaveCount(1);
  await expect(cards.getByRole('heading', { name: 'Stardew Valley' })).toBeVisible();
  await expect(cards.locator('blockquote').first()).toHaveText('Quiet fishing after work is the most relaxing thing here.');
  await expect(cards.getByText('This player does not recommend the game')).toHaveCount(1);
  await expect(box).toHaveValue('quiet fishing after work');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  await page.reload();
  await expect(cards).toHaveCount(1);
  await box.fill('beautiful and terrifying deep ocean');
  await box.press('Enter');
  await expect(cards.getByRole('heading', { name: 'Subnautica' })).toBeVisible();
  await page.goBack();
  await expect(cards.getByRole('heading', { name: 'Stardew Valley' })).toBeVisible();

  await page.getByRole('button', { name: 'Details: Stardew Valley' }).click();
  await expect(page.getByRole('heading', { name: 'Stardew Valley', exact: true, level: 2 })).toBeInViewport();
});
