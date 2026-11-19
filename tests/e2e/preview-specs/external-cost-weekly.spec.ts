import { expect, test, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import type { components } from '../../../packages/api-client/src/generated/schema';
import { EMPTY_CAPABILITIES } from '../../../apps/web-admin/src/features/projects/permissions';

type Schema = components['schemas'];
test.use({ baseURL: process.env.MMOS_PREVIEW_BASE_URL ?? 'http://127.0.0.1:4196', viewport: { width: 1440, height: 1000 } });
test.setTimeout(60000);
const screenshots = resolve(import.meta.dirname, '../../../scratch/external-cost-ui');
const trialScreenshots = resolve(import.meta.dirname, '../../../scratch/trial-source-cost-ui');
const sourcePath = '/api/v1/annotation-projects/operating-sources/3';
const weekPath = '/api/v1/annotation-projects/operations/projects/3/weeks/2026-10-23';
const source: Schema['OperatingSourcesOut'] = {
  project_code: 'SYNTH-EXT-003', project_name: '合成项目：外协语音标注', can_manage: true,
  approved_quote: null, person_types: ['兼职', '台湾晶赞'], pricing_methods: ['包时', '计件'],
  work_stages: ['TRIAL', 'PRODUCTION'], rates: [], monthly_days: [], logical_source_id: 'synthetic-external',
  source_version: 1, present_columns: ['日期', '姓名', '人员类型', '工作类型', '出勤工时'],
};
const calculation: Schema['OperatingCalculationDetail'] = {
  status: 'COMPLETE', trial_only: false, cost_only: true, cutoff: '2026-10-29', pricing_method: null,
  source_url: '', latest_sync_id: null, latest_sync_status: 'SUCCEEDED', metrics: [], position_attendance: [],
  rows: [{ source_id: 41, job_id: 7, date: '2026-10-28', employee_no: '', person_name: '合成外协甲',
    source_kind: 'external', position_name: null, work_type: '标注', attendance_hours: '8', settlement_hours: '6',
    effective_quantity: '999', quantity: '8', unit_price: '0', hourly_cost: null, cost_effective_month: null,
    output_quantity: '20', cost_pricing_method: '包时', cost_quantity_field: 'attendance_hours', cost_quantity: '8', cost_quantity_unit: '小时', cost_unit_price: '25', additional_trial_cost: '0',
    external_rate: '25', external_pricing_method: '包时', external_rate_date: '2026-10-01',
    external_person_type: '兼职', external_cost_quantity: '8', external_trial_fee: '0', value: '0', cost: '200', issues: [] }],
  issues: [],
};
const preview: Schema['OperatingUnsubmittedOut'] = {
  id: null, project_id: 3, project_name: source.project_name, project_code: source.project_code, pm_id: 1, pm_name: '合成经理',
  week_start: '2026-10-23', week_end: '2026-10-29', first_submitted_at: null, confirmation_status: 'UNSUBMITTED',
  calculation_status: 'PREVIEW', computed_at: null, baseline_version: 'synthetic-external-cost',
  can_create: false, is_backfill: false, automatic_quantity: '8', output_value: '0', total_cost: '200', profit: '-200',
  profit_margin: null, quantity_unit: '小时', reference_unit: '小时', inclusion_reasons: ['本周有实际产出明细'],
  scope_issues: [], issues: [], warnings: [], metrics: [], lookups: {}, calculation_detail: calculation,
};

test.beforeEach(async () => { await mkdir(screenshots, { recursive: true }); await mkdir(trialScreenshots, { recursive: true }); });

async function capture(page: Page, name: string, directory = screenshots) {
  await page.locator('.ant-table-content').evaluateAll(elements => elements.forEach(element => { element.scrollLeft = 0; }));
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: resolve(directory, name), fullPage: true, animations: 'disabled' });
}

