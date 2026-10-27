import { readFileSync } from 'node:fs';
import { expect, test, type Browser } from '@playwright/test';

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, 'utf8'));

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1' ? route.continue() : route.abort());
  return context;
}

test('administrator imports cost history, preserves precise prices and appends versions', async ({ browser }, info) => {
  test.setTimeout(90000);
  const context = await session(browser, 'permission_admin');
  try {
    const page = await context.newPage();
    await page.goto('/position-costs');
    await expect(page.getByRole('heading', { name: '岗位成本', exact: true })).toBeVisible();
    await page.getByRole('button', { name: '导入历史数据', exact: true }).click();
    const input = page.getByLabel('CSV内容', { exact: true });
    const content = '生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n2020-07,合成成本岗位A,182.73,22.84\n2020-09,合成成本岗位A,200,25.00\n2020-09,合成缺失岗位,,0.00\n2020-09,合成零值岗位,0,0.00\n2020-09,合成成本岗位A辅助,8,1.00\n';
    await input.fill(content);
    const confirm = page.getByRole('button', { name: '确认导入', exact: true });
    await expect(confirm).toBeDisabled();
    await page.getByRole('button', { name: '预览导入', exact: true }).click();
    await expect(confirm).toBeEnabled();
    await input.fill(content + '\n');
    await expect(confirm).toBeDisabled();
    await page.getByRole('button', { name: '预览导入', exact: true }).click();
    await expect(page.getByText('共 5 条：新增 5 条，未变更 0 条，待补齐 1 条')).toBeVisible();
    await confirm.click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByRole('row').filter({ hasText: '合成缺失岗位' })).toContainText('待补齐');
    await expect(page.getByRole('row').filter({ hasText: '合成零值岗位' })).toContainText('0.00');
    await page.getByRole('row').filter({ has: page.getByRole('cell', { name: '合成成本岗位A', exact: true }) }).getByRole('button', { name: '查看历史' }).click();
    await expect(page.getByRole('cell', { name: '合成成本岗位A', exact: true })).toHaveCount(2);
    await expect(page.getByRole('cell', { name: '合成成本岗位A辅助', exact: true })).toHaveCount(0);
    await expect(page.getByRole('cell', { name: '182.73', exact: true })).toBeVisible();
    await page.getByText('22.84', { exact: true }).hover();
    await expect(page.getByRole('tooltip')).toContainText('22.84125');

    await page.getByRole('button', { name: '新增版本', exact: true }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('岗位名称', { exact: true }).fill('合成成本岗位A');
    await dialog.getByLabel('生效月份', { exact: true }).fill('2020-09');
    await dialog.getByLabel('生效月份', { exact: true }).press('Tab');
    await dialog.getByLabel('日成本', { exact: true }).fill('300');
    await dialog.getByRole('button', { name: '保存版本', exact: true }).click();
    await expect(dialog.getByRole('alert')).toContainText('已有同岗位同月份的不同成本');
    await expect(dialog.getByLabel('日成本', { exact: true })).toHaveValue('300');
    await dialog.getByLabel('生效月份', { exact: true }).fill('2020-10');
    await dialog.getByLabel('生效月份', { exact: true }).press('Tab');
    await dialog.getByRole('button', { name: '保存版本', exact: true }).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByRole('cell', { name: '合成成本岗位A', exact: true })).toHaveCount(3);
    const result = await context.request.get('/api/v1/payroll/position-costs', { params: { month: '2020-08', search: '合成成本岗位A' }, timeout: 10000 });
    expect(result.status()).toBe(200);
    expect((await result.json()).items[0].daily_cost).toBe('182.73');
    await page.screenshot({ path: info.outputPath('position-costs-desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole('button', { name: '新增版本', exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath('position-costs-mobile.png'), fullPage: true });
  } finally { await context.close().catch(error => { if (!String(error).includes('has been closed')) throw error; }); }
});

for (const role of ['pm1', 'pmo']) {
  test(`${role} cannot see or read position cost administration`, async ({ browser }) => {
    const context = await session(browser, role);
    try {
      const page = await context.newPage();
      await page.goto('/position-costs');
      await expect(page.getByRole('heading', { name: '岗位成本', exact: true })).toHaveCount(0);
      await expect(page.getByRole('button', { name: '新增版本', exact: true })).toHaveCount(0);
      expect((await context.request.get('/api/v1/payroll/position-costs?mode=history')).status()).toBe(403);
      const capabilities = await (await context.request.get('/api/v1/annotation-projects/capabilities')).json();
      expect(capabilities.manage_position_costs).toBe(false);
    } finally { await context.close(); }
  });
}
