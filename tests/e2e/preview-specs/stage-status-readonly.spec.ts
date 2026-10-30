import { expect, test } from '@playwright/test';

test.use({ baseURL: 'http://127.0.0.1:4196' });

test('lifecycle is readonly and state history remains in more actions', async ({ page }) => {
  await page.route('**/api/v1/annotation-projects/projects/12/history', route => route.fulfill({
    json: { project_origin: 'NATIVE', application: null, statuses: [], operations: [] },
  }));
  await page.route('**/api/v1/annotation-projects/projects/12', async route => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), can_view_history: true } });
  });
  await page.goto('/projects/12');
  await page.getByRole('tab', { name: '生命周期与风险' }).click();
  await expect(page.getByText('状态维护记录', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '阶段交付', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '最终交付', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: '更多操作' }).click();
  await page.getByRole('menuitem', { name: '状态记录' }).click();
  await expect(page).toHaveURL(/\/projects\/12\/history$/);
  await expect(page.getByText('状态流转', { exact: true })).toBeVisible();
});
