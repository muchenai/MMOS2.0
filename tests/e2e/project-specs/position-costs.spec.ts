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
    await expect(page.getByRole('columnheader', { name: '成本级别' })).toBeVisible();
    await expect(page.getByRole('row').filter({ has: page.getByRole('cell', { name: 'L3', exact: true }) })).toHaveCount(1);
    await page.getByRole('button', { name: '历史岗位标准' }).click();
    await expect(page.getByRole('tab', { name: '适用标准' })).toBeVisible();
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
    await page.getByRole('button', { name: '关闭', exact: true }).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByRole('row').filter({ hasText: '合成缺失岗位' })).toContainText('待补齐');
    await expect(page.getByRole('row').filter({ hasText: '合成零值岗位' })).toContainText('0.00');
    await page.getByRole('row').filter({ has: page.getByRole('cell', { name: '合成成本岗位A', exact: true }) }).getByRole('button', { name: '查看变更记录' }).click();
    await expect(page.getByRole('tab', { name: '变更记录' })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByText('导入完成：新增 5 条，未变更 0 条，待补齐 1 条')).toBeHidden();
    await expect(page.getByRole('row').filter({ hasText: '合成成本岗位A' }).first()).toBeVisible();
    await page.screenshot({ path: info.outputPath('position-costs-history.png'), fullPage: true });
    const result = await context.request.get('/api/v1/payroll/position-costs', { params: { month: '2020-08', search: '合成成本岗位A' }, timeout: 10000 });
    expect(result.status()).toBe(200);
    expect((await result.json()).items[0].daily_cost).toBe('182.73');
    await page.getByRole('tab', { name: '适用标准' }).click();
    await expect(page.getByRole('row').filter({ hasText: '合成零值岗位' })).toContainText('0.00');
    await page.screenshot({ path: info.outputPath('position-costs-desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole('button', { name: '批量维护', exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath('position-costs-mobile.png'), fullPage: true });
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole('button', { name: '批量维护' }).click();
    const drawer = page.getByRole('dialog', { name: '批量维护岗位成本' });
    await drawer.getByRole('searchbox', { name: '搜索岗位', exact: true }).fill('合成成本岗位A');
    await drawer.getByRole('checkbox', { name: '选择岗位 合成成本岗位A', exact: true }).check();
    await drawer.getByLabel('月份或季度').fill('2025-10');
    await drawer.getByLabel('月份或季度').press('Tab');
    await drawer.getByRole('radio', { name: '季度', exact: true }).check();
    await drawer.getByLabel('日成本（元/人天）').fill('300');
    await drawer.getByRole('radio', { name: '仅调整所选月份', exact: true }).check();
    await drawer.getByLabel('跳过').check();
    await drawer.getByRole('button', { name: '预览影响' }).click();
    await expect(drawer.getByLabel('影响预览')).toBeVisible();
    await expect(drawer.getByText('2026-01', { exact: true })).toBeVisible();
    const novemberMode = drawer.getByRole('combobox', { name: /2025-11 调整方式$/ });
    await novemberMode.click();
    await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText('从某月起调整', { exact: true }).click();
    await expect(drawer.getByRole('button', { name: '确认保存' })).toHaveCount(0);
    await novemberMode.click();
    await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').getByText('仅调整某个月', { exact: true }).click();
    await drawer.getByRole('button', { name: '重新预览逐月调整' }).click();
    await expect(drawer.getByRole('row').filter({ hasText: '2025-10' }).last()).toContainText('200.00（沿用 2020-09）');
    await drawer.getByText('2026-01', { exact: true }).scrollIntoViewIfNeeded();
    await drawer.screenshot({ path: info.outputPath('position-costs-preview-desktop.png') });
    await page.setViewportSize({ width: 390, height: 844 });
    const scrollableTables = drawer.locator('.ant-table-content');
    await expect.poll(() => scrollableTables.first().evaluate(element => element.scrollWidth > element.clientWidth)).toBe(true);
    await scrollableTables.first().evaluate(element => { element.scrollLeft = element.scrollWidth; });
    await expect.poll(() => scrollableTables.first().evaluate(element => element.scrollLeft)).toBeGreaterThan(0);
    await scrollableTables.last().evaluate(element => { element.scrollLeft = element.scrollWidth; });
    await expect(drawer.getByRole('button', { name: '确认保存' })).toBeVisible();
    await drawer.screenshot({ path: info.outputPath('position-costs-preview-mobile.png') });
    await page.setViewportSize({ width: 1280, height: 800 });
    await drawer.getByRole('button', { name: '确认保存' }).click();
    await expect(drawer.getByText(/已保存，(等待重算|重算中|重算成功|无需重算)/)).toBeVisible();
    const options = await (await context.request.get('/api/v1/payroll/position-costs/options', { params: { search: '合成成本岗位A' } })).json();
    const positionId = options.items.find((item: { position_code: string }) => item.position_code === 'SYNTH-COST-1').id;
    const readCost = async (month: string) => {
      const response = await context.request.get('/api/v1/payroll/position-costs', { params: { month, position_id: positionId } });
      expect(response.status()).toBe(200);
      return (await response.json()).items[0].daily_cost;
    };
    for (const month of ['2025-10', '2025-11', '2025-12']) expect(await readCost(month)).toBe('300.00');
    expect(await readCost('2026-01')).toBe('200.00');
    await drawer.getByRole('button', { name: '关闭' }).click();
    await page.getByRole('button', { name: '批量维护' }).click();
    await drawer.getByRole('searchbox', { name: '搜索岗位', exact: true }).fill('合成成本岗位A');
    await drawer.getByRole('checkbox', { name: '选择岗位 合成成本岗位A', exact: true }).check();
    await drawer.getByLabel('月份或季度').fill('2026-02');
    await drawer.getByLabel('月份或季度').press('Tab');
    await drawer.getByLabel('日成本（元/人天）').fill('400');
    await drawer.getByRole('radio', { name: '从所选月份起持续生效', exact: true }).check();
    await drawer.getByLabel('跳过').check();
    await drawer.getByRole('button', { name: '预览影响' }).click();
    await expect(drawer.getByLabel('影响预览')).toContainText('200.00（沿用 2026-01）');
    await drawer.getByRole('button', { name: '确认保存' }).click();
    await expect(drawer.getByText(/已保存，(等待重算|重算中|重算成功|无需重算)/)).toBeVisible();
    expect(await readCost('2026-03')).toBe('400.00');
    await drawer.getByRole('button', { name: '关闭' }).click();
    await page.getByRole('tab', { name: '月度维护' }).click();
    await page.locator('#cost-month').fill('2026-02'); await page.locator('#cost-month').press('Tab');
    const selectedRow = page.getByRole('row').filter({ has: page.getByRole('cell', { name: '合成成本岗位A', exact: true }) });
    await selectedRow.getByRole('button', { name: '删除', exact: true }).click();
    const deletion = page.getByRole('dialog', { name: '删除选中月份标准' });
    await deletion.getByRole('button', { name: '预览影响' }).click();
    await expect(deletion.getByLabel('影响预览')).toContainText('200.00（沿用 2026-01）');
    await deletion.getByRole('button', { name: '确认删除' }).click();
    await expect(deletion.getByText(/已保存，(等待重算|重算中|重算成功|无需重算)/)).toBeVisible();
    expect(await readCost('2026-03')).toBe('200.00');

  } finally { await context.close().catch(error => { if (!String(error).includes('has been closed')) throw error; }); }
});

