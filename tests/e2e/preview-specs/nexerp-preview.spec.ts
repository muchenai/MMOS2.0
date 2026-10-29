import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

const screenshots = resolve(import.meta.dirname, "../../../scratch/nexerp-samples/task2");

// Deliberately no page.route or browser request interception: exercise real middleware.
test.beforeEach(async () => { await mkdir(screenshots, { recursive: true }); });

test("real HTTP boundary serves fixtures and refuses writes and unknown routes", async ({ request }) => {
  const known = await request.get("/api/v1/iam/session");
  expect(known.status()).toBe(200);
  expect(await known.json()).toMatchObject({ user: { employee_no: "SAMPLE001" } });
  expect(known.headers()["set-cookie"]).toBeUndefined();
  expect(known.headers()["cache-control"]).toBe("no-store");
  for (const path of ["/api", "/api/", "/api/unknown", "/api/v1/iam/session/"]) {
    const unknown = await request.get(path, { headers: { Accept: "text/html" } });
    expect(unknown.status()).toBe(404);
    expect(await unknown.json()).toEqual({ detail: "未配置的合成接口" });
    const blocked = await request.post(path, { data: { synthetic: true } });
    expect(blocked.status()).toBe(405);
    expect(await blocked.json()).toEqual({ detail: "视觉样板禁止业务写入" });
  }
});

test("preview navigation and real project controls work with fixed synthetic results", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/projects");
  const notice = page.getByRole("complementary", { name: "视觉样板预览说明" });
  await expect(notice).toContainText("视觉样板 · 合成数据 · 写入禁用");
  await expect(page.getByRole("heading", { name: "项目主库", exact: true })).toBeVisible();
  const projectLink = notice.getByRole("link", { name: "项目主库", exact: true });
  await projectLink.focus();
  await expect(projectLink).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(notice.getByRole("link", { name: "报价审核（普通）", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "筛选", exact: true }).click();
  await page.getByRole("combobox", { name: "客户", exact: true }).click();
  await expect(page.locator(".ant-select-dropdown:visible").getByText("远川智能", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByPlaceholder("开始日期", { exact: true }).click();
  await expect(page.locator(".ant-picker-dropdown:visible")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "筛选", exact: true }).click();
  await page.getByRole("button", { name: /列配置/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: /取消/ }).click();
  await page.screenshot({ path: resolve(screenshots, "projects-desktop.png"), fullPage: true, animations: "disabled" });
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await expect(notice.getByRole("link", { name: "报价审核（需签单）", exact: true })).toBeInViewport();
    await page.screenshot({ path: resolve(screenshots, `projects-${width}.png`), fullPage: true, animations: "disabled" });
  }
  await projectLink.focus();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/todos\/5$/);
  await expect(page.locator(".quotation-todo-workspace")).toBeVisible();
  await notice.getByRole("link", { name: "报价审核（需签单）", exact: true }).click();
  await expect(page).toHaveURL(/\/todos\/6$/);
  await expect(page.getByRole("button", { name: "上传文件", exact: true })).toBeVisible();
});

test("compact approval shows the real 405 error and never claims success", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/todos/5");
  const decision = page.getByRole("complementary", { name: "审核处理", exact: true });
  const approve = decision.getByRole("button", { name: "通过报价", exact: true });
  await expect(approve).toBeInViewport();
  await page.screenshot({ path: resolve(screenshots, "quotation-compact-desktop.png"), fullPage: true, animations: "disabled" });
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: resolve(screenshots, `quotation-compact-${width}.png`), fullPage: true, animations: "disabled" });
  }
  await page.setViewportSize({ width: 1366, height: 768 });
  const response = page.waitForResponse(response => response.request().method() === "POST" && response.url().includes("/api/"));
  await approve.click();
  expect((await response).status()).toBe(405);
  await expect(page.getByRole("alert").filter({ hasText: "视觉样板禁止业务写入" })).toBeVisible();
  // Ant's exiting loading icon can remain in the accessible name after rejection.
  await expect(decision.getByRole("button", { name: /通过报价$/ })).toBeEnabled();
  await page.getByText("处理记录", { exact: true }).click();
  await expect(page.getByText("暂无处理记录", { exact: true })).toBeVisible();
  await page.screenshot({ path: resolve(screenshots, "quotation-blocked-write.png"), fullPage: true, animations: "disabled" });
});

test("signing fields preserve mandatory validation and upload refusal", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/todos/6");
  const decision = page.getByRole("complementary", { name: "审核处理", exact: true });
  await expect(decision.getByRole("button", { name: "上传文件", exact: true })).toBeVisible();
  await page.screenshot({ path: resolve(screenshots, "quotation-signing-desktop.png"), fullPage: true, animations: "disabled" });
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: resolve(screenshots, `quotation-signing-${width}.png`), fullPage: true, animations: "disabled" });
  }
  await decision.getByRole("button", { name: "通过报价", exact: true }).click();
  await expect(page.getByText("请选择确认结果", { exact: true })).toBeVisible();
  await expect(page.getByText("请填写确认时间", { exact: true })).toBeVisible();
  await expect(page.getByText("请上传签单凭证", { exact: true })).toBeVisible();
  await decision.getByRole("button", { name: "退回报价", exact: true }).click();
  await expect(page.getByText("请填写退回原因", { exact: true })).toBeVisible();
  const response = page.waitForResponse(response => response.request().method() === "POST" && response.url().includes("/api/"));
  await decision.locator('input[type="file"]').setInputFiles({ name: "synthetic-evidence.txt", mimeType: "text/plain", buffer: Buffer.from("synthetic preview only") });
  expect((await response).status()).toBe(405);
  await expect(decision.getByText("视觉样板禁止业务写入", { exact: true })).toBeVisible();
});
