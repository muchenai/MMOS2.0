import { expect, test } from '@playwright/test';
import { legacyCapabilities } from '../../../apps/web-admin/src/test/fixtures';
import { fullFinanceAccess } from '../../../apps/web-admin/src/test/financeFixtures';

test('customer prefix is required, normalized and cannot be edited later', async ({ page }, info) => {
  const access = fullFinanceAccess('customer');
  access.project_prefix.editable = false;
  const caps = { ...legacyCapabilities, manage_customers: true, finance_fields: { customer: access } };
  let customer: Record<string, unknown> | undefined;
  const requests: Record<string, unknown>[] = [];
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname;
    let data: unknown;
    if (path.endsWith('/iam/session')) data = { authenticated: true, configured: true, user: { id: 1, display_name: '合成测试用户', employee_no: 'TEST', permissions: [] } };
    else if (path.endsWith('/annotation-projects/capabilities')) data = caps;
    else if (path.endsWith('/todos/count')) data = { count: 0 };
    else if (path.endsWith('/customers') && route.request().method() === 'POST') {
      const body = route.request().postDataJSON(); requests.push(body);
      customer = { ...body, customer_id: 1, customer_code: 'KH000001', status: 'ACTIVE', version: 1, created_at: '2026-11-12T00:00:00Z', field_access: access };
      data = customer;
    } else if (path.endsWith('/customers')) data = { count: customer ? 1 : 0, items: customer ? [customer] : [] };
    else if (path.endsWith('/customers/1')) data = customer;
    else data = { items: [], count: 0 };
    await route.fulfill({ json: data });
  });
  await page.goto('/finance/customers');
  await page.getByRole('button', { name: '新建客户' }).click();
  const dialog = page.getByRole('dialog', { name: '新建客户' });
  await dialog.getByLabel('客户名称').fill('手填前缀客户');
  await dialog.getByRole('button', { name: '保存客户' }).click();
  await expect(dialog.getByText('请填写项目编号前缀')).toBeVisible();
  expect(requests).toHaveLength(0);
  await dialog.getByLabel('项目编号前缀').fill('MC-1');
  await dialog.getByRole('button', { name: '保存客户' }).click();
  await expect(dialog.getByText('前缀须为1至16位英文字母或数字')).toBeVisible();
  expect(requests).toHaveLength(0);
  await dialog.getByLabel('项目编号前缀').fill(' mc01 ');
  await dialog.getByRole('button', { name: '保存客户' }).click();
  await expect(dialog).not.toBeVisible();
  expect(requests).toHaveLength(1);
  expect(requests[0].project_prefix).toBe('MC01');
  await page.goto('/finance/customers/1');
  await expect(page.getByText('MC01', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '编辑客户信息' }).click();
  await expect(page.getByRole('textbox', { name: '项目编号前缀' })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('immutable-prefix.png'), animations: 'disabled' });
});
