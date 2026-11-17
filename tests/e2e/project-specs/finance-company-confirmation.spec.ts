import { expect, test } from '@playwright/test';
import { fullFinanceAccess } from '../../../apps/web-admin/src/test/financeFixtures';
import { acceptance } from '../../../apps/web-admin/src/test/invoiceWorkflowFixture';

test('PMO combines same-customer acceptances without selecting a company', async ({ page }) => {
  const candidates = [
    { ...acceptance, acceptance_id: 5, status: 'ACCEPTED', customer_id: 7, customer_name: '合成客户', company_id: null, company_snapshot: {}, target_amount: '50.00' },
    { ...acceptance, acceptance_id: 6, acceptance_no: 'SYNTH-A6', status: 'ACCEPTED', customer_id: 7, customer_name: '合成客户', company_id: 32, company_snapshot: { company_id: 32, short_name: '参考主体', full_name: '原验收参考公司' }, target_amount: '50.00' },
  ];
  let submitted = false;
  await page.route('**/api/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (request.method() === 'POST' && path.endsWith('/billing-applications')) {
      const body = request.postDataJSON();
      expect(body.items).toEqual([{ acceptance_id: 5, version: 3 }, { acceptance_id: 6, version: 3 }]);
      expect(body).not.toHaveProperty('company_id');
      submitted = true;
      return route.fulfill({ json: { id: 9 } });
    }
    if (path.endsWith('/billing-applications/candidates')) return route.fulfill({ json: { count: 2, items: candidates } });
    if (path.endsWith('/billing-applications/9')) return route.fulfill({ json: { id: 9, version: 1, status: 'SUBMITTED', customer_id: 7, customer_name: '合成客户', total_amount: '100.00', company_id: null, company_snapshot: {}, company_confirmed: false, company_confirmed_at: null, can_confirm_company: false, can_create_invoice: false, can_cancel: true, members: [], application_history: [] } });
    return route.fulfill({ json: { count: 0, items: [] } });
  });
  await page.goto('/test/browser/invoice-workflow.html');
  await page.getByRole('button', { name: 'PMO 开票入口', exact: true }).click();
  await expect(page.getByText('SYNTH-A6', { exact: true })).toBeVisible();
  await page.getByRole('checkbox').first().check();
  await page.getByRole('button', { name: '预览开票申请', exact: true }).click();
  await expect(page.getByRole('dialog').getByRole('combobox')).toHaveCount(0);
  await page.getByRole('button', { name: '确认提交申请', exact: true }).click();
  await expect(page.getByLabel('当前路由')).toHaveText('/billing-applications/9');
  await expect(page.getByText('待确认', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '确认主体', exact: true })).toHaveCount(0);
  expect(submitted).toBe(true);
});

