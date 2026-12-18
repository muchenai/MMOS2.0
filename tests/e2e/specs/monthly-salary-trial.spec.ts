import { expect, test } from '@playwright/test';
import { legacyCapabilities } from '../../../apps/web-admin/src/test/fixtures';
import { pearlBlueApi } from '../fixtures/pearl-blue';

test('已授权薪资人员查封口金额，切换工号后清除旧行；未授权不能直接打开试算', async ({ page }) => {
  await pearlBlueApi(page);
  let allowed = true;
  await page.route('**/api/v1/annotation-projects/capabilities', route => route.fulfill({ json: {
    ...legacyCapabilities, permissions_mode: 'GRANULAR', operations: { 'payroll.view_monthly_salary_trial': allowed },
  } }));
  let reads = 0;
  await page.route('**/api/v1/payroll/monthly-trial?*', route => {
    reads++;
    const query = new URL(route.request().url()).searchParams;
    const visible = !query.has('employee_no');
    return route.fulfill({ json: { month: query.get('month'), state: 'PREVIEW', cycle_version: 2,
      sealed_at: '2027-01-08T10:00:00+08:00', can_lock: false, missing_sources: ['尚无实缴台账'], total: visible ? 1 : 0,
      items: visible ? [{ person_id: 1, name: '合成核对员工', employee_no: 'MCE-SYN-001', salary_line: 'PROJECT',
        profile_versions: [1], adjustment_version: 0, adjustment: null, missing_columns: ['BB'], source_refs: {}, issues: ['待补年假来源'], columns: { P: '2.0000', AF: '102.35', BB: null } }] : [] } });
  });
  await page.goto('/payroll/monthly-trial');
  await expect(page.getByRole('cell', { name: 'MCE-SYN-001' })).toBeVisible();
  await expect(page.getByRole('cell', { name: '102.35' })).toBeVisible();
  await page.getByRole('searchbox', { name: '员工编号' }).fill('MCE-ABSENT');
  await page.getByRole('searchbox', { name: '员工编号' }).press('Enter');
  await expect(page.getByText('未找到匹配人员')).toBeVisible();
  await expect(page.getByText('合成核对员工')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /锁账|归档|导出/ })).toHaveCount(0);
  const before = reads;
  allowed = false;
  await page.reload();
  await expect(page.getByText(/没有权限|无权访问|无权查看/).first()).toBeVisible();
  expect(reads).toBe(before);
});
