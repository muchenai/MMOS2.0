import { expect, test } from '@playwright/test';
import type { components } from '../../../packages/api-client/src/generated/schema';
import { EMPTY_CAPABILITIES } from '../../../apps/web-admin/src/features/projects/permissions';

test.use({ baseURL: process.env.MMOS_PREVIEW_BASE_URL ?? 'http://127.0.0.1:4196' });

test('custom range sends both endpoints and presets remove the picker', async ({ page }) => {
  const queries: string[] = [];
  const unexpectedWrites: string[] = [];
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  // Fulfill every API request locally; no fallback can reach a business backend.
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const url = new URL(route.request().url());
    const method = route.request().method();
    if (method !== 'GET') {
      unexpectedWrites.push(`${method} ${url.pathname}`);
      return route.fulfill({ status: 405, json: { detail: '合成周期测试不允许写入' } });
    }
    const responses: Record<string, unknown> = {
      '/api/v1/iam/session': { authenticated: true, configured: true, user: { id: 1, display_name: '合成周期审阅员', employee_no: 'SYNTH-PERIOD-001', permissions: [] } },
      '/api/v1/approvals/todos/count': { count: 0 },
      '/api/v1/annotation-projects/capabilities': { ...EMPTY_CAPABILITIES, operations: { 'annotation.view_operating_reports': true } },
      '/api/v1/annotation-projects/operations/capabilities': { can_view: true, can_view_cash: false, can_manage_cash: false, scope: 'self', can_submit: false, can_comment: false, can_supervise: false, can_manage_sources: false, is_finance: false, current_week_start: '2026-10-23', current_week_end: '2026-10-29' } satisfies components['schemas']['OperatingCapabilities'],
      '/api/v1/annotation-projects/operations/projects': { total: 0, items: [] },
    };
    if (Object.hasOwn(responses, url.pathname)) return route.fulfill({ json: responses[url.pathname] });
    if (url.pathname === '/api/v1/annotation-projects/operations/dashboard/read') queries.push(url.search);
    // Filter transport is tested independently of chart availability.
    return route.fulfill({ status: 503, json: { detail: '合成测试：未提供图表数据' } });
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
  expect(unexpectedWrites).toEqual([]);
  expect(errors).toEqual([]);
});
