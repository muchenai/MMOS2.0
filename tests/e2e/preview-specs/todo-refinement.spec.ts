import { expect, test, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

// Read-only synthetic Vite preview, with no business database or real sessions.
test.use({ baseURL: "http://127.0.0.1:4196" });
const screenshots = resolve(import.meta.dirname, "../../../scratch/todo-ui");
test.beforeEach(async () => { await mkdir(screenshots, { recursive: true }); });
async function capture(page: Page, name: string) {
  await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); window.scrollTo(0, 0); });
  await page.screenshot({ path: resolve(screenshots, name), fullPage: true, animations: 'disabled' });
}

test("compact inbox retains navigation, channel separation and narrow-screen containment", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/todos');
  await expect(page.getByRole('columnheader', { name: '事项', exact: true })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '处理时间', exact: true })).toHaveCount(0);
  await expect(page.getByRole('columnheader', { name: '状态', exact: true })).toHaveCount(0);
  await capture(page, 'todo-list-desktop.png');
  await page.getByRole('button', { name: '处理', exact: true }).first().click();
  await expect(page).toHaveURL(/\/todos\/5$/);
  await page.getByRole('button', { name: '返回待办中心', exact: true }).click();
  await page.getByRole('tab', { name: '通知', exact: true }).click();
  await expect(page.getByText('项目通知', { exact: true })).toBeVisible();
  await expect(page.getByText('项目暂停', { exact: true })).toBeVisible();
  await capture(page, 'todo-project-notices-desktop.png');
  await page.getByText('产出通知', { exact: true }).click();
  await expect(page.getByText('部分完成', { exact: true })).toBeVisible();
  await expect(page.getByRole('radio', { name: '产出通知', exact: true })).toBeChecked();
  await capture(page, 'todo-notices-desktop.png');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await capture(page, 'todo-notices-mobile.png');
  await page.getByRole('tab', { name: '审批待办', exact: true }).click();
  await expect(page.getByRole('columnheader', { name: '事项', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await capture(page, 'todo-list-mobile.png');
});

test("review layouts expose decisions and retain return validation and collapsed history", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/todos/7');
  await expect(page.getByRole('button', { name: '通过并立项', exact: true })).toBeInViewport();
  await page.getByRole('button', { name: '退回申请', exact: true }).click();
  await expect(page.getByText('请填写退回原因', { exact: true })).toBeVisible();
  await capture(page, 'todo-initiation-desktop.png');
  await page.goto('/todos/5');
  await expect(page.getByRole('button', { name: '通过报价', exact: true })).toBeInViewport();
  await expect(page.getByText('2.123456', { exact: true })).toBeVisible();
  await expect(page.locator('.review-history details')).not.toHaveAttribute('open', '');
  await page.getByText('处理记录', { exact: true }).click();
  await page.locator('h1').click();
  await expect(page.getByText('暂无处理记录', { exact: true })).toBeVisible();
  await page.getByText('处理记录', { exact: true }).click();
  await capture(page, 'todo-quotation-desktop.png');
  for (const width of [900, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await capture(page, `todo-quotation-${width}.png`);
  }
});

test("legacy signing-required quotation retains review validation without obsolete signing inputs", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/todos/6');
  const decision = page.getByRole('complementary', { name: '审核处理', exact: true });
  await expect(page.locator('.review-reading').getByRole('complementary', { name: '审核处理' })).toBeVisible();
  // Project signing is now maintained independently; quotation review must not collect it.
  await expect(page.getByLabel('确认时间（北京时间）')).toHaveCount(0);
  await decision.getByRole('button', { name: '退回报价', exact: true }).click();
  await expect(page.getByText('请填写退回原因', { exact: true })).toBeVisible();
  await capture(page, 'todo-signing-desktop.png');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await capture(page, 'todo-signing-mobile.png');
});
