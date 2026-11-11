import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, 'utf8'));

test('synthetic administrator reads contract and ordinary PM is denied', async ({ browser }, info) => {
  const admin = await browser.newContext({ storageState: identities.permission_admin.storage });
  const denied = await browser.newContext({ storageState: identities.pm1.storage });
  try {
    const page = await admin.newPage();
    const syncReads: string[] = [];
    page.on('request', request => { if (request.url().includes('/integrations/contract-sources')) syncReads.push(request.url()); });
    await page.goto('/contracts');
    await expect(page.getByRole('button', { name: '合成只读合同' })).toBeVisible();
    expect(syncReads).toHaveLength(0);
    await expect(page.getByRole('heading', { name: '来源与同步' })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('contract-ledger.png'), animations: 'disabled' });
    await page.getByRole('button', { name: '同步管理' }).click();
    const sync = page.getByRole('dialog', { name: '同步管理', exact: true });
    await expect(sync.getByRole('tab', { name: '来源设置' })).toBeVisible();
    await expect(sync.getByRole('button', { name: '编辑调度' }).first()).toBeVisible();
    await expect(sync.getByLabel('租户标识')).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('contract-sync-drawer.png'), animations: 'disabled' });
    await sync.getByRole('button', { name: '新增来源' }).click();
    await expect(page.getByRole('dialog', { name: '新增合同来源' }).getByLabel('租户标识')).toBeVisible();
    await page.getByRole('dialog', { name: '新增合同来源' }).getByRole('button', { name: '关闭' }).click();
    await sync.getByRole('tab', { name: '同步记录' }).click();
    await expect(sync.getByLabel('同步来源')).toBeVisible();
    await sync.getByRole('button', { name: '关闭' }).click();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole('button', { name: '同步管理' }).click();
    await expect(sync.getByRole('tab', { name: '来源设置' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath('contract-sync-mobile.png'), animations: 'disabled' });
    await sync.getByRole('button', { name: '关闭' }).click();
    await page.setViewportSize({ width: 1440, height: 900 });
    const search = page.getByLabel('搜索合同');
    await search.fill('不存在的编号');
    await expect(page.getByRole('button', { name: '合成只读合同' })).toHaveCount(0);
    await search.fill('E2E-001');
    await expect(page.getByRole('button', { name: '合成只读合同' })).toBeVisible();
    await page.getByRole('button', { name: '合成只读合同' }).click();
    await expect(page.getByText('源字段未提供').first()).toBeVisible();
    await expect(page.getByText('来源入口不可用，请联系来源管理员。')).toBeVisible();
    await page.screenshot({ path: info.outputPath('contract-real-backend-detail.png'), animations: 'disabled' });
    const response = await denied.request.get('/api/v1/annotation-projects/contracts');
    expect(response.status()).toBe(403);
    const otherPage = await denied.newPage();
    await otherPage.goto('/contracts');
    await expect(otherPage.getByText('对象不存在或当前账号无权访问')).toBeVisible();
  } finally {
    await admin.close();
    await denied.close();
  }
});
