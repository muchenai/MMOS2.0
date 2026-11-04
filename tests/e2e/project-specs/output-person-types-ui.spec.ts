import { expect, test, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import type { components } from '../../../packages/api-client/src/generated/schema';

type Schema = components['schemas'];
const endpoint = '/api/v1/annotation-projects/output-person-types';
const entry = '/test/browser/output-person-types.html';
const screenshots = resolve(import.meta.dirname, '../../../scratch/output-person-types-ui');
const initial: Schema['OutputPersonTypeOut'] = { id: 1, code: 'EXTERNAL_1', billing_key: '方案一', name: '合成方案一', aliases: ['方案一', '合成旧名'], enabled: true, notes: '全局共用', version: 3, updated_by_name: '合成配置员', updated_at: '2026-11-04T01:00:00Z' };
const typePreview: Schema['OutputPersonTypePreviewOut'] = {
  id: 'a6aa582e-8bf2-4abd-a666-4ae93fc50c88', project_id: 3, project_name: '合成项目', registry_version: 8,
  total_count: 3, changed_count: 1, conflict_count: 1, unchanged_count: 1, affected_report_count: 2,
  items: [
    { fact_id: 1, person_name: '合成外协甲', work_date: '2026-10-01', source_type: '合成方案一', source_external_type: '', before_kind: 'unknown', after_kind: 'external', type_name: '合成方案一', reason: '', can_apply: true },
    { fact_id: 2, person_name: '合成冲突乙', work_date: '2026-10-02', source_type: '未知分类', source_external_type: '', before_kind: 'unknown', after_kind: 'unknown', type_name: '', reason: 'TYPE_UNRESOLVED', can_apply: false },
  ], items_truncated: true, status: 'PREVIEWED', expires_at: '2099-11-04T01:30:00Z',
};
async function syntheticApi(page: Page, readonly = false) {
  let rows = [structuredClone(initial)], revision = 8;
  const requests: { method: string; path: string; body: Record<string, unknown> }[] = [];
  const unexpected: string[] = [], errors: string[] = [];
  const control = { editStatus: 200, confirmStatus: 200, deny: false };
  page.on('pageerror', error => errors.push(error.message));
  // Every /api request is fulfilled locally. Never continue/fetch a request to a business service.
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const path = new URL(route.request().url()).pathname, method = route.request().method();
    const body = method === 'GET' ? {} : route.request().postDataJSON();
    if (control.deny) return route.fulfill({ status: 403, json: { detail: '合成权限已撤销' } });
    if (method === 'GET' && path === endpoint) {
      const query = new URL(route.request().url()).searchParams, search = query.get('search') ?? '', status = query.get('status');
      const filtered = rows.filter(row => `${row.name} ${row.aliases.join(' ')}`.includes(search) && (!status || row.enabled === (status === 'enabled')));
      return route.fulfill({ json: { items: filtered, total: filtered.length, revision, can_manage: !readonly } });
    }
    if (method === 'GET' && path === `${endpoint}/reclassification-projects`) return route.fulfill({ json: { items: [{ id: 3, name: '合成项目', code: 'SYNTH-3' }], total: 1 } });
    if (method === 'POST' && path === `${endpoint}/reclassifications/preview` && !readonly) {
      requests.push({ path, method, body }); return route.fulfill({ json: { ...typePreview, registry_version: revision } });
    }
    if (method === 'POST' && path.endsWith('/confirm') && !readonly) {
      requests.push({ path, method, body });
      return route.fulfill(control.confirmStatus === 200 ? { json: { id: typePreview.id, status: 'APPLIED', updated_count: 1, conflict_count: 1, affected_report_count: 2 } } : { status: control.confirmStatus, json: { detail: '合成来源已变更' } });
    }
    if ((method === 'PATCH' || method === 'POST') && (path === endpoint || path === `${endpoint}/1`) && !readonly) {
      requests.push({ path, method, body });
      if (control.editStatus !== 200) return route.fulfill({ status: control.editStatus, json: { detail: '合成字典版本冲突' } });
      const row = { ...initial, ...body, id: method === 'POST' ? 2 : 1, code: method === 'POST' ? 'TYPE_NEW' : initial.code, billing_key: method === 'POST' ? 'TYPE_NEW' : initial.billing_key, version: method === 'POST' ? 1 : initial.version + 1 };
      rows = [...rows.filter(item => item.id !== row.id), row]; revision++;
      return route.fulfill({ json: row });
    }
    if (method === 'GET' && path === '/api/v1/annotation-projects/operating-sources/3') return route.fulfill({ json: {
      project_code: 'SYNTH-3', project_name: '合成项目', can_manage: true, approved_quote: null,
      person_types: ['TYPE_NEW'], person_type_options: [{ value: '方案一', label: '合成方案改名', enabled: false }, { value: 'TYPE_NEW', label: '合成新供应商', enabled: true }], pricing_methods: ['计件', '包时'], work_stages: ['TRIAL', 'PRODUCTION'],
      rates: [{ id: 9, project_id: 3, person_type: '方案一', work_stage: 'PRODUCTION', pricing_method: '计件', effective_from: '2026-10-01', unit_rate: '1.25', version: 4 }], monthly_days: [], logical_source_id: 'synthetic', source_version: 1, present_columns: [],
    } satisfies Schema['OperatingSourcesOut'] });
    if (method === 'POST' && path.endsWith('/operating-sources/3/rates')) { requests.push({ path, method, body }); return route.fulfill({ json: { ...body, id: 9, project_id: 3, version: 5 } }); }
    unexpected.push(`${method} ${path}`); return route.fulfill({ status: 405, json: { detail: '未授权的合成接口' } });
  });
  return { requests, unexpected, errors, control };
}
async function capture(page: Page, name: string) {
  await mkdir(screenshots, { recursive: true });
  await page.screenshot({ path: resolve(screenshots, name), fullPage: true, animations: 'disabled' });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
}
async function preview(page: Page) {
  await page.getByRole('button', { name: '重新识别历史产出' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('combobox', { name: '选择项目' }).click();
  await page.locator('.ant-select-item-option-content').filter({ hasText: 'SYNTH-3 · 合成项目' }).click();
  await dialog.getByLabel('开始日期').fill('2026-10-01'); await dialog.getByLabel('开始日期').press('Enter');
  await dialog.getByRole('button', { name: '生成预览' }).click(); await expect(dialog.getByText('合成冲突乙')).toBeVisible();
  return dialog;
}

test('readonly output PM sees the global dictionary and responsive settings without write controls', async ({ page }) => {
  const mock = await syntheticApi(page, true); await page.goto(`${entry}?readonly`);
  await expect(page.getByRole('tab', { name: '产出人员类型' })).toBeVisible();
  await expect(page.getByRole('cell', { name: '合成方案一', exact: true })).toBeVisible();
  await expect(page.getByRole('tab', { name: '自动建群' })).toHaveCount(0); await expect(page.getByRole('button', { name: '新增类型' })).toHaveCount(0);
  await capture(page, 'readonly-desktop.png'); await page.setViewportSize({ width: 390, height: 844 }); await capture(page, 'readonly-mobile.png');
  expect(mock.requests).toEqual([]); expect(mock.unexpected).toEqual([]); expect(mock.errors).toEqual([]);
});
test('create and rename use explicit versions and keep the billing key fixed', async ({ page }) => {
  const mock = await syntheticApi(page); await page.goto(entry);
  await page.getByRole('button', { name: '新增类型' }).click(); let dialog = page.getByRole('dialog');
  await dialog.getByLabel('类型名称', { exact: true }).fill('合成新供应商'); await dialog.getByLabel('别名', { exact: true }).fill('合成供应商旧名'); await dialog.getByLabel('别名', { exact: true }).press('Enter');
  await dialog.getByRole('button', { name: '保存类型' }).click(); await expect(dialog).toHaveCount(0);
  expect(mock.requests[0].body).toMatchObject({ name: '合成新供应商', aliases: ['合成供应商旧名'], registry_version: 8 });
  await page.getByRole('button', { name: '编辑合成方案一' }).click(); dialog = page.getByRole('dialog'); await dialog.getByLabel('类型名称', { exact: true }).fill('合成方案改名');
  await capture(page, 'editor-desktop.png'); await dialog.getByRole('button', { name: '保存类型' }).click(); await expect(dialog).toHaveCount(0);
  expect(mock.requests[1].body).toMatchObject({ name: '合成方案改名', version: 3, registry_version: 9 }); expect(mock.requests[1].body).not.toHaveProperty('billing_key');
  await expect(page.getByRole('cell', { name: 'EXTERNAL_1', exact: true })).toBeVisible();
  await page.getByLabel('搜索类型或别名').fill('合成方案改名'); await expect(page.getByRole('cell', { name: '合成新供应商', exact: true })).toHaveCount(0);
  await capture(page, 'settings-desktop.png'); await page.setViewportSize({ width: 390, height: 844 }); await capture(page, 'settings-mobile.png');
  expect(mock.requests).toHaveLength(2); expect(mock.unexpected).toEqual([]); expect(mock.errors).toEqual([]);
});
test('preview one project and date range then explicitly confirm valid changes with report impact', async ({ page }) => {
  const mock = await syntheticApi(page); await page.goto(entry); const dialog = await preview(page);
  expect(mock.requests).toHaveLength(1); expect(mock.requests[0].body).toEqual({ project_id: 3, date_from: '2026-10-01', date_to: null });
  await expect(dialog.getByText('受影响周报 2', { exact: true })).toBeVisible(); await expect(dialog.getByText('冲突 1', { exact: true })).toBeVisible(); await expect(dialog.getByText('类型未识别')).toBeVisible();
  await expect(dialog.getByRole('button', { name: '确认应用重新识别' })).toBeDisabled(); await capture(page, 'preview-desktop.png');
  await page.setViewportSize({ width: 390, height: 844 });
  const bounds = await dialog.locator('.output-type-preview').evaluate(element => {
    const dialog = element.closest('[role="dialog"]')!.getBoundingClientRect();
    return [...element.children].map(child => { const box = child.getBoundingClientRect(); return { left: box.left >= dialog.left, right: box.right <= dialog.right }; });
  });
  expect(bounds.every(box => box.left && box.right)).toBe(true);
  await capture(page, 'preview-mobile.png'); await dialog.getByRole('checkbox').scrollIntoViewIfNeeded(); await capture(page, 'preview-mobile-confirm.png');
  await dialog.getByRole('checkbox').check(); await dialog.getByRole('button', { name: '确认应用重新识别' }).click();
  await expect(dialog.getByText(/已更新 1 条，保留 1 条冲突/)).toBeVisible();
  expect(mock.requests).toHaveLength(2); expect(mock.requests[1].body.idempotency_key).toMatch(/^[0-9a-f]{32}$/);
  expect(mock.unexpected).toEqual([]); expect(mock.errors).toEqual([]);
});
test('409 retains edit inputs, stale confirmation requires preview again and permission revocation clears details', async ({ page }) => {
  const mock = await syntheticApi(page); mock.control.editStatus = 409; await page.goto(entry);
  await page.getByRole('button', { name: '编辑合成方案一' }).click(); let dialog = page.getByRole('dialog'); await dialog.getByLabel('类型名称', { exact: true }).fill('未丢失的草稿');
  await dialog.getByRole('button', { name: '保存类型' }).click(); await expect(dialog.getByText('合成字典版本冲突')).toBeVisible(); await expect(dialog.getByLabel('类型名称', { exact: true })).toHaveValue('未丢失的草稿');
  await dialog.getByRole('button', { name: '关闭', exact: true }).click(); dialog = await preview(page); mock.control.confirmStatus = 409;
  await dialog.getByRole('checkbox').check(); await dialog.getByRole('button', { name: '确认应用重新识别' }).click(); await expect(dialog.getByText('合成来源已变更')).toBeVisible();
  await expect(dialog.getByText('合成冲突乙')).toHaveCount(0); await expect(dialog.getByRole('button', { name: '确认应用重新识别' })).toHaveCount(0);
  await dialog.getByRole('button', { name: '生成预览' }).click(); await expect(dialog.getByText('合成冲突乙')).toBeVisible(); mock.control.deny = true;
  await dialog.getByRole('checkbox').check(); await dialog.getByRole('button', { name: '确认应用重新识别' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0); await expect(page.getByText('合成冲突乙')).toHaveCount(0); await expect(page.getByText('当前无权访问或记录不存在，已清除页面资料。')).toBeVisible();
  expect(mock.unexpected).toEqual([]); expect(mock.errors).toEqual([]);
});
test('current rate labels retain old billing keys and disabled historical rates stay editable', async ({ page }) => {
  const mock = await syntheticApi(page); await page.goto(`${entry}?pricing`);
  await expect(page.getByRole('cell', { name: '合成方案改名（已停用）', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '修改费率' }).click(); const dialog = page.getByRole('dialog'); await expect(dialog.getByLabel('人员类型', { exact: true })).toBeDisabled();
  await expect(dialog.getByText('合成方案改名（已停用）', { exact: true })).toBeVisible(); await dialog.getByLabel('成本单价（元/件）').fill('1.5'); await dialog.getByRole('button', { name: '保存费率' }).click();
  await expect(dialog).toHaveCount(0); expect(mock.requests[0].body).toMatchObject({ person_type: '方案一', version: 4, unit_rate: '1.5' });
  await page.getByRole('button', { name: '新增费率' }).click(); await page.getByRole('dialog').getByLabel('人员类型', { exact: true }).click();
  await expect(page.locator('.ant-select-item-option-disabled').filter({ hasText: '合成方案改名（已停用）' })).toBeVisible(); await page.locator('.ant-select-item-option-content').filter({ hasText: '合成新供应商' }).click();
  await capture(page, 'pricing-dynamic-types.png'); expect(mock.unexpected).toEqual([]); expect(mock.errors).toEqual([]);
});
