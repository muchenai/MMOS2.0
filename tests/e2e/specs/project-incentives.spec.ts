import { expect, test } from '@playwright/test';
import { pearlBlueApi, syntheticName } from '../fixtures/pearl-blue';
import { legacyCapabilities } from '../../../apps/web-admin/src/test/fixtures';

const base = '/api/v1/annotation-projects';
const plan = { id: 5, project_id: 12, source_project_name: syntheticName, serial_number: 'SYNTH-INCENTIVE-001', execution_date: '2026-11-01', approved_at: '2026-11-04T01:00:00Z', applicant_name: '合成申请人', source_status: 'APPROVED', is_current: true, association_status: 'LINKED', version: 1, created_at: '2026-11-04T01:01:00Z', updated_at: '2026-11-04T01:01:00Z', sync_status: 'COMPLETE', sync_reason: '' };

for (const width of [1440, 390]) {
  test(`project incentive archive and scoped denial at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    const guard = await pearlBlueApi(page);
    let denied = false;
    await page.route(`**${base}/**`, route => {
      const path = new URL(route.request().url()).pathname;
      if (path === `${base}/projects/12/children`) return route.fulfill({ json: { items: [], count: 0 } });
      if (path === `${base}/projects/12/startup`) return route.fulfill({ json: { project_id: 12, flow_revision: 7, project_version: 1, project_status: 'OPERATING', links: {}, missing_conditions: [], can_submit: false, can_submit_management: false, can_manage_output: false, can_view_output: false, can_retry: false, progression_status: 'COMPLETE', management_document_url: 'https://example.com/manage', latest_attendance_url: '' } });
      if (path === `${base}/projects/12/incentive-plans`) return denied ? route.fulfill({ status: 403, json: { detail: 'No incentive permission' } }) : route.fulfill({ json: { items: [plan, { ...plan, id: 6, serial_number: 'SYNTH-INCENTIVE-002', sync_status: 'PARTIAL', sync_reason: '补充附件尚未同步' }], total: 2 } });
      if (path === `${base}/incentive-plans/5`) return route.fulfill({ json: { ...plan, can_link: false, source_entry_url: null, history: [], attachments: [{ id: 9, group: 'rules', name: '合成激励考核细则.pdf', size: 8192, status: 'READY', download_url: '/api/v1/integrations/project-incentives/plans/5/attachments/9' }] } });
      return route.fallback();
    });
    await page.goto('/projects/12');
    await expect(page.getByRole('heading', { name: syntheticName })).toBeVisible();
    await page.getByRole('tab', { name: '文档与附件' }).focus();
    await page.getByRole('tab', { name: '文档与附件' }).press('Enter');
    await expect(page.getByText('共 2 份方案')).toBeVisible();
    await page.getByRole('button', { name: plan.serial_number }).click();
    const drawer = page.getByRole('dialog', { name: '激励方案详情' });
    await expect(drawer.getByRole('link', { name: '合成激励考核细则.pdf' })).toHaveAttribute('href', '/api/v1/integrations/project-incentives/plans/5/attachments/9');
    await expect(drawer.getByRole('heading', { name: '理论利润率测算表' })).toBeVisible();
    await expect(drawer.getByRole('link', { name: '查看飞书审批' })).toHaveCount(0);
    await page.screenshot({ path: test.info().outputPath(`incentive-detail-${width}.png`), fullPage: true, animations: 'disabled' });
    await drawer.getByRole('button', { name: '关闭', exact: true }).click();
    denied = true;
    await page.reload();
    await page.getByRole('tab', { name: '文档与附件' }).focus();
    await page.getByRole('tab', { name: '文档与附件' }).press('Enter');
    await expect(page.getByText('暂无激励方案查看权限')).toBeVisible();
    await expect(page.getByRole('link', { name: '打开管理文档' })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}

test('explicit incentive configuration permission opens its settings without unrelated grants', async ({ page }) => {
  const guard = await pearlBlueApi(page);
  await page.route('**/api/v1/annotation-projects/capabilities', route => route.fulfill({ json: { ...legacyCapabilities, permissions_mode: 'GRANULAR', operations: { 'integration.manage_project_incentive_sync': true } } }));
  await page.route('**/api/v1/integrations/project-incentives/sources', route => route.fulfill({ json: [] }));
  await page.route('**/api/v1/integrations/project-incentives/jobs?*', route => route.fulfill({ json: { items: [], total: 0 } }));
  await page.route('**/api/v1/integrations/project-incentives/options', route => route.fulfill({ json: { companies: [{ id: 1, name: '合成公司' }], tenant_keys: ['synthetic-tenant'] } }));
  await page.goto('/project-group-settings');
  await expect(page.getByRole('tab', { name: '激励审批同步' })).toBeVisible();
  await expect(page.getByRole('tab', { name: '自动建群' })).toHaveCount(0);
  await page.getByRole('button', { name: '新增来源' }).click();
  await expect(page.getByText('合成公司', { exact: true })).toBeVisible();
  await expect(page.getByLabel('公司', { exact: true })).toHaveRole('combobox');
  await expect(page.getByLabel('公司 ID', { exact: true })).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath('incentive-settings.png'), fullPage: true, animations: 'disabled' });
  expect(guard.unexpected).toEqual([]);
  expect(guard.errors).toEqual([]);
});
