import { expect, test } from '@playwright/test';

test('all-history cost panel keeps filters, details and mobile scrolling usable', async ({ page }, info) => {
  const requests: URL[] = [];
  const errors: string[] = [];
  const metric = (value: string | null) => ({ value, complete: value !== null, issues: [], confirmed: true });
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url());
    expect(route.request().method()).toBe('GET');
    expect(url.pathname).toBe('/api/v1/annotation-projects/projects/3/cost-profit');
    requests.push(url);
    const custom = url.searchParams.has('date_from');
    const offset = Number(url.searchParams.get('offset') || 0);
    await route.fulfill({ json: {
      project_id: 3, scope: custom ? 'custom' : 'all',
      date_from: url.searchParams.get('date_from') || '2024-01-01', date_to: url.searchParams.get('date_to') || '2026-10-28',
      totals: { value: metric('100000'), cost: metric('60000'), profit: metric('40000'), margin: metric('0.4') },
      components: { internal_cost: metric('40000'), external_cost: metric('10000'), external_trial_cost: metric('1000'), subsidy: metric('6000'), extra_cost: metric('4000') },
      can_view_details: true, row_count: 51, offset, limit: 50,
      rows: [{ id: offset + 1, work_date: '2026-10-16', employee_no: offset ? 'EMP051' : 'EMP001', person_name: offset ? '末页人员' : '合成员工', position_name: 'AI训练师', source_kind: 'internal', attendance_hours: '8', hourly_cost: '25', cost_month: '2026-09', external_rate: null, amount: '200', trial_cost: '0', source_version: 2, job_id: 4, report_id: 8, week_start: '2026-10-16', issues: [] }],
      missing_week_count: 0, issues: [], computed_at: '2026-10-28T01:00:00Z',
    } });
  });
  await page.goto('/test/browser/project-cost-profit.html');
  await expect(page.getByText('100,000.00', { exact: true })).toBeVisible();
  expect(requests[0].searchParams.has('date_from')).toBe(false);
  await expect(page.getByText(/2024-01-01 至/)).toBeVisible();
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await expect(page.getByRole('columnheader', { name: '员工编号' })).toBeVisible();
    await page.screenshot({ path: info.outputPath(`project-cost-${width}.png`), fullPage: true });
  }
  await page.getByTitle('2', { exact: true }).click();
  await expect(page.getByText('末页人员')).toBeVisible();
  await page.getByText('按月', { exact: true }).click();
  await expect(page.getByLabel('成本统计月份')).toBeVisible();
  await expect.poll(() => requests.at(-1)?.searchParams.get('offset')).toBe('0');
  expect(requests.at(-1)?.searchParams.get('date_from')).toBeTruthy();
  await page.getByText('项目全部期间', { exact: true }).click();
  await expect(page.getByText(/2024-01-01 至/)).toBeVisible();
  expect(requests.at(-1)?.searchParams.has('date_from')).toBe(false);
  await page.getByRole('button', { name: '维护经营参数' }).click();
  await expect(page.getByLabel('跳转目标')).toHaveText('/projects/3/pricing');
  expect(errors).toEqual([]);
});