async function syntheticApi(page: Page, options: { sources?: Schema['OperatingSourcesOut']; week?: Schema['OperatingUnsubmittedOut']; allowRateWrite?: boolean } = {}) {
  const parameters = structuredClone(options.sources ?? source);
  const writes: Schema['ExternalRateInput'][] = [];
  const unexpectedWrites: string[] = [];
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  // Every API call is fulfilled locally, including rejected unexpected writes.
  // No request is fetched, continued or sent to a business backend.
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (method !== 'GET') {
      if (method === 'POST' && path === `${sourcePath}/rates` && options.allowRateWrite) {
        const body = route.request().postDataJSON() as Schema['ExternalRateInput'];
        writes.push(body);
        const existing = parameters.rates.find(row => row.person_type === body.person_type && row.work_stage === body.work_stage && row.pricing_method === body.pricing_method && row.effective_from === body.effective_from);
        const saved: Schema['ExternalRateOut'] = { ...body, work_stage: body.work_stage ?? 'PRODUCTION', id: existing?.id ?? parameters.rates.length + 1, project_id: 3, version: (existing?.version ?? 0) + 1 };
        parameters.rates = [...parameters.rates.filter(row => row.id !== saved.id), saved];
        return route.fulfill({ json: saved });
      }
      unexpectedWrites.push(`${method} ${path}`);
      return route.fulfill({ status: 405, json: { detail: '合成预览未授权此写入' } });
    }
    const responses: Record<string, unknown> = {
      '/api/v1/iam/session': { authenticated: true, configured: true, user: { id: 1, display_name: '合成审阅员', employee_no: 'SYNTH-001', permissions: [] } },
      '/api/v1/approvals/todos/count': { count: 0 },
      '/api/v1/annotation-projects/capabilities': { ...EMPTY_CAPABILITIES, operations: { 'annotation.view_operating_reports': true, 'annotation.manage_operating_sources': parameters.can_manage } },
      '/api/v1/annotation-projects/operations/capabilities': { can_view: true, can_submit: true, can_comment: false, can_supervise: false, is_finance: false, can_manage_sources: parameters.can_manage, can_view_cash: false, can_manage_cash: false, scope: 'all', current_week_start: '2026-10-23', current_week_end: '2026-10-29' } satisfies Schema['OperatingCapabilities'],
      [sourcePath]: parameters,
      [weekPath]: options.week ?? preview,
    };
    return route.fulfill({ status: Object.hasOwn(responses, path) ? 200 : 404, json: responses[path] ?? { detail: '未配置的合成接口' } });
  });
  return { writes, unexpectedWrites, errors };
}

