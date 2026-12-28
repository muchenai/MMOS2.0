import { expect, test } from '@playwright/test';
import { quotationFixture } from '../../../apps/web-admin/src/test/quotationFixture';

for (const width of [1280, 390]) test(`quotation entries share full page and in-place success (${width}px)`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const unexpected: string[] = [];
  const writes: Record<string, unknown>[] = [];
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  const capabilities = { ...quotationFixture.capabilities, can_create: true, can_review: false, can_submit_directly: true };
  const successful = { ...quotationFixture, flow_revision: 7, status: 'SUCCEEDED', stage: 'SUCCEEDED', quoted_efficiency: '15.500000', quoted_efficiency_visible: true, capabilities: { ...capabilities, can_create: false } };
  let saved = false;
  await page.route('**/api/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (!path.startsWith('/api/')) return route.continue();
    if (request.method() === 'POST' && path.endsWith('/quotations')) {
      writes.push(request.postDataJSON()); saved = true; return route.fulfill({ json: successful });
    }
    if (request.method() !== 'GET') { unexpected.push(`${request.method()} ${path}`); return route.abort(); }
    if (path.endsWith('/quotation-context')) return route.fulfill({ json: { flow_revision: 7, requires_signing_confirmation: false, project_id: 12, commercial_workflow_version: 2, eligible: true, blocked_reason: '', source: quotationFixture.source, latest_quote: saved ? successful : null, history: [], pricing_methods: ['计件'], capabilities: saved ? successful.capabilities : capabilities } });
    if (path.endsWith('/projects/12')) return route.fulfill({ json: { project_id: 12, status: saved ? 'OPERATING' : 'WAITING_QUOTE', lifecycle_actions: [] } });
    if (path.endsWith('/quotations')) return route.fulfill({ json: { count: 1, summary: { WAITING_QUOTE: 1 }, items: [{ ...quotationFixture, quote_id: null, stage: 'WAITING_QUOTE', project_status: 'WAITING_QUOTE', capabilities }] } });
    unexpected.push(path); return route.fulfill({ status: 599, json: { detail: 'Unexpected synthetic request' } });
  });
  const fields: string[][] = [];
  for (const route of ['/quotations', '/projects/12', '/quotations/12/edit']) {
    await page.goto(`/src/test/browser/quotation-entry.html?route=${encodeURIComponent(route)}`);
    if (route === '/quotations') {
      await page.getByRole('searchbox', { name: '搜索报价项目' }).fill('报价');
      await page.getByRole('searchbox', { name: '搜索报价项目' }).press('Enter');
      await page.getByRole('button', { name: '报价快照', exact: true }).click();
    } else if (route.startsWith('/projects')) await page.getByRole('button', { name: '提交项目报价', exact: true }).click();
    await expect(page.getByLabel('当前路由')).toHaveText('/quotations/12');
    await expect(page.getByRole('region', { name: '报价概况' })).toContainText('TEST-012');
    for (const name of ['报价内容', '处理记录', '历史报价（0）', '关联信息']) await expect(page.getByRole('tab', { name, exact: true })).toBeVisible();
    await expect(page.getByLabel('单价', { exact: true })).toBeVisible();
    fields.push(await page.locator('.ant-form-item-label').allTextContents());
    if (route === '/quotations') {
      await page.getByRole('button', { name: '返回列表', exact: true }).click();
      await expect(page.getByRole('searchbox', { name: '搜索报价项目' })).toHaveValue('报价');
    }
  }
  expect(fields[1]).toEqual(fields[0]); expect(fields[2]).toEqual(fields[0]);
  await page.getByLabel('计价方式', { exact: true }).click();
  await page.locator('.ant-select-dropdown:visible .ant-select-item-option-content').filter({ hasText: /^计件$/ }).click();
  await page.getByLabel('单价', { exact: true }).fill('2.5');
  // REQ-0039: 计件 quotes carry the optional 报价人效 with its fixed unit.
  await expect(page.getByText('件/人/小时', { exact: true })).toBeVisible();
  await page.getByLabel('报价人效', { exact: true }).fill('15.5');
  await page.getByRole('button', { name: '提交项目报价', exact: true }).click();
  await expect.poll(() => writes.length).toBe(1);
  await expect(page.getByLabel('单价', { exact: true })).toHaveCount(0);
  await expect(page.getByLabel('当前路由')).toHaveText('/quotations/12');
  await expect(page.getByRole('region', { name: '报价概况' })).toBeVisible();
  await expect(page.getByRole('region', { name: '报价概况' })).toContainText('15.5 件/人/小时');
  expect(writes[0]).toMatchObject({ submit: true, unit_price: '2.5', quoted_efficiency: '15.5' });
  expect(unexpected).toEqual([]); expect(errors).toEqual([]);
});