test('imports pasted CSV after rejecting a file in the same dialog', async ({ browser }) => {
  const context = await session(browser, 'permission_admin');
  try {
    const page = await context.newPage();
    await page.goto('/position-costs');
    await page.getByRole('button', { name: '历史岗位标准' }).click();
    await page.getByRole('button', { name: '导入历史数据', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '导入历史数据' });
    const picker = dialog.getByLabel('选择 CSV 文件（最大 1 MiB）');
    const preview = dialog.getByRole('button', { name: '预览导入' });
    const confirm = dialog.getByRole('button', { name: '确认导入' });
    await picker.setInputFiles({ name: '误选.txt', mimeType: 'text/plain', buffer: Buffer.from('非 CSV') });
    await expect(dialog.getByText('请选择 CSV 文件', { exact: true })).toBeVisible();
    await expect(preview).toBeDisabled();
    const position = '合成成本岗位A辅助';
    const month = '2019-06';
    await dialog.getByLabel('CSV内容', { exact: true }).fill(`生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n${month},${position},123.44,15.43\n`);
    await expect(picker).toHaveValue('');
    await expect(confirm).toBeDisabled();
    await preview.click();
    await expect(dialog.getByText('共 1 条：新增 1 条，未变更 0 条，待补齐 0 条')).toBeVisible();
    await confirm.click();
    await expect(dialog.getByText('导入回执', { exact: true })).toBeVisible();
    const stored = await context.request.get('/api/v1/payroll/position-costs', { params: { month, search: position } });
    expect(stored.status()).toBe(200);
    expect((await stored.json()).items).toContainEqual(expect.objectContaining({ position_name: position, daily_cost: '123.44' }));
  } finally { await context.close(); }
});

