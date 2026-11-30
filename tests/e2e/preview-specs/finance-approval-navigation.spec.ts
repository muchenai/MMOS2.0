import { expect, test } from '@playwright/test';
import { EMPTY_CAPABILITIES } from '../../../apps/web-admin/src/features/projects/permissions';
import { fullFinanceAccess } from '../../../apps/web-admin/src/test/financeFixtures';

test.use({ baseURL: process.env.MMOS_PREVIEW_BASE_URL ?? 'http://127.0.0.1:4197' });

test('finance child menus, detail reload and return filters use independent category routes', async ({ page }) => {
  const api = '/api/v1/integrations/finance-approvals';
  const fields = fullFinanceAccess('finance_approval');
  const record = { id: 7, version: 1, field_access: fields, approval_type: 'CORPORATE_PAYMENT', source_instance_code: 'SYNTHETIC-7', source_approval_code: 'SYNTHETIC-DEF', source_bound: true, conclusion: 'PENDING', approved_amount: null, currency: 'CNY', project_name: '合成测试项目', project_code: 'SYNTH-7', project_match: 'MATCHED', read_status: 'READ', can_retry: false, application: { field_access: fields, payment_details: [] }, attachments: [], jobs: [] };
  const connection = { state: 'READ_SUCCEEDED', reason: '最近一次审批读取成功' };
  const unexpected: string[] = [];
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'GET') {
      unexpected.push(route.request().method() + ' ' + url.pathname);
      return route.fulfill({ status: 405, json: { detail: '测试禁止业务写入' } });
    }
    const data: Record<string, unknown> = {
      '/api/v1/iam/session': { authenticated: true, configured: true, user: { id: 1, employee_no: 'SYNTH-1', display_name: '合成财务', permissions: [] } },
      '/api/v1/annotation-projects/capabilities': { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { finance_approval: fields }, operations: { 'integration.view_finance_approval': true } },
      '/api/v1/approvals/todos/count': { count: 0 },
      '/api/v1/annotation-projects/part-time-settlements': { items: [{ ...record, approval_type: 'PROJECT_PAYMENT' }], total: 1, offset: 0, limit: 20, connection },
      [api]: { field_access: fields, count: 1, items: [{ ...record, approval_type: url.searchParams.get('approval_type') }], summary: {}, connection },
      [api + '/summary']: { unpaid_amount: '120.00', unpaid_count: 1, paid_amount: '0.00', as_of: '2026-11-30' },
      [api + '/7']: record,
    };
    return route.fulfill({ status: url.pathname in data ? 200 : 404, json: data[url.pathname] ?? { detail: '未配置的合成接口' } });
  });
  await page.goto('/finance/approvals/corporate-payment');
  await expect(page.getByRole('region', { name: '对公付款', exact: true }), errors.join('\n')).toBeVisible();
  for (const [name, slug] of [['项目付款', 'project-payment'], ['费用报销', 'expense-claim'], ['借款', 'loan-request'], ['对公付款', 'corporate-payment']]) {
    const menu = page.getByRole('menuitem', { name, exact: true });
    await menu.click();
    await expect(page).toHaveURL(new RegExp('/finance/approvals/' + slug + '$'));
    const list = page.getByRole('region', { name, exact: true });
    await expect(list).toBeVisible();
    await expect(list.getByRole('heading', { name, exact: true })).toHaveCount(0);
    await expect(menu).toHaveClass(/ant-menu-item-selected/);
    // Project payments open the part-time settlement records for viewers of settlements.
    if (slug !== 'project-payment') await expect(list.getByLabel(slug === 'loan-request' ? '待放款金额' : slug === 'expense-claim' ? '待结算金额' : '待付金额', { exact: true })).toHaveText('120.00元');
    if (slug === 'corporate-payment' || slug === 'loan-request') {
      await expect(page.getByRole('columnheader', { name: '关联项目', exact: true })).toHaveCount(0);
      await expect(page.getByRole('columnheader', { name: '项目匹配', exact: true })).toHaveCount(0);
      await expect(page.getByRole('columnheader', { name: '成本归集', exact: true })).toHaveCount(0);
    } else {
      await expect(page.getByRole('columnheader', { name: '关联项目', exact: true })).toBeVisible();
      await expect(page.getByRole('columnheader')).toHaveCount(slug === 'expense-claim' ? 9 : 8);
      await expect(page.getByRole('columnheader', { name: slug === 'expense-claim' ? '结算情况' : '付款状态', exact: true })).toBeVisible();
      await page.screenshot({ path: test.info().outputPath(`${slug}.png`), fullPage: true });
    }
  }
  await expect(page.getByRole('tab')).toHaveCount(0);
  await expect(page.getByText('最近一次审批读取成功')).toHaveCount(0);
  const search = page.getByRole('searchbox', { name: '搜索审批记录' });
  await search.fill('SYNTH');
  await search.press('Enter');
  await page.getByRole('button', { name: '查看详情', exact: true }).click();
  await expect(page).toHaveURL(/corporate-payment\/records\/7\?/);
  await page.reload();
  await expect(page.getByRole('heading', { name: '审批详情', exact: true })).toBeVisible();
  await expect(page.getByRole('menuitem', { name: '对公付款', exact: true })).toHaveClass(/ant-menu-item-selected/);
  await page.getByRole('button', { name: '返回审批列表', exact: true }).click();
  await expect(search).toHaveValue('SYNTH');
  await page.goto('/finance/approvals/records/7');
  await expect(page).toHaveURL(/corporate-payment\/records\/7$/);
  await expect(page.getByRole('menuitem', { name: '对公付款', exact: true })).toHaveClass(/ant-menu-item-selected/);
  expect(unexpected).toEqual([]);
  expect(errors).toEqual([]);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/finance/approvals/expense-claim');
  await expect(page.getByRole('region', { name: '费用报销', exact: true })).toBeVisible();
  await expect(page.getByRole('columnheader')).toHaveCount(9);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});
