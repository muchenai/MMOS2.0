import { expect, test } from '@playwright/test';
import { legacyCapabilities } from '../../../apps/web-admin/src/test/fixtures';
import { pearlBlueApi } from '../fixtures/pearl-blue';

test('归档台只提交当前版本、终审实例和请求键；被拒绝后保持试算态', async ({ page }) => {
  await pearlBlueApi(page);
  const digest = 'a'.repeat(64);
  await page.route('**/api/v1/annotation-projects/capabilities', route => route.fulfill({ json: {
    ...legacyCapabilities, permissions_mode: 'GRANULAR', operations: { 'payroll.view_monthly_salary_trial': true, 'payroll.lock_monthly_salary': true },
  } }));
  await page.route('**/api/v1/payroll/closing/status?*', route => route.fulfill({ json: {
    notices: [], month: new URL(route.request().url()).searchParams.get('month'), state: 'CALCULATED', revision: 3, next_version: 1, calculation_id: 7, history: [], digest,
  } }));
  let writes = 0;
  await page.route('**/api/v1/payroll/closing/lock', async route => {
    const body = route.request().postDataJSON();
    expect(body).toEqual({ month: expect.stringMatching(/^\d{4}-\d{2}$/), expected_revision: 3, calculation_id: 7, digest, approval_ref: 'synthetic-only', idempotency_key: expect.any(String) });
    writes++;
    await route.fulfill({ status: 409, json: { detail: '飞书审批未终审通过或已撤销' } });
  });
  await page.goto('/payroll/closing');
  await page.getByRole('button', { name: '核验飞书终审并锁账' }).click();
  const modal = page.getByRole('dialog');
  await modal.getByLabel('飞书终审实例编号').fill('synthetic-only');
  expect(writes).toBe(0);
  await modal.getByRole('button', { name: '确认办理' }).click();
  await expect(modal.getByText('飞书审批未终审通过或已撤销')).toBeVisible();
  expect(writes).toBe(1);
  await expect(page.getByText(/试算核对 · 修订 3/)).toBeVisible();
  await expect(page.getByRole('button', { name: '反锁并建立更正版' })).toHaveCount(0);
});
