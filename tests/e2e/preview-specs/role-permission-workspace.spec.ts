import { expect, test } from '@playwright/test';
import { EMPTY_CAPABILITIES } from '../../../apps/web-admin/src/features/projects/permissions';

test.use({ baseURL: 'http://127.0.0.1:4197' });
test('role drafts, permission selection and explicit preview save stay separate', async ({ page }) => {
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  const catalog = [
    { code: 'annotation.view_project', name: '查看项目', module: 'annotation', object: 'project', action: 'view', deprecated: false, supported_scopes: ['self', 'all'], integration_status: 'integrated' },
    { code: 'hr.manage_people', name: '维护人员', module: 'hr', object: 'person', action: 'manage', deprecated: false, supported_scopes: ['all'], integration_status: 'pending' },
  ];
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== 'GET') {
      writes.push({ path, body: route.request().postDataJSON() });
      if (path.endsWith('/preview')) return route.fulfill({ json: { preview_token: 'synthetic', affected_count: 0, revision: 1, changes: [], notice: '合成预览' } });
      if (path.endsWith('/save')) return route.fulfill({ json: { id: 2 } });
      return route.fulfill({ status: 405, json: { detail: '禁止真实写入' } });
    }
    const data: Record<string, unknown> = {
      '/api/v1/iam/session': { authenticated: true, configured: true, user: { id: 1, employee_no: 'SYNTH', display_name: '合成管理员', permissions: [] } },
      '/api/v1/annotation-projects/capabilities': { ...EMPTY_CAPABILITIES, view_permission_management: true, manage_permission_management: true, permissions_mode: 'GRANULAR' },
      '/api/v1/approvals/todos/count': { count: 0 },
      '/api/v1/iam/authorization/state': { revision: 1, notice: '', catalog, roles: [{ id: 1, name: '项目查看员', description: '负责项目进展查看', is_active: true, permission_codes: [catalog[0].code], version: 1 }], bindings: [], exceptions: [], people: [], departments: [], positions: [], events: [{ id: 1, actor_name: '合成管理员', reason: '历史角色配置', before: {}, after: { configuration: { id: 1, name: '项目查看员', permission_codes: [catalog[0].code] } }, created_at: '2026-11-05T10:00:00Z' }], legacy: [] },
    };
    return route.fulfill({ status: path in data ? 200 : 404, json: data[path] ?? {} });
  });
  await page.goto('/permissions');
  await page.getByRole('menuitem', { name: '工作台', exact: true }).click();
  await page.getByRole('menuitem', { name: '权限管理', exact: true }).click();
  // 找权限 is the default tab; role management is one tab over.
  await page.getByRole('tab', { name: '角色管理' }).click();
  await expect(page.getByRole('columnheader', { name: '授权记录数' })).toBeVisible();
  await page.getByRole('button', { name: '项目查看员', exact: true }).click();
  await expect(page.getByRole('tab', { name: '角色权限（1）' })).toBeVisible();
  await page.getByRole('tab', { name: '变更记录', exact: true }).last().click();
  await expect(page.getByText('从最近 200 条授权变更中展示本角色的相关记录。')).toBeVisible();
  await expect(page.getByText('历史角色配置', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '返回角色列表' }).click();
  await page.getByRole('button', { name: '新建角色' }).click();
  const editor = page.getByRole('dialog', { name: '角色配置', exact: true });
  await editor.getByLabel('角色名称', { exact: true }).fill('合成角色');
  await editor.getByLabel('变更原因', { exact: true }).fill('合成验收');
  await editor.getByRole('button', { name: '下一步：配置权限' }).click();
  expect(writes).toEqual([]);
  page.once('dialog', dialog => dialog.dismiss());
  await page.getByRole('menuitem', { name: '工作台', exact: true }).click();
  await expect(page).toHaveURL(/\/permissions$/);
  await expect(editor.getByLabel('角色名称', { exact: true })).toHaveValue('合成角色');
  await editor.getByRole('button', { name: '添加权限' }).click();
  const picker = page.getByRole('dialog', { name: '添加角色权限' });
  await picker.getByRole('checkbox', { name: '查看项目', exact: true }).check();
  await picker.getByRole('searchbox').fill('维护人员');
  await picker.getByRole('checkbox', { name: '维护人员', exact: true }).check();
  await page.screenshot({ path: test.info().outputPath('permission-picker.png'), fullPage: true });
  await picker.getByRole('button', { name: '加入待保存配置' }).click();
  expect(writes).toEqual([]);
  await editor.getByRole('button', { name: '预览影响' }).click();
  await expect(editor.getByRole('button', { name: '确认保存配置' })).toBeEnabled();
  await editor.getByLabel('角色名称', { exact: true }).fill('调整后的角色');
  await expect(editor.getByRole('button', { name: '确认保存配置' })).toBeDisabled();
  await editor.getByRole('button', { name: '预览影响' }).click();
  await expect(editor.getByRole('button', { name: '确认保存配置' })).toBeEnabled();
  await editor.getByRole('button', { name: '确认保存配置' }).click();
  await expect(editor).toHaveCount(0);
  expect(writes).toHaveLength(3);
  expect(writes[2].body.sync_existing_bindings).toBe(false);
  expect(writes[2].body.permission_codes).toEqual(['annotation.view_project', 'hr.manage_people']);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '新建角色' }).click();
  await expect(editor).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  await page.screenshot({ path: test.info().outputPath('role-mobile.png'), fullPage: true });
  await editor.getByLabel('角色名称', { exact: true }).fill('尚未保存');
  page.once('dialog', dialog => dialog.dismiss());
  await page.evaluate(() => history.back());
  await expect(page).toHaveURL(/\/permissions$/);
  await expect(editor.getByLabel('角色名称', { exact: true })).toHaveValue('尚未保存');
  page.once('dialog', dialog => dialog.accept());
  await page.evaluate(() => history.back());
  await expect(page).toHaveURL('http://127.0.0.1:4197/');
  expect(errors).toEqual([]);
});
