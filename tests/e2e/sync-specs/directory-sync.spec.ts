import { readFileSync } from 'node:fs';
import { test, expect } from '@playwright/test';

test('directory preview, confirmed import and separate account opening use real ERP HTTP', async ({ page, context }) => {
  const fixture = JSON.parse(readFileSync(process.env.ORG_SYNC_E2E_FIXTURES!, 'utf8')) as { storage: { cookies: Parameters<typeof context.addCookies>[0] } };
  await context.addCookies(fixture.storage.cookies);
  await page.goto('/directory-sync');
  await expect(page.getByRole('heading', { name: '飞书同步中心' })).toBeVisible();
  await page.getByRole('button', { name: '生成目录预览' }).click();
  await expect(page.getByText('浏览器验收人员', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '接受变更', exact: true }).click();
  await page.getByRole('button', { name: '检查导入准备' }).click();
  await page.getByRole('button', { name: '确认业务导入' }).click();
  await expect(page.getByRole('dialog').getByText('全部成功', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '关闭' }).click();
  await page.getByRole('tab', { name: '账号开通', exact: true }).click();
  await page.getByRole('button', { name: '查看账号开通' }).first().click();
  await page.getByRole('combobox', { name: '选择开通账号人员' }).click();
  await page.getByText('浏览器验收人员 · BROWSER-NEW', { exact: true }).click();
  await page.getByRole('combobox', { name: '选择开通账号人员' }).press('Escape');
  await page.getByRole('button', { name: '预览账号开通' }).click();
  await expect(page.getByText('可开通', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '确认账号开通' }).click();
  await expect(page.getByText(/新建账号 1 个/)).toBeVisible();
  await page.screenshot({ path: '../../scratch/organization-sync/sync-center-desktop.png', fullPage: true });
  await page.setViewportSize({ width: 393, height: 852 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: '../../scratch/organization-sync/sync-center-mobile.png', fullPage: true });
});
