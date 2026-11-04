import { expect, test } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import type { Page } from '@playwright/test';

async function waitForDrawerLayout(page: Page) {
  const dialog = page.getByRole('dialog');
  await dialog.evaluate(async element => {
    const drawer = element.closest('.ant-drawer');
    await Promise.all((drawer?.getAnimations({ subtree: true }) ?? []).filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => undefined)));
  });
  await expect.poll(async () => {
    const box = await dialog.boundingBox();
    const viewport = page.viewportSize()!;
    return Boolean(box && box.x >= 0 && box.y >= 0 && box.x + box.width <= viewport.width + 1 && box.y + box.height <= viewport.height + 1 && Math.abs(box.width - Math.min(480, viewport.width)) < 1);
  }).toBe(true);
}

test('header reminder drawer reads, filters and opens authorized target at desktop and narrow widths', async ({ page }) => {
  let read = false;
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const url = new URL(route.request().url());
    if (route.request().method() === 'POST' && url.pathname.endsWith('/8/read')) { read = true; return route.fulfill({ json: { ok: true } }); }
    if (url.pathname.endsWith('/unread-count')) return route.fulfill({ json: { unread_count: read ? 0 : 1 } });
    if (url.pathname.endsWith('/reminders')) return route.fulfill({ json: { count: 1, unread_count: read ? 0 : 1, items: [{ id: 8, kind: 'OUTPUT_SYNC_FAILED', title: '产出同步失败', reason: '数据源访问失败，请检查表格授权后重新同步。', project_id: 12, project_name: '合成标注项目', first_occurred_at: '2026-11-04T02:00:00Z', last_occurred_at: '2026-11-04T03:30:00Z', resolved_at: null, is_read: read, target_url: '/outputs/projects/12', action_label: '查看产出', severity: 'error' }] } });
    throw new Error(`Unexpected isolated request: ${route.request().method()} ${url.pathname}`);
  });
  await page.goto('/test/browser/reminder-center.html');
  await page.getByRole('button', { name: '提醒，1 条未读' }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByText('产出同步失败')).toBeVisible();
  const screenshots = resolve(import.meta.dirname, '../../../scratch/reminder-center-ui');
  await mkdir(screenshots, { recursive: true });
  await waitForDrawerLayout(page);
  await page.screenshot({ path: resolve(screenshots, 'desktop.png'), fullPage: true });
  await page.getByRole('button', { name: '标记已读', exact: true }).click();
  await expect(page.getByRole('button', { name: '提醒，0 条未读' })).toBeVisible();
  await expect(page.getByText('产出同步失败')).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await waitForDrawerLayout(page);
  await page.screenshot({ path: resolve(screenshots, 'mobile.png'), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole('button', { name: '查看产出' }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await expect(page.locator('output')).toHaveText('/outputs/projects/12');
  expect(errors).toEqual([]);
});
