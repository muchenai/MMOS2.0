import { expect, test, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import { previewOperatingCapabilities, previewOperatingIssues, previewTodoWorkItems } from '../fixtures/preview/todos';
import { nexerpPreviewResponses } from '../fixtures/nexerp-preview';

test.use({ baseURL: 'http://127.0.0.1:4196' });
const shots = resolve(import.meta.dirname, '../../../scratch/todo-ui');
test.beforeEach(async () => { await mkdir(shots, { recursive: true }); });
async function capture(page: Page, name: string) {
  await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); window.scrollTo(0, 0); });
  await page.screenshot({ path: resolve(shots, name), fullPage: true, animations: 'disabled' });
}

test('personal operating queue stays separate from manager supervision', async ({ page }) => {
  const scopes: string[] = [];
  await page.route('**/api/v1/annotation-projects/operations/issues?*', route => {
    const scope = new URL(route.request().url()).searchParams.get('scope') ?? 'missing';
    scopes.push(scope);
    const items = scope === 'mine'
      ? [{ ...previewOperatingIssues[0], project_name: '本人负责项目' }]
      : [{ ...previewOperatingIssues[1], project_name: '其他经理项目' }];
    return route.fulfill({ json: { count: items.length, items } });
  });
  await page.goto('/todos');
  await page.getByRole('tab', { name: '经营核对', exact: true }).click();
  await expect(page.getByText('本人负责项目', { exact: true })).toBeVisible();
  await expect(page.getByText('其他经理项目', { exact: true })).toHaveCount(0);
  await page.getByText('项目经理督办', { exact: true }).click();
  await expect(page.getByText('其他经理项目', { exact: true })).toBeVisible();
  await page.getByText('我的待办', { exact: true }).click();
  await page.getByRole('tab', { name: '经营核对', exact: true }).click();
  await expect(page.getByText('本人负责项目', { exact: true })).toBeVisible();
  await expect(page.getByText('其他经理项目', { exact: true })).toHaveCount(0);
  expect(scopes).toContain('supervision');
  expect(scopes.at(-1)).toBe('mine');
  expect(scopes).not.toContain('missing');
});

test('PMO inbox exposes queues in first viewport, expands reasons and keeps supervision read-only', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  const requests: string[] = [];
  page.on('request', request => requests.push(new URL(request.url()).pathname));
  await page.goto('/todos');
  await expect(page.getByRole('tab', { name: '经营核对', exact: true })).toBeInViewport();
  await expect(page.getByRole('button', { name: '处理', exact: true }).first()).toBeInViewport();
  expect(requests.some(path => path.endsWith('/operations/issues') || path.endsWith('/project-work-items'))).toBe(false);
  const background = await page.locator('.erp-atmosphere').evaluate(el => getComputedStyle(el).backgroundImage);
  await capture(page, 'workspace-approval-1440.png');
  await page.getByRole('tab', { name: '经营核对', exact: true }).click();
  await expect(page.getByRole('button', { name: '查看 3 条原因', exact: true }).first()).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '发起人', exact: true })).toHaveCount(0);
  await capture(page, 'workspace-operating-1440.png');
  await page.getByRole('button', { name: '查看 3 条原因', exact: true }).first().click();
  await expect(page.getByRole('dialog')).toContainText('外部人员类别未识别');
  await capture(page, 'workspace-reasons-1440.png');
  await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).click();
  await page.getByText('项目经理督办', { exact: true }).click();
  await expect(page.getByRole('radio', { name: '项目经理督办', exact: true })).toBeChecked();
  await page.getByRole('tab', { name: '业务待办', exact: true }).click();
  await expect(page.getByText('待提交立项 · 多语种客服语音质量评估')).toBeVisible();
  await expect(page.getByRole('button', { name: '处理', exact: true })).toHaveCount(0);
  await expect(page.getByRole('columnheader', { name: '核对原因' })).toHaveCount(0);
  await capture(page, 'workspace-supervision-1440.png');
  await page.goto('/projects');
  await expect(page.getByRole('heading', { name: '项目主库', exact: true })).toBeVisible();
  expect(await page.locator('.erp-atmosphere').evaluate(el => getComputedStyle(el).backgroundImage)).toBe(background);
  expect(errors).toEqual([]);
});

test('PM has no supervisor or signing entry and mobile remains contained', async ({ page }) => {
  await page.route('**/api/v1/annotation-projects/operations/capabilities', route => route.fulfill({ json: { ...previewOperatingCapabilities, can_supervise: false } }));
  const capability = nexerpPreviewResponses['/api/v1/annotation-projects/capabilities'] as { operations: Record<string, boolean> };
  await page.route('**/api/v1/annotation-projects/capabilities', route => route.fulfill({ json: { ...capability, can_manage_project_signing: false, manage_all_projects: false, operations: { ...capability.operations, 'annotation.manage_project_signing': false } } }));
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto('/todos');
  await expect(page.getByRole('tab', { name: '经营核对', exact: true })).toBeInViewport();
  await expect(page.getByRole('radio', { name: '项目经理督办' })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: '签单待办' })).toHaveCount(0);
  await capture(page, 'workspace-pm-1366.png');
  await page.setViewportSize({ width: 390, height: 844 });
  await capture(page, 'workspace-mobile-390.png');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole('tab', { name: '经营核对', exact: true }).click();
  await expect(page.getByRole('columnheader', { name: '核对原因' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test('finance retains invoice details and actions only when the row is expanded', async ({ page }) => {
  await page.route('**/api/v1/annotation-projects/operations/capabilities', route => route.fulfill({ json: { ...previewOperatingCapabilities, can_submit: false, can_comment: false, can_supervise: false, is_finance: true } }));
  await page.route('**/api/v1/annotation-projects/project-work-items?*', route => route.fulfill({ json: { count: 1, items: previewTodoWorkItems.filter(row => row.acceptance_task) } }));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/todos');
  await expect(page.getByRole('tab', { name: '经营核对' })).toHaveCount(0);
  await page.getByRole('tab', { name: '项目事项' }).click();
  await expect(page.getByText('当前开票 CNY 12000.00')).toBeVisible();
  await expect(page.getByText('SAMPLE-INVOICE', { exact: true })).toHaveCount(0);
  await capture(page, 'workspace-finance-1440.png');
  await page.getByRole('button', { name: '展开行', exact: true }).click();
  await expect(page.getByText('SAMPLE-INVOICE', { exact: true })).toBeVisible();
  await expect(page.getByLabel('复制发票流水号')).toBeVisible();
  await expect(page.getByRole('button', { name: '前往开票', exact: true })).toBeVisible();
  await capture(page, 'workspace-finance-expanded-1440.png');
});
