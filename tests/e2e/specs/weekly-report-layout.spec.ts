import { expect, test } from '@playwright/test';
import { pearlBlueApi } from '../fixtures/pearl-blue';

const base = '/api/v1/annotation-projects/operations';
const metric = (key: string, label: string, value: string) => ({ key, label, value, subtotal: value, unit: '元', complete: true, known_count: 4, missing_count: 0, issues: [] });
const report = {
  id: 81, project_id: 12, project_code: 'SYNTH-202611040003',
  project_name: '多语种大模型评测与高质量数据交付项目（周报排版验收）',
  pm_id: 7, pm_name: '合成项目经理', week_start: '2026-10-23', week_end: '2026-10-29',
  first_submitted_at: '2026-10-30T06:00:00Z', updated_at: '2026-10-30T07:00:00Z', computed_at: '2026-10-30T07:02:00Z',
  confirmation_status: 'CONFIRMED', calculation_status: 'SUCCEEDED', version: 1, comment_version: 0,
  checked_quantity: null, subsidy: '200', extra_cost: '80', deviation: '本周新增一批复杂样本，质检返工集中在周三。交付时间保持不变。',
  measures: '已统一复杂样本判定标准，并安排交叉复核；每日跟踪返工量与通过率。',
  plan_quantity: '18000', staffing_plan: '保留现有标注人员，增加 1 名质检人员。', remarks: '',
  pmo_comment: '关注新增质检人员到岗时间，下一业务周继续核对成本变化。', can_edit: true, can_comment: true,
  input_version: 1, calculated_version: 1, baseline_version: 'synthetic-layout',
  automatic_quantity: '16000', output_value: '48000', total_cost: '32560', profit: '15440', profit_margin: '0.3216667',
  quantity_unit: '件', reference_unit: '件', issues: [], inclusion_reasons: ['本周有产出'], scope_issues: [], metrics: [],
  lookups: { main_project_name: '多语种模型评测', pricing_method: '计件', unit_price: '3', mentor_pm_name: '合成带教PM' },
  financial_summary: { available: true, accepted_amount: '280000', invoiced_amount: '200000', received_amount: '150000', outstanding_amount: '50000', unallocated_amount: '0', invoice_status: 'PARTIAL', receipt_status: 'PARTIAL' },
  audit: [{ id: 1, created_at: '2026-10-30T06:00:00Z', actor_name: '合成项目经理', action: 'created', version: 1 }],
  calculation_detail: {
    status: 'COMPLETE', pricing_method: '计件', cutoff: '2026-10-29', source_url: null, latest_sync_id: null, latest_sync_status: 'SUCCEEDED', trial_only: false, cost_only: false,
    metrics: [metric('value', '产值', '48000'), metric('cost', '成本', '32560'), metric('profit', '利润', '15440'), metric('margin', '利润率', '0.3216667'), metric('internal_cost', '内部人员成本', '28000'), metric('external_cost', '外部人员成本', '4280')],
    position_attendance: [
      { position_name: 'AI训练与评测专员', person_count: 12, attendance_hours: '480', attendance_days: '60', known_count: 60, missing_count: 0, complete: true, issues: [] },
      { position_name: '质检组长', person_count: 2, attendance_hours: '80', attendance_days: '10', known_count: 10, missing_count: 0, complete: true, issues: [] },
    ], rows: [], issues: [],
  },
};

for (const width of [1440, 390]) {
  test(`weekly detail tabs and comment remain usable at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    const guard = await pearlBlueApi(page);
    let readonly = false;
    await page.route(`**${base}/**`, route => {
      const request = route.request();
      if (request.method() === 'GET' && new URL(request.url()).pathname === `${base}/capabilities`) {
        return route.fulfill({ json: { can_view: true, can_submit: !readonly, can_comment: !readonly, is_finance: false, can_manage_sources: false, can_view_cash: false, can_manage_cash: false, can_supervise: false, scope: 'all', current_week_start: '2026-10-30', current_week_end: '2026-11-05' } });
      }
      if (request.method() === 'GET' && new URL(request.url()).pathname === `${base}/reports/81`) {
        return route.fulfill({ json: { ...report, can_edit: !readonly, can_comment: !readonly } });
      }
      return route.fallback();
    });
    await page.goto('/workbench/reports/81');
    await expect(page.getByRole('heading', { name: report.project_name })).toBeVisible();
    await expect(page.getByRole('tab', { name: '周报概览' })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('heading', { name: '产值明细' })).toHaveCount(0);
    await page.screenshot({ path: test.info().outputPath(`weekly-overview-${width}.png`), fullPage: true, animations: 'disabled' });
    await page.getByRole('button', { name: '编辑批注' }).click();
    await page.getByLabel('PMO批注', { exact: true }).fill('切换页签后仍应保留的草稿');
    await page.getByRole('tab', { name: '计算明细' }).click();
    await expect(page.getByRole('heading', { name: '成本明细' })).toBeVisible();
    await page.getByRole('tab', { name: '财务与记录' }).click();
    await expect(page.getByText('项目累计财务汇总，不限于本周。')).toBeVisible();
    await expect(page.getByText('计算基线', { exact: true })).toHaveCount(0);
    await page.getByRole('tab', { name: '周报概览' }).click();
    await expect(page.getByLabel('PMO批注', { exact: true })).toHaveValue('切换页签后仍应保留的草稿');
    await page.getByRole('button', { name: '取消编辑' }).click();
    readonly = true;
    await page.getByRole('button', { name: /刷\s*新/ }).click();
    await expect(page.getByRole('button', { name: '编辑批注' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '填写周补充' })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}
