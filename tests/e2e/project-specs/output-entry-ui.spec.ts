import { expect, test, type Page } from '@playwright/test';
import { outputJobFixture } from '../../../apps/web-admin/src/test/outputFixtures';
import { projectMetricsFixture } from '../../../apps/web-admin/src/test/projectMetricsFixture';

async function syntheticApi(page: Page) {
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  const unexpected: string[] = [];
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  const config = { project_id: 7, version: 3, kind: 'FEISHU', table_url: 'https://tenant.feishu.cn/sheets/book?sheet=s1', file_id: null, file_name: '', sheet_name: '', status: 'CONFIGURED', can_edit: true, field_mapping: {}, present_columns: ['产出量'], missing_columns: [], validated_at: '2026-11-11T01:00:00Z', collection_status: 'NOT_CONNECTED' };
  const project = { project_id: 7, project_code: 'SYNTH-7', project_name: '合成产出项目', can_view_output: true, can_sync: true, can_bypass_backfill: false, source_status: 'CONFIGURED', source_version: 3, logical_source_id: 'source-1', today: '2026-11-11', recent_date_from: '2026-10-28', active_job: null };
  await page.route('**/api/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (!path.startsWith("/api/")) return route.continue();
    if (request.method() === 'PUT' && path.endsWith('/output-config')) {
      writes.push({ path, body: request.postDataJSON() });
      return route.fulfill({ json: { ...config, version: 4 } });
    }
    if (request.method() === 'POST' && path.endsWith('/output-sync-requests')) {
      const body = request.postDataJSON(); writes.push({ path, body });
      return route.fulfill({ json: { ...outputJobFixture, project_id: 7, status: body.date_from < project.recent_date_from ? 'PENDING_APPROVAL' : 'QUEUED' } });
    }
    if (request.method() !== 'GET') { unexpected.push(`${request.method()} ${path}`); return route.abort(); }
    if (path.endsWith('/output-config')) return route.fulfill({ json: config });
    if (path.endsWith('/output-projects/7')) return route.fulfill({ json: project });
    if (path.endsWith('/output-workspace')) return route.fulfill({ json: { count: 1, items: [{ ...project, can_view_source: true, can_edit_source: true, can_sync_permission: true, sync_status: 'NOT_SYNCED', summary: { totals: {} }, incomplete_metrics: [] }], date_from: '2026-11-01', date_to: '2026-11-03', today: project.today, recent_date_from: project.recent_date_from } });
    if (path.endsWith('/output-summary')) return route.fulfill({ json: { totals: {}, basis: 'DETAIL_ONLY' } });
    if (path.endsWith('/output-records') || path.endsWith('/output-jobs') || path.endsWith('/incentive-plans')) return route.fulfill({ json: { count: 0, total: 0, items: [] } });
    if (path.endsWith('/startup')) return route.fulfill({ json: { project_id: 7, project_version: 4, flow_revision: 7, project_status: 'WAITING_START', links: {}, missing_conditions: ['OUTPUT'], can_submit_management: true, can_manage_output: true, can_view_output: true, progression_status: 'COMPLETE', management_document_url: 'https://example.com/manage' } });
    if (path.endsWith('/metrics')) return route.fulfill({ json: { ...projectMetricsFixture, date_from: '2026-11-01', date_to: '2026-11-30', attendance: null } });
    unexpected.push(`${request.method()} ${path}`);
    return route.fulfill({ status: 599, json: { detail: 'Unexpected synthetic request' } });
  });
  return { writes, unexpected, errors };
}

