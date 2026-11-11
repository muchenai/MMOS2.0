import { expect, test } from '@playwright/test';

test('department and position forms preserve rules and confirm deletion', async ({ page }, info) => {
  const departments: Record<string, unknown>[] = [];
  const positions: Record<string, unknown>[] = [];
  const writes: Record<string, unknown>[] = [];
  await page.route('**/api/**', async route => {
    const req = route.request(); const path = new URL(req.url()).pathname;
    // 只拦截业务接口，放行路径中也含api的前端源文件。
    if (!path.startsWith('/api/')) return route.continue();
    const reply = (json: unknown, status = 200) => route.fulfill({ status, json });
    if (req.method() === 'GET') {
      if (path.endsWith('/department-options')) return reply([{ id: 1, name: '本地测试公司', kind: 'COMPANY', company_id: 1, version: 0 }, ...departments.map(d => ({ id: d.organization_id, name: d.organization_name, kind: 'DEPARTMENT', company_id: 1, version: d.version }))]);
      if (path.endsWith('/manager-options')) return reply([]);
      if (path.endsWith('/departments')) return reply(departments);
      if (path.endsWith('/positions')) return reply(positions);
      if (path.endsWith('/work-locations')) return reply({ items: [], business_day: '2026-11-10' });
    }
    if (req.method() === 'POST' && path.endsWith('/structure/departments')) {
      const body = req.postDataJSON(); writes.push(body);
      const d = { ...body, organization_id: 2, organization_code: 'TEST-D', organization_name: body.name, organization_type: 'DEPARTMENT', company_name: '本地测试公司', version: 1 };
      departments.push(d); return reply(d);
    }
    if (req.method() === 'POST' && path.endsWith('/structure/positions')) {
      const body = req.postDataJSON(); writes.push(body);
      const p = { ...body, position_id: 3, position_code: 'TEST-P', position_name: body.name, department_name: '测试开发部', organization_id: null, company_name: '本地测试公司', version: 1 };
      positions.push(p); return reply(p);
    }
    if (req.method() === 'DELETE' && path.endsWith('/structure/departments/2')) return reply({ detail: '仍有下级、人员或其他关联，请先处理引用' }, 409);
    if (req.method() === 'DELETE' && path.endsWith('/structure/positions/3')) { positions.length = 0; return reply({ deleted: true }); }
    return reply({ detail: '未预期的测试请求已拦截' }, 500);
  });
  await page.goto('/test/browser/organization.html');
  await page.getByRole('button', { name: '新建部门', exact: true }).click();
  let dialog = page.getByRole('dialog');
  await dialog.getByRole('textbox', { name: '部门名称' }).fill('测试开发部');
  await dialog.getByRole('textbox', { name: '备注' }).fill('浏览器合成资料');
  await dialog.getByRole('spinbutton', { name: '显示排序' }).fill('3');
  await dialog.getByRole('button', { name: /^保\s*存$/ }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole('cell', { name: '测试开发部', exact: true })).toBeVisible();
  expect(writes[0]).toMatchObject({ name: '测试开发部', sort_order: 3, remarks: '浏览器合成资料' });
  await page.getByRole('button', { name: '新建职位', exact: true }).click();
  dialog = page.getByRole('dialog');
  await dialog.getByRole('textbox', { name: '职位名称' }).fill('测试后端开发');
  await dialog.getByRole('combobox', { name: '所属部门', exact: true }).click();
  await page.locator('.ant-select-dropdown:visible').getByText('测试开发部', { exact: true }).click();
  await dialog.getByRole('combobox', { name: '有效性模式', exact: true }).click();
  await page.locator('.ant-select-dropdown:visible').getByText('永久启用', { exact: true }).click();
  await dialog.getByRole('button', { name: /^保\s*存$/ }).click();
  await expect(dialog).not.toBeVisible();
  expect(writes[1]).toMatchObject({ department_id: 2, validity_mode: 'ALWAYS_ENABLED', valid_from: null, valid_until: null });
  await page.getByRole('tab', { name: '职位', exact: true }).click();
  await expect(page.getByRole('cell', { name: '测试后端开发' })).toBeVisible();
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.screenshot({ path: info.outputPath(`organization-${width}.png`), fullPage: true, animations: 'disabled' });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByRole('button', { name: '删除岗位', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: '确认删除' }).click();
  await expect(page.getByRole('cell', { name: '测试后端开发' })).toHaveCount(0);
  await page.getByRole('tab', { name: '部门', exact: true }).click();
  await page.getByRole('button', { name: '删除部门', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: '确认删除' }).click();
  await expect(page.getByRole('dialog')).toContainText('仍有下级、人员或其他关联');
  await expect(page.getByRole('cell', { name: '测试开发部', exact: true })).toBeVisible();
});

test('initialization preview does not write until explicit confirmation', async ({ page }) => {
  const actions: boolean[] = [];
  await page.route('**/api/**', route => {
    const req = route.request(); const path = new URL(req.url()).pathname;
    // 只拦截业务接口，放行路径中也含api的前端源文件。
    if (!path.startsWith('/api/')) return route.continue();
    if (path.endsWith('/department-options')) return route.fulfill({ json: [{ id: 1, name: '测试公司', kind: 'COMPANY', company_id: 1, version: 0 }] });
    if (path.endsWith('/department-initialization')) {
      const body = req.postDataJSON(); actions.push(body.apply);
      return route.fulfill({ json: { applied: body.apply, fingerprint: '1'.repeat(64), items: [{ name: '总经办', parent_name: null, action: 'CREATE' }] } });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto('/test/browser/organization.html');
  await page.getByRole('button', { name: '初始部门方案', exact: true }).click();
  await expect(page.getByRole('dialog')).toContainText('总经办');
  expect(actions).toEqual([false]);
  await page.getByRole('dialog').getByRole('button', { name: '确认建立' }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  expect(actions).toEqual([false, true]);
});