test('pre-quote rate form saves trial hourly and production piecework independently through mocked writes', async ({ page }) => {
  const requests = await syntheticApi(page, { allowRateWrite: true });
  await page.goto('/projects/3/pricing');
  await expect(page.getByText('暂无有效的已通过报价')).toBeVisible();
  for (const [stage, label, method, methodLabel, amount] of [
    ['TRIAL', '试标', '包时', '包时（元/小时）', '25'],
    ['PRODUCTION', '生产', '计件', '计件（元/件）', '0.4'],
  ] as const) {
    await page.getByRole('button', { name: '新增费率', exact: true }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('人员类型', { exact: true }).click();
    await page.locator('.ant-select-item-option-content').filter({ hasText: /^兼职$/ }).click();
    await dialog.getByLabel('工作阶段', { exact: true }).click();
    await page.locator('.ant-select-item-option-content').filter({ hasText: label }).click();
    if (stage === 'TRIAL') await expect(dialog.getByText(/不参与当前试标计算/)).toBeVisible();
    await dialog.getByLabel('成本结算方式', { exact: true }).click();
    await page.locator('.ant-select-item-option-content').filter({ hasText: methodLabel }).click();
    await dialog.getByLabel('生效日期', { exact: true }).fill('2026-10-01');
    await dialog.getByLabel('生效日期', { exact: true }).press('Enter');
    await dialog.getByLabel(`成本单价（${method === '计件' ? '元/件' : '元/小时'}）`, { exact: true }).fill(amount);
    await capture(page, `rate-editor-${stage.toLowerCase()}.png`);
    await dialog.getByRole('button', { name: '保存费率', exact: true }).click();
    await expect(dialog).toHaveCount(0);
    expect(requests.writes.at(-1)).toEqual({ person_type: '兼职', work_stage: stage, pricing_method: method, effective_from: '2026-10-01', unit_rate: amount, version: null });
  }
  await expect(page.getByRole('cell', { name: '试标 不参与当前试标计算', exact: true })).toBeVisible();
  await expect(page.getByRole('cell', { name: '生产', exact: true })).toBeVisible();
  await capture(page, 'rate-stages-saved.png');
  await page.getByRole('row').filter({ has: page.getByRole('cell', { name: '试标 不参与当前试标计算', exact: true }) }).getByRole('button', { name: '修改费率' }).click();
  const editor = page.getByRole('dialog');
  await expect(editor.getByLabel('工作阶段', { exact: true })).toBeDisabled();
  await expect(editor.getByLabel('成本结算方式', { exact: true })).toBeDisabled();
  await expect(editor.getByText(/不参与当前试标计算/)).toBeVisible();
  await capture(page, 'trial-retained-rate-editor.png', trialScreenshots);
  await editor.getByLabel('成本单价（元/小时）', { exact: true }).fill('26');
  await editor.getByRole('button', { name: '保存费率' }).click();
  await expect(editor).toHaveCount(0);
  expect(requests.writes.at(-1)).toEqual({ person_type: '兼职', work_stage: 'TRIAL', pricing_method: '包时', effective_from: '2026-10-01', unit_rate: '26', version: 1 });
  expect(requests.unexpectedWrites).toEqual([]);
  expect(requests.errors).toEqual([]);
});

test('trial source amount is the complete row cost with no rate or billing operands', async ({ page }) => {
  const trialRow: Schema['OperatingCalculationRow'] = { ...calculation.rows[0], work_type: ' 试标 ', attendance_hours: null, effective_quantity: null, external_rate: null, external_pricing_method: null, external_rate_date: null, external_cost_quantity: null, external_trial_fee: '83.125', cost_pricing_method: null, cost_quantity_field: 'trial_cost', cost_quantity: '83.125', cost_quantity_unit: '元', cost_unit_price: null, cost: '83.125' };
  const requests = await syntheticApi(page, { week: { ...preview, total_cost: '83.125', profit: '-83.125', calculation_detail: { ...calculation, trial_only: true, rows: [trialRow] } } });
  await page.goto('/workbench/projects/3/weeks/2026-10-23');
  await expect(page.locator('.erp-detail-header[data-sticky-layer="pinned"]')).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
  const costs = page.locator('section').filter({ has: page.getByRole('heading', { name: '成本明细', exact: true }) });
  const row = costs.getByRole('row').filter({ hasText: '合成外协甲' });
  await expect(row.getByText('按来源表试标成本', { exact: true })).toBeVisible();
  await expect(row.getByText('来源表试标成本', { exact: true })).toBeVisible();
  await expect(row.getByText('不适用', { exact: true })).toHaveCount(3);
  await expect(row.getByText('83.13', { exact: true })).toHaveCount(2);
  await expect(row.getByText('本行成本＝试标成本', { exact: true })).toBeVisible();
  await expect(row.getByText(/待配置|缺少费率|无员工编号|岗位未配置/)).toHaveCount(0);
  await row.getByText('83.13', { exact: true }).last().focus();
  await expect(page.getByRole('tooltip')).toContainText('本行成本＝试标成本 83.125 元');
  await page.getByRole('heading', { name: '成本明细', exact: true }).click();
  await capture(page, 'trial-source-cost-desktop.png', trialScreenshots);
  await costs.locator('.ant-table-content').evaluate(element => { element.scrollLeft = element.scrollWidth; });
  await costs.screenshot({ path: resolve(trialScreenshots, 'trial-source-cost-formula-desktop.png'), animations: 'disabled' });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await capture(page, 'trial-source-cost-mobile.png', trialScreenshots);
  await row.getByRole('cell').filter({ hasText: '本行成本＝试标成本' }).scrollIntoViewIfNeeded();
  await costs.screenshot({ path: resolve(trialScreenshots, 'trial-source-cost-formula-mobile.png'), animations: 'disabled' });
  expect(requests.unexpectedWrites).toEqual([]);
  expect(requests.errors).toEqual([]);
});

test('zero trial source money stays zero while invalid money keeps its source issue', async ({ page }) => {
  const trial = { ...calculation.rows[0], work_type: '试标', external_rate: null, external_pricing_method: null, external_rate_date: null, external_cost_quantity: null, cost_pricing_method: null, cost_quantity_field: 'trial_cost', cost_quantity_unit: '元', cost_unit_price: null };
  const issue = { code: 'invalid:trial_cost', message: '试标成本格式无效' };
  const requests = await syntheticApi(page, { week: { ...preview, total_cost: null, profit: null, calculation_detail: { ...calculation, status: 'PARTIAL', trial_only: true, rows: [{ ...trial, external_trial_fee: '0', cost_quantity: '0', cost: '0' }, { ...trial, source_id: 42, person_name: '合成异常试标', external_trial_fee: null, cost_quantity: null, cost: null, issues: [issue] }], issues: [{ ...issue, count: 1, dates: ['2026-10-28'], source_ids: [42], job_id: null }] } } });
  await page.goto('/workbench/projects/3/weeks/2026-10-23');
  const costs = page.locator('section').filter({ has: page.getByRole('heading', { name: '成本明细', exact: true }) });
  const zero = costs.getByRole('row').filter({ hasText: '合成外协甲' });
  const invalid = costs.getByRole('row').filter({ hasText: '合成异常试标' });
  await expect(zero.getByText('0.00', { exact: true })).toHaveCount(2);
  await expect(invalid.getByText('—', { exact: true })).toHaveCount(2);
  await expect(invalid.getByText('试标成本格式无效', { exact: true })).toBeVisible();
  await expect(invalid.getByText('0.00', { exact: true })).toHaveCount(0);
  await capture(page, 'trial-source-cost-invalid.png', trialScreenshots);
  expect(requests.unexpectedWrites).toEqual([]);
  expect(requests.errors).toEqual([]);
});

test('read-only pricing readers retain values with no rate editing controls', async ({ page }) => {
  const requests = await syntheticApi(page, { sources: { ...source, can_manage: false, rates: [{ id: 1, project_id: 3, person_type: '兼职', work_stage: 'TRIAL', pricing_method: '包时', effective_from: '2026-10-01', unit_rate: '25', version: 1 }] } });
  await page.goto('/projects/3/pricing');
  await expect(page.getByRole('cell', { name: '25 元/小时', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '新增费率' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '修改费率' })).toHaveCount(0);
  await capture(page, 'rate-readonly.png');
  expect(requests.unexpectedWrites).toEqual([]);
  expect(requests.errors).toEqual([]);
});

test('unquoted weekly preview shows zero revenue, actual external cost, negative profit and no margin', async ({ page }) => {
  const requests = await syntheticApi(page);
  await page.goto('/workbench/projects/3/weeks/2026-10-23');
  const summary = page.locator('section').filter({ has: page.getByRole('heading', { name: '经营数据预览', exact: true }) });
  await expect(summary.getByText('0.00', { exact: true })).toBeVisible();
  await expect(summary.getByText('200.00', { exact: true })).toBeVisible();
  await expect(summary.getByText('-200.00', { exact: true })).toBeVisible();
  await expect(summary.locator('.ant-descriptions-item').filter({ has: page.getByText('利润率', { exact: true }) })).toContainText('—');
  await expect(summary.getByText('0%', { exact: true })).toHaveCount(0);
  await expect(page.getByText('尚未报价，产值为0；出勤仅作参考，实际成本照常计算。')).toBeVisible();
  const costs = page.locator('section').filter({ has: page.getByRole('heading', { name: '成本明细', exact: true }) });
  for (const label of ['外部人员 · 兼职', '生产 · 标注', '包时', '2026-10-01', '25.00 元/小时', '8 小时']) await expect(costs.getByText(label, { exact: true })).toBeVisible();
  await expect(costs.getByText(/无员工编号|未关联岗位|岗位未配置/)).toHaveCount(0);
  await costs.getByText('200.00', { exact: true }).hover();
  await expect(page.getByRole('tooltip')).toContainText('8 × 25 + 0 = 200 元');
  await page.getByRole('heading', { name: '成本明细', exact: true }).click();
  await capture(page, 'weekly-cost-only-desktop.png');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await capture(page, 'weekly-cost-only-mobile.png');
  expect(requests.unexpectedWrites).toEqual([]);
  expect(requests.errors).toEqual([]);
});

for (const [status, label] of [['NOT_REQUIRED', '本周无需填报'], ['RECONCILIATION_REQUIRED', '来源待核对']] as const) {
  test(`${status} preview never offers an empty weekly submission`, async ({ page }) => {
    const issues = status === 'RECONCILIATION_REQUIRED' ? [{ code: 'incomplete:latest_output_sync', message: '最新产出同步失败，请核对来源' }] : [];
    const requests = await syntheticApi(page, { week: { ...preview, confirmation_status: status, can_create: true, inclusion_reasons: [], issues, calculation_detail: { ...calculation, status: status === 'RECONCILIATION_REQUIRED' ? 'UNAVAILABLE' : 'COMPLETE', latest_sync_status: status === 'RECONCILIATION_REQUIRED' ? 'FAILED' : 'SUCCEEDED', rows: [], issues: issues.map(issue => ({ ...issue, count: 1, source_ids: [], dates: ['2026-10-28'], job_id: null })) } } });
    await page.goto('/workbench/projects/3/weeks/2026-10-23');
    await expect(page.getByText(label, { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: /填写本周周补充|补报该周周报|保存周补充/ })).toHaveCount(0);
    await expect(page.getByRole('heading', { name: '经营数据预览', exact: true })).toHaveCount(0);
    await expect(page.getByText('本项目周尚未提交', { exact: true })).toHaveCount(0);
    await capture(page, `weekly-${status.toLowerCase()}.png`);
    expect(requests.unexpectedWrites).toEqual([]);
    expect(requests.errors).toEqual([]);
  });
}
