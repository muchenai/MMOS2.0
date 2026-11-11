import { expect, test } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import type { Page } from '@playwright/test';

async function checkLayout(page: Page) {
  await expect.poll(async () => {
    const box = await page.getByRole('dialog').boundingBox();
    const viewport = page.viewportSize()!;
    return Boolean(box && box.x >= 0 && box.y >= 0 && box.x + box.width <= viewport.width + 1 && box.y + box.height <= viewport.height + 1 && Math.abs(box.width - Math.min(440, viewport.width - 24)) < 1 && box.height <= 640);
  }).toBe(true);
  await expect(page.locator('.ant-drawer-mask')).toHaveCount(0);
}

test('notification popover filters, scrolls and closes at desktop and mobile widths', async ({ page }) => {
  const read = new Set<string>();
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  const items = Array.from({ length: 22 }, (_, index) => ({ id: `reminder:${index + 1}`, category: 'output', is_anomaly: true, kind: 'OUTPUT_SYNC_FAILED', title: `产出同步失败 ${index + 1}`, reason: index === 0 ? '数据源访问失败，请检查表格授权后重新同步。'.repeat(12) : '数据源访问失败，请检查表格授权后重新同步。', project_id: 12, project_name: '合成标注项目—跨部门多语种长名称项目用于通知布局验证', first_occurred_at: '2026-11-04T02:00:00Z', last_occurred_at: '2026-11-04T03:30:00Z', resolved_at: null, is_read: false, target_url: '/outputs/projects/12', action_label: '查看产出', severity: 'error' }));
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const url = new URL(route.request().url());
    if (route.request().method() === 'POST') {
      if (url.pathname.endsWith('/read-all')) items.forEach(item => read.add(item.id));
      else read.add(decodeURIComponent(url.pathname.split('/').at(-2)!));
      return route.fulfill({ json: { ok: true } });
    }
    if (url.pathname.endsWith('/unread-count')) return route.fulfill({ json: { unread_count: items.length - read.size } });
    if (url.pathname.endsWith('/notifications')) {
      const status = url.searchParams.get('status');
      const category = url.searchParams.get('category');
      const filtered = items.filter(item => (!category || category === 'all' || category === item.category) && (status !== 'unread' || !read.has(item.id)) && status !== 'resolved');
      const offset = Number(url.searchParams.get('offset') || 0);
      return route.fulfill({ json: { count: filtered.length, unread_count: items.length - read.size, items: filtered.slice(offset, offset + 20).map(item => ({ ...item, is_read: read.has(item.id) })) } });
    }
    throw new Error(`Unexpected isolated request: ${route.request().method()} ${url.pathname}`);
  });
  await page.goto('/test/browser/reminder-center.html');
  await page.getByRole('button', { name: '通知，22 条未读' }).click();
  await expect(page.getByRole('tab', { name: '全部通知', exact: true })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByText('产出同步失败 1', { exact: true })).toBeVisible();
  const screenshots = resolve(import.meta.dirname, '../../../scratch/reminder-center-ui');
  await mkdir(screenshots, { recursive: true });
  await checkLayout(page);
  await expect(page.getByRole('combobox')).toHaveCount(0);
  await expect(page.getByText('已读不代表问题已解决')).toHaveCount(0);
  await page.getByRole('button', { name: '展开内容', exact: true }).first().click();
  await expect(page.locator('.reminder-reason-expanded')).toHaveCount(1);
  expect(read.size).toBe(0);
  await page.getByRole('button', { name: '收起内容', exact: true }).click();
  await expect(page.locator('.reminder-reason-expanded')).toHaveCount(0);
  await page.screenshot({ path: resolve(screenshots, 'desktop.png'), fullPage: true });
  const headerY = (await page.locator('.notification-header').boundingBox())!.y;
  await page.getByRole('button', { name: '加载更多' }).click();
  await expect(page.getByText('产出同步失败 22', { exact: true })).toBeAttached();
  expect((await page.locator('.notification-header').boundingBox())!.y).toBe(headerY);
  await page.getByRole('button', { name: '系统运行', exact: true }).click();
  await expect(page.getByText('暂无通知', { exact: true })).toBeVisible();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('button', { name: '系统运行', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: '产出同步', exact: true }).click();
  await page.getByRole('tab', { name: '已解决', exact: true }).click();
  await expect(page.getByText('暂无已解决通知')).toBeVisible();
  await page.getByRole('button', { name: '项目动态', exact: true }).click();
  await expect(page.getByRole('tab', { name: '已解决', exact: true })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: '全部通知', exact: true })).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('button', { name: '产出同步', exact: true }).click();
  await expect(page.getByText('产出同步失败 1', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '通知，22 条未读' })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await checkLayout(page);
  await page.screenshot({ path: resolve(screenshots, 'mobile.png'), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.setViewportSize({ width: 320, height: 640 });
  await checkLayout(page);
  const categoryButtons = await page.getByRole('group', { name: '通知分类' }).getByRole('button').all();
  const panel = (await page.getByRole('dialog').boundingBox())!;
  for (const button of categoryButtons) {
    const box = (await button.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(panel.x);
    expect(box.x + box.width).toBeLessThanOrEqual(panel.x + panel.width);
  }
  await expect(page.locator('.notification-body')).toHaveJSProperty('scrollWidth', await page.locator('.notification-body').evaluate(element => element.clientWidth));
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await expect(page.getByRole('button', { name: '通知，22 条未读' })).toBeFocused();
  await page.getByRole('button', { name: '通知，22 条未读' }).click();
  await page.getByText('MMOS', { exact: true }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await page.getByRole('button', { name: '通知，22 条未读' }).click();
  await page.getByRole('button', { name: '产出同步失败 1，查看产出', exact: true }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await expect(page.locator('output')).toHaveText('/outputs/projects/12');
  expect(read.size).toBe(1);
  expect(errors).toEqual([]);
});
