import { expect, test } from '@playwright/test';

test('creates a location, sends explicit state and shows version conflict without losing input', async ({ page }, info) => {
  const rows: Record<string, unknown>[] = [];
  const writes: Record<string, unknown>[] = [];
  const updates: Record<string, unknown>[] = [];
  await page.route('**/api/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (path === '/api/v1/organization/work-locations' && request.method() === 'GET') return route.fulfill({ json: { items: rows, business_day: '2026-11-09' } });
    if (path === '/api/v1/organization/work-locations' && request.method() === 'POST') {
      const body = request.postDataJSON(); writes.push(body);
      const row = { ...body, id: 1, code: 'LOC-BROWSER-1', version: 1, selectable: true, source_code: '', source_changed_location: '' };
      rows.push(row);
      return route.fulfill({ json: row });
    }
    if (path === '/api/v1/organization/work-locations/1' && request.method() === 'PUT') {
      updates.push(request.postDataJSON());
      if (updates.length === 1) {
        rows[0] = { ...rows[0], name: '其他人已更新', version: 2 };
        return route.fulfill({ status: 409, json: { detail: '地点已更新，请重新加载后编辑' } });
      }
      rows[0] = { ...rows[0], ...request.postDataJSON(), version: 3 };
      return route.fulfill({ json: rows[0] });
    }
    return route.fulfill({ status: 500, json: { detail: 'Unexpected API blocked' } });
  });
  await page.goto('/test/browser/work-locations.html');
  await page.getByRole('button', { name: '新增地点' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('textbox', { name: '工作地点名称' }).fill('浏览器合成地点');
  await dialog.getByRole('combobox', { name: '状态', exact: true }).click();
  await page.locator('.ant-select-dropdown:visible').getByText('在用', { exact: true }).click();
  await dialog.getByRole('combobox', { name: '有效性模式' }).click();
  await page.locator('.ant-select-dropdown:visible').getByText('永久启用', { exact: true }).click();
  await dialog.getByRole('button', { name: /^保\s*存$/ }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('cell', { name: '浏览器合成地点', exact: true })).toBeVisible();
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({ status: 'IN_USE', validity_mode: 'ALWAYS_ENABLED', valid_from: null, valid_until: null });
  expect(writes[0].idempotency_key).toBeTruthy();
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.screenshot({ path: info.outputPath(`work-locations-${width}.png`), fullPage: true });
  }
  await page.getByRole('button', { name: /^编\s*辑$/ }).click();
  await dialog.getByRole('textbox', { name: '工作地点名称' }).fill('待核对名称');
  await dialog.getByRole('button', { name: /^保\s*存$/ }).click();
  await expect(dialog.getByText('地点已更新，请重新加载后编辑')).toBeVisible();
  await expect(dialog.getByRole('textbox', { name: '工作地点名称' })).toHaveValue('待核对名称');
  await expect(dialog.getByRole('button', { name: /^保\s*存$/ })).toBeDisabled();
  await dialog.getByRole('button', { name: '读取最新资料' }).click();
  await expect(dialog.getByText('名称：其他人已更新')).toBeVisible();
  await expect(dialog.getByRole('textbox', { name: '工作地点名称' })).toHaveValue('待核对名称');
  await expect(dialog.getByRole('button', { name: /^保\s*存$/ })).toBeDisabled();
  await page.screenshot({ path: info.outputPath('work-location-conflict-review.png'), fullPage: true });
  await dialog.getByRole('checkbox', { name: '我已核对最新资料，确认保存当前表单' }).check();
  await dialog.getByRole('button', { name: /^保\s*存$/ }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('cell', { name: '待核对名称', exact: true })).toBeVisible();
  expect(updates).toHaveLength(2);
  expect(updates[1]).toMatchObject({ name: '待核对名称', expected_version: 2 });
});


test('standalone preview stays in the browser and resets on reload', async ({ page }) => {
  const outbound: string[] = [];
  await page.route('**/api/v1/**', route => { outbound.push(route.request().url()); return route.abort(); });
  await page.goto('/test/browser/work-locations.html?preview=1');
  await expect(page.getByText('演示地点（线上）', { exact: true })).toBeVisible();
  await expect(page.getByText(/界面预览：全部为演示数据/)).toBeVisible();
  await page.getByRole('button', { name: '新增地点' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('textbox', { name: '工作地点名称' }).fill('我的演示地点');
  await dialog.getByRole('combobox', { name: '状态', exact: true }).click();
  await page.locator('.ant-select-dropdown:visible').getByText('在用', { exact: true }).click();
  await dialog.getByRole('combobox', { name: '有效性模式' }).click();
  await page.locator('.ant-select-dropdown:visible').getByText('永久启用', { exact: true }).click();
  await dialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('cell', { name: '我的演示地点', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText('演示地点（线上）', { exact: true })).toBeVisible();
  await expect(page.getByRole('cell', { name: '我的演示地点', exact: true })).toHaveCount(0);
  expect(outbound).toEqual([]);
});

test('confirms deletion and removes the location from the preview list', async ({ page }) => {
  // 合成页面验证交互；数据库删除语义由Django HTTP测试单独验证。
  await page.goto('/test/browser/work-locations.html?preview=1');
  const name = '演示地点（线上）';
  await expect(page.getByRole('cell', { name, exact: true })).toBeVisible();
  await page.getByRole('button', { name: /^删\s*除$/ }).click();
  let dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(name);
  await dialog.getByRole('button', { name: /^取\s*消$/ }).click();
  await expect(page.getByRole('cell', { name, exact: true })).toBeVisible();
  await page.getByRole('button', { name: /^删\s*除$/ }).click();
  dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: '确认删除' }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('cell', { name, exact: true })).toHaveCount(0);
});