for (const role of ['pm1', 'pmo']) {
  test(`${role} cannot see or read position cost administration`, async ({ browser }) => {
    const context = await session(browser, role);
    try {
      const page = await context.newPage();
      await page.goto('/position-costs');
      await expect(page.getByRole('region', { name: '成本级别', exact: true })).toHaveCount(0);
      await expect(page.getByRole('button', { name: '批量维护', exact: true })).toHaveCount(0);
      expect((await context.request.get('/api/v1/payroll/cost-grade-rates')).status()).toBe(403);
      expect((await context.request.get('/api/v1/payroll/position-costs?mode=history')).status()).toBe(403);
      const capabilities = await (await context.request.get('/api/v1/annotation-projects/capabilities')).json();
      expect(capabilities.manage_position_costs).toBe(false);
    } finally { await context.close(); }
  });
}

test('summary reader only receives current four-field rates', async ({ browser }) => {
  test.skip(process.env.PROJECT_E2E_MODE !== 'GRANULAR', 'Independent summary grant requires granular authorization.');
  const context = await session(browser, 'cost_summary_reader');
  try {
    const page = await context.newPage();
    await page.goto('/position-costs');
    await expect(page.getByRole('columnheader', { name: '成本级别' })).toBeVisible();
    await expect(page.getByRole('button', { name: '历史岗位标准' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '改价', exact: true })).toHaveCount(0);
    await expect(page.getByRole('tab')).toHaveCount(1);
    await expect(page.getByRole('tab', { name: '成本级别', exact: true })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByLabel('适用月份', { exact: true })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '维护区间与标准', exact: true })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '批量维护' })).toHaveCount(0);
    expect((await context.request.get('/api/v1/payroll/position-costs?mode=history')).status()).toBe(403);
    expect((await context.request.get('/api/v1/payroll/cost-grade-rates')).status()).toBe(200);
  } finally { await context.close(); }
});

test('archives raw and edited CSV with private downloads and completed history', async ({ browser }, info) => {
  const context = await session(browser, 'permission_admin');
  const unauthorized = await session(browser, 'pm1');
  try {
    const page = await context.newPage();
    await page.goto('/position-costs');
    await page.getByRole('button', { name: '历史岗位标准' }).click();
    await page.getByRole('button', { name: '导入历史数据', exact: true }).click();
    const content = '生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n2019-07,合成成本岗位A,182.73,22.84\n';
    const original = Buffer.from('\ufeff' + content.replaceAll('\n', '\r\n'), 'utf8');
    const submitted = content.replace('182.73,22.84', '200.00,25.00');
    await page.getByLabel('选择 CSV 文件（最大 1 MiB）').setInputFiles({ name: 'cost-original.csv', mimeType: 'text/csv', buffer: original });
    await expect(page.getByText('已归档原件 cost-original.csv')).toBeVisible();
    await page.getByLabel('CSV内容', { exact: true }).fill(submitted);
    await page.getByRole('button', { name: '预览导入', exact: true }).click();
    await page.getByRole('button', { name: '确认导入', exact: true }).click();
    await expect(page.getByText('导入回执', { exact: true })).toBeVisible();
    for (const [label, expected] of [['原始文件', original], ['提交内容', Buffer.from(submitted, 'utf8')]] as const) {
      await page.getByRole('button', { name: label, exact: true }).click();
      const preview = page.locator('.file-preview-modal');
      const downloadLink = preview.getByRole('link', { name: '下载原文件', exact: true });
      await expect(downloadLink).toBeVisible();
      const received = page.waitForEvent('download');
      await downloadLink.click();
      expect(readFileSync((await (await received).path())!)).toEqual(expected);
      await preview.getByRole('button', { name: '关闭' }).click();
      await expect(preview).toHaveCount(0);
    }
    await page.getByRole('button', { name: '关闭', exact: true }).click();
    await page.getByRole('button', { name: '导入历史数据', exact: true }).click();
    await page.getByRole('tab', { name: '导入记录', exact: true }).click();
    await expect(page.getByRole('cell', { name: 'cost-original.csv', exact: true })).toBeVisible();
    const archivedRow = page.getByRole('row').filter({ has: page.getByRole('cell', { name: 'cost-original.csv', exact: true }) });
    await archivedRow.getByRole('button', { name: '提交内容', exact: true }).click();
    const archivePreview = page.locator('.file-preview-modal');
    const archiveDownload = archivePreview.getByRole('link', { name: '下载原文件', exact: true });
    await expect(archiveDownload).toBeVisible();
    const archivedFile = await archiveDownload.getAttribute('href');
    expect((await unauthorized.request.get(archivedFile!)).status()).toBe(403);
    await archivePreview.getByRole('button', { name: '关闭' }).click();
    await expect(archivePreview).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('cost-import-archives.png'), fullPage: true });
  } finally {
    await unauthorized.close();
    await context.close();
  }
});