// Real browser components with synthetic API data; no business database is used.
for (const width of [1280, 390]) test(`finance confirms buyer before invoice registration (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const access = fullFinanceAccess('invoice');
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  let confirmed = false;
  let registered = false;
  const company = { company_id: 31, customer_id: 7, company_code: 'SYNTH-C31', short_name: '合成主体', full_name: '合成购方有限公司', taxpayer_id: 'SYNTH-TAX31', invoice_project_name: '技术服务', tax_classification_code: 'SYNTH-SERVICE', status: 'ACTIVE', payment_terms_days: 30, version: 1, field_access: access };
  const detail = () => ({
    id: 9, version: registered ? 6 : confirmed ? 5 : 4,
    status: registered ? 'INVOICED' : 'SUBMITTED', customer_id: 7,
    customer_name: '合成客户', total_amount: '50.00',
    company_id: confirmed ? 31 : null, company_snapshot: confirmed ? company : {},
    company_current_status: confirmed ? 'ACTIVE' : null,
    customer_full_name: confirmed ? company.full_name : '', taxpayer_id: confirmed ? company.taxpayer_id : '',
    invoice_project_name: confirmed ? company.invoice_project_name : '', tax_classification_code: confirmed ? company.tax_classification_code : '',
    payment_terms_days: confirmed ? company.payment_terms_days : null,
    company_confirmed_at: confirmed ? '2026-11-12T08:00:00Z' : null,
    company_confirmed: confirmed,
    company_confirmed_by_id: confirmed ? 2 : null,
    can_confirm_company: !registered, can_create_invoice: confirmed && !registered,
    can_return: !registered, can_complete_zero: false, needs_reconfirmation: false,
    invoice_id: registered ? 81 : null, field_access: access,
    members: [{ batch_id: 5, acceptance_id: 5, billing_request_id: 8, version: 3, project_id: 12, project_code: 'SYNTH12', project_name: '合成验收项目', acceptance_no: 'SYNTH-A5', amount: '50.00', target_amount: '50.00', customer_name: '合成客户', company_id: null, company_snapshot: {}, field_access: access }],
    application_history: confirmed ? [{ id: 1, action: 'COMPANY_CONFIRMED', reason: '', actor_id: 2, created_at: '2026-11-12T08:00:00Z', field_access: access }] : [],
  });
  await page.route('**/api/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (request.method() === 'GET') {
      if (path.endsWith('/invoice-matters')) return route.fulfill({ json: { count: 1, field_access: access, items: [{ key: 'APPLICATION:9', source_type: 'APPLICATION', source_id: 9, target_url: '/finance/billing-applications/9', status: 'PENDING', source_status: 'SUBMITTED', customer_name: '合成客户', total_amount: '50.00', created_at: '2026-11-12T08:00:00Z', company_snapshot: {}, field_access: access, members: detail().members }] } });
      if (path.endsWith('/billing-applications/9/companies')) return route.fulfill({ json: { count: 1, items: [company] } });
      if (path.endsWith('/billing-applications/9')) return route.fulfill({ json: detail() });
      return route.fulfill({ json: { count: 0, items: [] } });
    }
    if (path.endsWith('/billing-applications/9/confirm-company')) {
      const body = request.postDataJSON();
      expect(body).toMatchObject({ company_id: 31, version: 4 });
      expect(body.idempotency_key).toBeTruthy();
      confirmed = true;
      return route.fulfill({ json: detail() });
    }
    if (path.endsWith('/integrations/files')) return route.fulfill({ json: { file_id: 42, original_name: 'synthetic-invoice.pdf' } });
    if (path.endsWith('/invoices/from-billing-application')) {
      const body = request.postDataJSON();
      expect(confirmed).toBe(true);
      expect(body).toMatchObject({ application_id: 9, version: 5, invoice_file_id: 42, invoice_no: 'SYNTH-INVOICE31' });
      expect(body).not.toHaveProperty('company_id');
      registered = true;
      return route.fulfill({ json: { id: 81 } });
    }
    return route.fulfill({ status: 500, json: { detail: 'Unexpected synthetic write' } });
  });
  await page.goto('/test/browser/invoice-workflow.html');
  await page.getByRole('button', { name: '查看详情', exact: true }).click();
  await expect(page.getByRole('button', { name: '登记发票', exact: true })).toBeDisabled();
  await expect(page.getByText('待确认', { exact: true }).first()).toBeVisible();
  await page.getByRole('combobox', { name: '公司主体', exact: true }).click();
  await page.getByText('合成主体 · 合成购方有限公司', { exact: true }).click();
  await expect(page.getByRole('button', { name: '登记发票', exact: true })).toBeDisabled();
  await page.getByRole('button', { name: '确认主体', exact: true }).click();
  await expect(page.getByRole('button', { name: '登记发票', exact: true })).toBeEnabled();
  await expect(page.getByText('SYNTH-TAX31', { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: test.info().outputPath(`confirmed-${width}.png`), fullPage: true, animations: 'disabled' });
  await page.getByRole('button', { name: '登记发票', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('发票号码').fill('SYNTH-INVOICE31');
  await dialog.getByLabel('开票日期').fill('2026-11-10');
  await dialog.getByLabel('开票日期').press('Enter');
  await dialog.getByLabel('上传受控文件').setInputFiles({ name: 'synthetic-invoice.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 synthetic browser fixture') });
  await expect(dialog.getByText('synthetic-invoice.pdf', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: '确认登记', exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('button', { name: '查看真实发票', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '确认主体', exact: true })).toHaveCount(0);
  expect(registered).toBe(true);
  expect(errors).toEqual([]);
});
