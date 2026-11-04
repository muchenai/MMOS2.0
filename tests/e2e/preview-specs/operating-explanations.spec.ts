import { expect, test } from '@playwright/test';

test.use({ baseURL: 'http://127.0.0.1:4196' });
const period = { start: '2026-10-23', end: '2026-10-29' };
const metric = { value: null, subtotal: '120', complete: false, confirmed: false, issues: [], missing_project_count: 1 };
const totals = { value: metric, cost: metric, profit: metric, margin: metric };
const item = {
  project_id: 149, project_code: 'SAMPLE149', project_name: '合成项目：语音质量评测',
  week_start: period.start, week_end: period.end, report_id: null, report_status: 'UNSUBMITTED',
  calculation_state: 'success', computed_at: null, affected_metrics: ['cost', 'profit', 'margin'],
  can_create: false, can_view_output: true,
  reasons: [{ code: 'unknown:external_person_type', message: '需核对：外部人员类别', count: 1,
    dates: ['2026-10-28'], record_count: 1,
    records: [{ id: 1768, person_name: '合成人员', employee_no: 'SAMPLE002', date: '2026-10-28' }],
    records_note: '', job_id: 47, job_status: 'PARTIAL', can_view_job: true,
    job_errors: [{ code: 'missing_project_name', count: 7 }] }],
};

for (const width of [1440, 390]) {
  test(`explanation links retain scope and show actionable detail at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    let explanationQuery = '';
    await page.route('**/api/v1/annotation-projects/operations/**', async route => {
      const url = new URL(route.request().url());
      const endpoint = url.pathname.split('/').at(-1);
      let json: unknown;
      if (endpoint === 'capabilities') json = { can_view: true, can_view_cash: false, is_finance: true, scope: 'all', can_submit: false };
      else if (endpoint === 'projects') json = { items: [], total: 0 };
      else if (url.pathname.endsWith('/dashboard/read')) json = { summary: { period, totals, quick: {}, project_count: 2, incomplete_project_count: 1, unconfirmed_project_count: 1, unconfirmed_week_count: 1, issues: [], computed_at: null }, periods: { periods: { query_range: period, current_range: null, previous_range: null, is_fallback: false }, metrics: {}, current: null, previous: null }, trend: { points: [], project_ids: [] }, comparison: { items: [], project_ids: [], mode: 'default' }, margin_comparison: { items: [], project_ids: [], mode: 'default' } };
      else if (endpoint === 'explanations') {
        explanationQuery = url.search;
        json = { period, total: 1, offset: 0, limit: 20, matching_project_count: 1, unconfirmed_project_count: 1, unconfirmed_week_count: 1, checked_at: '2026-10-30T03:00:00Z', items: [item] };
      } else json = { items: [], total: 0 };
      await route.fulfill({ json });
    });
    await page.goto('/workbench?tab=dashboard&kind=custom&start=2026-10-23&end=2026-10-29');
    await page.getByRole('button', { name: '周报未提交 1 个项目' }).click();
    await page.getByRole('button', { name: '查看未提交明细' }).click();
    const dialog = page.getByRole('dialog', { name: /周报待确认/ });
    await expect(dialog.getByText(item.project_name)).toBeVisible();
    await expect(dialog.getByText(/合成人员.*SAMPLE002/)).toBeVisible();
    expect(new URLSearchParams(explanationQuery).get('category')).toBe('unconfirmed');
    expect(new URLSearchParams(explanationQuery).get('selected_date')).toBe(period.start);
    expect(new URLSearchParams(explanationQuery).get('custom_end')).toBe(period.end);
    await expect(dialog.getByRole('button', { name: '填写本周周报' })).toHaveCount(0);
    const bounds = await dialog.boundingBox();
    expect(bounds!.width).toBeLessThanOrEqual(width);
    await page.screenshot({ path: `../../scratch/operating-explanations-${width}.png`, animations: 'disabled' });
    await dialog.getByRole('button', { name: '查看周报预览及来源核对' }).click();
    await expect(page).toHaveURL(/\/workbench\/projects\/149\/weeks\/2026-10-23$/);
  });
}
