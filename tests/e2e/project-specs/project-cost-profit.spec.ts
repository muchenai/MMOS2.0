import { expect, test } from '@playwright/test';

test('shows the known December cost when a functional employee has no price', async ({ page }) => {
  await page.route('**/api/v1/**', async route => {
    if (new URL(route.request().url()).pathname.endsWith('/operations/trend')) {
      return route.fulfill({ json: { points: [] } });
    }
    const unknown = { value: null, complete: false, confirmed: true, issues: [] };
    const partial = { ...unknown, value: '406.44', issues: ['missing:monthly_cost_rate'] };
    await route.fulfill({ json: {
      project_id: 3, scope: 'all', date_from: '2026-12-01', date_to: '2026-12-08',
      totals: { value: unknown, cost: partial, profit: unknown, margin: unknown },
      components: {}, can_view_details: false, rows: [], row_count: 0, pending_cost_label_count: 0,
      missing_week_count: 0, issues: [{ code: 'missing:monthly_cost_rate', message: '取价待核对' }],
      computed_at: '2026-12-08T09:00:00Z',
    } });
  });
  await page.goto('/test/browser/project-cost-profit.html');
  const cost = page.locator('[data-metric="cost"]');
  await expect(cost).toContainText('已算成本（元）');
  await expect(cost).toContainText('406.44');
  await expect(page.getByText('取价待核对', { exact: true })).toBeVisible();
  await expect(page.getByText(/人待补标签/)).toHaveCount(0);
});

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
      daily: [{ day: url.searchParams.get('date_from') || '2024-01-01', value: '100000', cost: '60000', profit: '40000' }],
      date_from: url.searchParams.get('date_from') || '2024-01-01', date_to: url.searchParams.get('date_to') || '2026-10-28',
      totals: { value: metric('100000'), cost: metric('60000'), profit: metric('40000'), margin: metric('0.4') },
      components: { internal_cost: metric('40000'), external_cost: metric('10000'), external_trial_cost: metric('1000'), subsidy: metric('6000'), extra_cost: metric('4000') },
      approved_settlement: { ...metric('0.00'), permitted: true, subtotal: '0.00', record_count: 0, pending_count: 0, undated_count: 0, undated_amount: '0.00', period_complete: true },
      can_view_details: true, row_count: 51, offset, limit: 50,
      rows: Array.from({ length: offset ? 1 : 50 }, (_, index) => ({ id: offset + index + 1, work_date: '2026-10-16', employee_no: offset ? 'EMP051' : 'EMP001', person_name: offset ? '末页人员' : '合成员工', position_name: 'AI训练师', source_kind: 'internal', attendance_hours: '8', hourly_cost: '25', cost_month: '2026-09', external_rate: null, amount: '200', trial_cost: '0', source_version: 2, job_id: 4, report_id: 8, week_start: '2026-10-16', issues: [] })),
      missing_week_count: 0, issues: [], computed_at: '2026-10-28T01:00:00Z',
    } });
  });
  await page.goto('/test/browser/project-cost-profit.html');
  await expect(page.getByText('100,000.00', { exact: true })).toBeVisible();
  await expect(page.getByRole('tab', { name: '财务结算成本' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('region', { name: '项目付款' })).toBeVisible();
  expect(requests[0].searchParams.has('date_from')).toBe(false);
  await expect(page.getByText(/2024-01-01 至/)).toBeVisible();
  await expect(page.getByRole('img', { name: '每日产值、理论成本与利润趋势' })).toBeVisible();
  await page.getByRole('tab', { name: '人员成本明细' }).click();
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const chart = await page.getByRole('region', { name: '每日经营趋势' }).boundingBox();
    const cards = await page.locator('.project-cost-totals').boundingBox();
    expect(chart).toBeTruthy();
    expect(cards).toBeTruthy();
    if (width > 940) expect(chart!.x + chart!.width).toBeLessThanOrEqual(cards!.x + 1);
    else expect(chart!.y + chart!.height).toBeLessThanOrEqual(cards!.y + 1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await expect(page.getByRole('columnheader', { name: '员工编号' })).toBeVisible();
    await page.screenshot({ path: info.outputPath(`project-cost-${width}.png`), fullPage: true });
  }
  await page.getByRole('button', { name: '合成员工' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText('2026-10-16').first()).toBeVisible();
  await page.setViewportSize({ width: 390, height: 510 });
  const pane = dialog.getByRole('region', { name: '逐条成本明细' });
  await expect(pane).toBeVisible();
  await pane.click({ trial: true });
  const bounds = await pane.boundingBox();
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  expect(await pane.evaluate(el => el.scrollWidth > el.clientWidth && el.scrollHeight > el.clientHeight)).toBe(true);
  const x = bounds!.x + bounds!.width * 0.8, y = bounds!.y + 130;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 90, y - 65, { steps: 8 });
  await page.mouse.up();
  expect(await pane.evaluate(el => el.scrollLeft > 50 && el.scrollTop > 40)).toBe(true);
  await page.keyboard.press('Escape');
  await expect(page.getByText('末页人员')).toBeVisible();
  await page.getByText('按月', { exact: true }).click();
  await expect(page.getByLabel('成本统计月份')).toBeVisible();
  await expect.poll(() => requests.at(-1)?.searchParams.has('date_from')).toBe(true);
  expect(requests.at(-1)?.searchParams.get('date_from')).toBeTruthy();
  await page.getByText('项目全部期间', { exact: true }).click();
  await expect(page.getByText(/2024-01-01 至/)).toBeVisible();
  expect(requests.at(-1)?.searchParams.has('date_from')).toBe(false);
  await page.getByRole('button', { name: '维护经营参数' }).click();
  await expect(page.getByLabel('跳转目标')).toHaveText('/projects/3/pricing');
  expect(errors).toEqual([]);
});