for (const width of [1280, 390]) test(`complete source form matches across four entries (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const api = await syntheticApi(page);
  const labels: string[][] = [];
  for (const entry of ['workspace', 'detail', 'documents', 'trial']) {
    await page.goto(`/test/browser/output-entry.html?entry=${entry}`);
    if (entry === 'detail') await page.getByRole('tab', { name: '来源配置' }).click();
    if (entry !== 'documents') await page.getByRole('button', { name: entry === 'trial' ? '配置产出表' : '修改产出表', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '产出来源配置', exact: true });
    await expect(dialog.getByLabel('飞书产出表格链接')).toBeVisible();
    await dialog.getByRole('tab', { name: '已保存配置' }).click();
    for (const label of ['保存时校验', '已有列', '字段映射', '缺失列']) await expect(dialog.getByText(label, { exact: true })).toBeVisible();
    await dialog.getByRole('tab', { name: '来源设置' }).click();
    await expect(dialog.getByRole('button', { name: '停用来源', exact: true })).toBeVisible();
    labels.push(await dialog.locator('.ant-form-item-label').allTextContents());
    expect((await dialog.boundingBox())!.width).toBeLessThanOrEqual(width);
    await dialog.getByLabel('飞书产出表格链接').fill('https://tenant.feishu.cn/sheets/replaced?sheet=s2');
    await dialog.getByRole('button', { name: '关闭', exact: true }).click();
    await page.getByRole('button', { name: '继续编辑', exact: true }).click();
    await expect(dialog.getByLabel('飞书产出表格链接')).toHaveValue('https://tenant.feishu.cn/sheets/replaced?sheet=s2');
    await dialog.getByRole('button', { name: '保存产出配置', exact: true }).click();
    await expect(dialog).toHaveCount(0);
    expect(api.writes.at(-1)?.body).toMatchObject({ version: 3, table_url: 'https://tenant.feishu.cn/sheets/replaced?sheet=s2' });
  }
  expect(labels.every(value => JSON.stringify(value) === JSON.stringify(labels[0]))).toBe(true);
  expect(api.writes).toHaveLength(4); expect(api.unexpected).toEqual([]); expect(api.errors).toEqual([]);
});

test('three synchronization entries retain context and show one accepted-task message', async ({ page }) => {
  const api = await syntheticApi(page);
  for (const entry of ['workspace', 'detail', 'metrics']) {
    await page.goto(`/test/browser/output-entry.html?entry=${entry}`);
    if (entry === 'detail') {
      await page.getByLabel('产出开始日期', { exact: true }).fill('2026-11-01');
      await page.getByLabel('产出结束日期', { exact: true }).fill('2026-11-12');
    }
    await page.getByRole('button', { name: entry === 'metrics' ? '手动同步产出' : '同步产出', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '同步产出', exact: true });
    await expect(dialog.getByText('SYNTH-7 · 合成产出项目', { exact: true })).toBeVisible();
    await expect(dialog.getByLabel('开始日期', { exact: true })).toHaveValue(entry === 'metrics' ? '2026-10-28' : '2026-11-01');
    await expect(dialog.getByLabel('结束日期', { exact: true })).toHaveValue(entry === 'metrics' ? '2026-11-11' : entry === 'detail' ? '2026-11-12' : '2026-11-03');
    await dialog.getByLabel('结束日期', { exact: true }).fill('2026-11-12');
    await dialog.getByRole('button', { name: '开始同步', exact: true }).click();
    await expect(dialog.getByText('不能选择未来日期', { exact: true })).toBeVisible();
    await dialog.getByLabel('结束日期', { exact: true }).fill('2026-11-03');
    if (entry === 'metrics') await dialog.getByLabel('开始日期', { exact: true }).fill('2026-10-01');
    await dialog.getByRole('button', { name: entry === 'metrics' ? '申请历史补采' : '开始同步', exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText(entry === 'metrics' ? '补采申请已提交，等待审核' : '同步任务已受理，完成后更新统计', { exact: true })).toHaveCount(1);
    expect(api.writes.at(-1)?.body).toMatchObject({ date_from: entry === 'metrics' ? '2026-10-01' : '2026-11-01', date_to: '2026-11-03' });
  }
  expect(api.writes).toHaveLength(3); expect(api.unexpected).toEqual([]); expect(api.errors).toEqual([]);
});
