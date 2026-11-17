import { expect, test } from '@playwright/test';
import { legacyCapabilities } from '../../../apps/web-admin/src/test/fixtures';
import { fullFinanceAccess } from '../../../apps/web-admin/src/test/financeFixtures';

// Synthetic UI acceptance: every API request is intercepted; no live data is read or written.
test('contract ledger opens synchronization on demand on desktop and mobile', async ({ page }, info) => {
  const fields = fullFinanceAccess('contract');
  const caps = { ...legacyCapabilities, finance_fields: { contract: fields }, contracts: { view: true, configure: true, sync: true, history: true, retry: true, delete: true } };
  const source = { id: 1, company_id: 1, tenant_key: 'synthetic-tenant', app_id: 'synthetic-app', base_id: 'synthetic-base', table_id: 'synthetic-table', view_id: 'synthetic-view', mapping_version: 1, field_mapping: { '合同名称': 'name' }, sync_enabled: false, weekday: null, scheduled_time: null };
  const row = { id: 1, company_id: 1, name: '年度技术服务合同（合成样本）', number: 'DEMO-2026-001', contract_type: '服务合同', party_a: '示例客户公司', party_b: '示例服务公司', status: '履行中', end_date: '2027-11-01', amount: '128000.00', owner: null, field_access: fields };
  const paged = (items: unknown[]) => ({ items, count: items.length, offset: 0, limit: 20 });
  const syncReads: string[] = [];
  const writes: string[] = [];
  let removed = false;
  await page.route('**/api/v1/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === 'POST' && path.endsWith('/contract-sources/1/delete')) { removed = true; writes.push(path); expect(request.postDataJSON()).toEqual({ expected_version: 1, reason: '' }); await route.fulfill({ json: { id: '1', state: 'DELETED' } }); return; }
    if (request.method() !== 'GET') { writes.push(path); await route.fulfill({ status: 405, json: { detail: '合成预览禁止写入' } }); return; }
    if (path.includes('/contract-sources')) syncReads.push(path);
    let data: unknown;
    if (path.endsWith('/iam/session')) data = { authenticated: true, configured: true, user: { id: 1, display_name: '预览用户', employee_no: 'SAMPLE001', permissions: [] } };
    else if (path.endsWith('/annotation-projects/capabilities')) data = caps;
    else if (path.endsWith('/todos/count')) data = { count: 0 };
    else if (path.endsWith('/contracts')) data = paged([row]);
    else if (path.endsWith('/companies')) data = [{ id: 1, name: '示例服务公司' }];
    else if (path.endsWith('/retry-options')) data = paged([]);
    else if (/contract-sources\/1\/history$/.test(path)) data = paged([]);
    else if (path.includes('/contract-sources')) data = paged(removed ? [] : [source]);
    else { await route.fulfill({ status: 404, json: { detail: '未配置的合成接口' } }); return; }
    await route.fulfill({ json: data });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/contracts');
  await expect(page.getByRole('button', { name: row.name })).toBeVisible();
  expect(syncReads).toHaveLength(0);
  await expect(page.getByRole('heading', { name: '来源与同步' })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('contract-ledger.png'), animations: 'disabled' });
  await page.getByRole('button', { name: '同步管理' }).click();
  const sync = page.getByRole('dialog', { name: '同步管理', exact: true });
  await expect(sync.getByRole('button', { name: '手动同步' })).toBeVisible();
  await expect(sync.getByLabel('租户标识')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('contract-sync-drawer.png'), animations: 'disabled' });
  await expect(sync.getByRole('button', { name: '配置同步' })).toHaveCount(0);
  await sync.getByRole('button', { name: '删除配置' }).click();
  const confirmation = page.getByRole('dialog', { name: '删除同步配置' });
  await expect(confirmation.getByText(/合同和附件会保留/)).toBeVisible();
  await confirmation.getByRole('button', { name: /取\s*消/ }).click();
  expect(writes).toHaveLength(0);
  await sync.getByRole('tab', { name: '同步记录' }).click();
  await expect(sync.getByLabel('同步来源')).toHaveCount(0);
  await expect(sync.getByText('暂无同步记录', { exact: true })).toBeVisible();
  await sync.getByRole('button', { name: '关闭' }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '同步管理' }).click();
  await expect(sync.getByRole('tab', { name: '同步设置' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath('contract-sync-mobile.png'), animations: 'disabled' });
  await sync.getByRole('button', { name: '删除配置' }).click();
  await expect(confirmation.getByText(/合同和附件会保留/)).toBeVisible();
  await expect(confirmation).toBeInViewport();
  await page.screenshot({ path: info.outputPath('contract-delete-mobile.png'), animations: 'disabled' });
  await confirmation.getByRole('button', { name: '删除配置', exact: true }).click();
  await expect(confirmation).toHaveCount(0);
  await expect(sync.getByRole('button', { name: '配置同步' })).toBeVisible();
  await sync.getByRole('button', { name: '关闭' }).click();
  await expect(page.getByRole('button', { name: row.name })).toBeVisible();
  expect(writes).toEqual(['/api/v1/integrations/contract-sources/1/delete']);
});