test('opens daily value for a person across the selected weeks', async ({ page }) => {
  const metric = { complete: true, confirmed: true, value: '40', issues: [] };
  const source = { employee_no: 'E001', source_kind: 'internal', person_name: '陈宁', work_type: '标注' };
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/cost-profit')) return route.fulfill({ json: {
      project_id: 3, scope: 'custom', date_from: '2026-11-19', date_to: '2026-11-20', computed_at: '2026-11-20T09:00:00Z',
      daily: [], totals: { value: metric, cost: metric, profit: metric, margin: metric }, components: {}, can_view_details: true,
      rows: [{ ...source, id: 51, work_date: '2026-11-19', amount: '10.25', issues: [] }], row_count: 1, offset: 0, limit: 50, missing_week_count: 0, issues: [],
    } });
    if (url.pathname.endsWith('/reports')) return route.fulfill({ json: { items: [], total: 0 } });
    const first = url.pathname.endsWith('/weeks/2026-11-13');
    expect(first || url.pathname.endsWith('/weeks/2026-11-20')).toBe(true);
    await route.fulfill({ json: { calculation_detail: { pricing_method: '计件', rows: [
      { ...source, source_id: first ? 51 : 61, date: first ? '2026-11-19' : '2026-11-20', value: first ? '12.85' : '27.15', unit_price: '5', quantity: '6' },
    ] } } });
  });
  await page.goto('/test/browser/project-cost-profit.html');
  await page.getByRole('tab', { name: '人员产值明细' }).click();
  const person = page.getByRole('row').filter({ has: page.getByRole('button', { name: '陈宁' }) });
  await expect(person.getByText('40.00')).toBeVisible();
  await person.click();
  const dialog = page.getByRole('dialog', { name: '陈宁 · 每日产值' });
  await expect(dialog.getByText('12.85')).toBeVisible();
  await expect(dialog.getByText('27.15')).toBeVisible();
  await expect(dialog.getByRole('cell', { name: '2026-11-20' })).toBeVisible();
  await expect(dialog.getByText('5.000').first()).toBeVisible();
  await dialog.getByRole('tab', { name: '产值与成本对比' }).click();
  await expect(dialog.getByRole('img', { name: '个人每日产值与成本' })).toBeVisible();
  await expect(dialog.getByRole('img', { name: '个人每日利润趋势' })).toBeVisible();
  await dialog.getByRole('tab', { name: '产值明细' }).click();
  await expect(dialog.getByText('12.85')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.getByRole('tab', { name: '人员成本明细' }).click();
  await page.getByRole('region', { name: '人员成本明细' }).getByRole('button', { name: '陈宁' }).click();
  const costs = page.getByRole('dialog', { name: '陈宁 · 每日成本' });
  await costs.getByRole('tab', { name: '产值与成本对比' }).click();
  await expect(costs.getByRole('img', { name: '个人每日产值与成本' })).toBeVisible();
  await expect(costs.getByRole('img', { name: '个人每日利润趋势' })).toBeVisible();
});
