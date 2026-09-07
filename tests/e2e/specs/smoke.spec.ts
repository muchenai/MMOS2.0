import { expect, test } from '@playwright/test';

test('loads the ERP shell', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Enterprise ERP' })).toBeVisible();
});
