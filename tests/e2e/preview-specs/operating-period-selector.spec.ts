import { expect, test } from '@playwright/test';

test.use({ baseURL: 'http://127.0.0.1:4196' });

test('custom range sends both endpoints and presets remove the picker', async ({ page }) => {
  const queries: string[] = [];
  await page.route('**/api/v1/annotation-projects/operations/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/capabilities')) {
      await route.fulfill({ json: { can_view: true, can_view_cash: false, scope: 'self', can_submit: false, is_finance: false } });
    } else if (url.pathname.endsWith('/projects')) {
      await route.fulfill({ json: { total: 0, items: [] } });
    } else {
      if (url.pathname.endsWith('/summary')) queries.push(url.search);
      // Isolate filter transport from chart data; no real business API is called.
      await route.fulfill({ status: 503, json: { detail: '合成测试：未提供图表数据' } });
    }
  });
  await page.goto('/workbench?tab=dashboard&kind=custom&start=2026-10-01&end=2026-10-29');
  await page.getByPlaceholder('开始日期', { exact: true }).fill('2026-10-03');
  await page.getByPlaceholder('开始日期', { exact: true }).press('Enter');
  await page.getByPlaceholder('结束日期', { exact: true }).fill('2026-10-20');
  await page.getByPlaceholder('结束日期', { exact: true }).press('Enter');
  await page.getByRole('heading', { name: '工作台', exact: true }).click();
  await expect.poll(() => queries.some(query => {
    const params = new URLSearchParams(query);
    return params.get('selected_date') === '2026-10-03' && params.get('custom_end') === '2026-10-20';
  })).toBe(true);
  await page.getByRole('combobox', { name: '经营统计周期' }).click();
  await page.getByText('当周', { exact: true }).last().click();
  await expect(page.getByPlaceholder('开始日期', { exact: true })).toHaveCount(0);
  await expect(page.getByLabel('实际统计范围')).toBeVisible();
  await expect.poll(() => new URLSearchParams(queries.at(-1)).get('kind')).toBe('week');
  expect(new URLSearchParams(queries.at(-1)).has('custom_end')).toBe(false);
});
