import { expect, test } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fullFinanceAccess } from '../../../apps/web-admin/src/test/financeFixtures';
import { acceptance } from '../../../apps/web-admin/src/test/invoiceWorkflowFixture';

const access = fullFinanceAccess('invoice');
const application = { id: 9, version: 4, status: 'SUBMITTED', total_amount: '50.00', customer_name: '新申请客户', company_snapshot: {}, members: [], application_history: [], field_access: access, can_return: true, can_create_invoice: false };
const rows = [
  { key: 'APPLICATION:9', source_type: 'APPLICATION', source_id: 9, target_url: '/finance/billing-applications/9', status: 'PENDING', source_status: 'SUBMITTED', total_amount: '50.00', customer_name: '新申请客户', company_snapshot: {}, created_at: '2026-11-12T08:00:00Z', field_access: access, members: [{ batch_id: 5, project_id: 12, project_code: 'SYNTH12', project_name: '合成验收项目', acceptance_no: 'SYNTH-A5', amount: '50.00', current_target_amount: '50.00', customer_name: '合成客户', field_access: access }] },
  { key: 'REQUEST:8', source_type: 'REQUEST', source_id: 8, target_url: '/invoices/requests/8', status: 'PROCESSING', source_status: 'PARTIAL', total_amount: '30.00', customer_name: '旧事项客户', company_snapshot: {}, created_at: '2026-11-11T08:00:00Z', field_access: access, members: [{ batch_id: 5, project_id: 12, project_code: 'SYNTH12', project_name: '合成验收项目', acceptance_no: 'SYNTH-A5', amount: '50.00', current_target_amount: '50.00', customer_name: '合成客户', field_access: access }] },
  { key: 'GROUP:7', source_type: 'GROUP', source_id: 7, target_url: '/finance-groups/7', status: 'COMPLETED', source_status: 'COMPLETED', total_amount: '80.00', customer_name: '合并事项客户', company_snapshot: {}, created_at: '2026-11-10T08:00:00Z', field_access: access, members: [{ batch_id: 5, project_id: 12, project_code: 'SYNTH12', project_name: '合成验收项目', acceptance_no: 'SYNTH-A5', amount: '50.00', current_target_amount: '50.00', customer_name: '合成客户', field_access: access }] },
];
for (const width of [1280, 390]) test(`unified ledger, invoice feedback and assigned todo review (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const reads: URL[] = []; const writes: { path: string; body: unknown }[] = []; const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', async route => {
    const request = route.request(); const url = new URL(request.url()); const path = url.pathname;
    if (!path.startsWith("/api/")) return route.continue();
    if (request.method() !== 'GET') {
      writes.push({ path, body: request.postDataJSON() });
      if (path.endsWith('/billing-applications/9/return') || path.endsWith('/todos/73/review')) return route.fulfill({ json: {} });
      return route.fulfill({ status: 500, json: { detail: 'Unexpected synthetic write' } });
    }
    reads.push(url);
    if (path.endsWith('/invoice-matters')) {
      const status = url.searchParams.get('status');
      const items = status ? rows.filter(row => row.status === status) : rows;
      return route.fulfill({ json: { count: status ? items.length : 41, items, field_access: access } });
    }
    if (path.endsWith('/billing-applications/9')) return route.fulfill({ json: application });
    if (path.endsWith('/acceptances/5')) return route.fulfill({ json: acceptance });
    if (path.endsWith('/todos/73')) return route.fulfill({ json: { id: 73, type: 'PROJECT_ACCEPTANCE', title: '合成验收审核', status: 'PENDING', can_review: true, created_at: '2026-11-12T08:00:00Z', initiator_name: '合成PM', project_id: 12, acceptance_id: 5, acceptance, submitted_snapshot: {}, can_reassign: false } });
    if (path.endsWith('/invoices/summary')) return route.fulfill({ json: { pending_amount: '50.00', month_issued_amount: '50.00', month_reversed_amount: '30.00', partial: false, as_of: '2026-11-12' } });
    if (path.endsWith('/invoices')) return route.fulfill({ json: { count: 2, items: [{ id: 20, project_name: '合成项目', invoice_no: 'SYNTH-NORMAL', status: 'ISSUED', amount: '50.00', field_access: access }, { id: 21, project_name: '合成项目', invoice_no: 'SYNTH-REVERSED', status: 'REVERSED', amount: '30.00', field_access: access }] } });
    return route.fulfill({ json: { count: 0, items: [] } });
  });
  await page.goto('/test/browser/invoice-workflow.html');
  await expect(page.getByRole('tab')).toHaveText(['开票申请', '发票']);
  await expect(page.getByText('新申请客户', { exact: true })).toBeVisible();
  await page.getByTitle('2', { exact: true }).click();
  await expect.poll(() => reads.some(url => url.pathname.endsWith('/invoice-matters') && url.searchParams.get('offset') === '20')).toBeTruthy();
  await page.getByRole('searchbox', { name: '搜索开票申请' }).fill('合成');
  await page.getByRole('searchbox', { name: '搜索开票申请' }).press('Enter');
  await page.getByRole('combobox', { name: '开票申请状态' }).click();
  await page.getByText('需补充资料', { exact: true }).click();
  await expect.poll(() => reads.some(url => url.searchParams.get('search') === '合成' && url.searchParams.get('status') === 'NEEDS_INFO' && url.searchParams.get('offset') === '0')).toBeTruthy();
  // The workspace ledger shows the matter count next to its pager.
  const count = page.locator('.erp-scroll-list-total');
  await expect(count).toHaveText('共 0 条');
  // The 待开票 card replaces the narrowed status with the pending matters.
  const totals = page.locator('.erp-scroll-list-chrome .erp-scroll-list-summary');
  await expect(totals.getByLabel('本月已开票')).toHaveText('50.00元');
  await expect(totals.getByLabel('本月已冲销')).toHaveText('30.00元');
  await totals.getByRole('button', { name: '待开票金额 50.00元' }).click();
  await expect.poll(() => reads.some(url => url.pathname.endsWith('/invoice-matters') && url.searchParams.get('status') === 'PENDING' && url.searchParams.get('offset') === '0')).toBeTruthy();
  await expect(page.getByText('新申请客户', { exact: true })).toBeVisible();
  await expect(count).toHaveText('共 1 条');
  expect(new URL(page.url()).searchParams.get('matter_status')).toBe('PENDING');
  expect(reads.filter(url => url.pathname.endsWith('/invoices/summary'))).toHaveLength(1);
  await page.goto('/test/browser/invoice-workflow.html');
  await expect(page.getByText('新申请客户', { exact: true })).toBeVisible();
  const dir = resolve(import.meta.dirname, '../../../scratch/invoice-workflow'); await mkdir(dir, { recursive: true });
  await page.screenshot({ path: resolve(dir, `matters-${width}.png`), fullPage: true, animations: 'disabled' });
  await page.getByRole('button', { name: '查看详情', exact: true }).first().click();
  await expect(page.getByLabel('当前路由')).toHaveText('/finance/billing-applications/9');
  await expect(page.getByRole('button', { name: '刷新申请', exact: true })).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath(`application-detail-${width}.png`), fullPage: true, animations: 'disabled' });
  await page.getByRole('button', { name: '驳回申请', exact: true }).click();
  await page.getByLabel('驳回原因').fill('请 PMO 核对开票资料');
  await page.getByRole('button', { name: '确认驳回', exact: true }).click();
  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0]).toMatchObject({ path: '/api/v1/annotation-projects/finance/billing-applications/9/return', body: { version: 4, reason: '请 PMO 核对开票资料' } });
  await page.getByRole('button', { name: '开票管理入口' }).click();
  await page.getByRole('tab', { name: '发票', exact: true }).click();
  await expect(page.getByText('SYNTH-NORMAL')).toBeVisible(); await expect(page.getByText('SYNTH-REVERSED')).toBeVisible();
  for (const entry of ['项目验收入口', '验收详情入口']) {
    await page.getByRole('button', { name: entry, exact: true }).click();
    await page.getByRole('button', { name: '审核验收', exact: true }).click();
    await expect(page.getByLabel('当前路由')).toHaveText('/todos/73');
    await expect(page.getByRole('dialog')).toHaveCount(0);
  }
  await page.getByRole('button', { name: '审核验收', exact: true }).click();
  await page.getByLabel('审核意见').fill('验收资料已核对');
  await page.getByRole('button', { name: '通过验收', exact: true }).click();
  await expect.poll(() => writes.length).toBe(2);
  expect(writes[1]).toMatchObject({ path: '/api/v1/approvals/todos/73/review', body: { version: 3, decision: 'APPROVE', reason: '验收资料已核对' } });
  expect(errors).toEqual([]);
});
