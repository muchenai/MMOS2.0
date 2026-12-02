import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { nexerpPreviewResponses } from "../fixtures/nexerp-preview";

const screenshots = resolve(import.meta.dirname, "../../../scratch/nexerp-samples/task1");

test.beforeEach(async ({ page }) => {
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== "GET") return route.fulfill({ status: 409, json: { detail: "视觉样板禁止写入" } });
    if (Object.hasOwn(nexerpPreviewResponses, path)) return route.fulfill({ json: nexerpPreviewResponses[path] });
    return route.fulfill({ status: 404, json: { detail: "未配置的合成接口" } });
  });
  await mkdir(screenshots, { recursive: true });
});

test("selected navigation visibly blends blue into cyan-blue on both menu surfaces", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/projects");
  await expect(page.getByRole("button", { name: "多语种客服语音质量评估", exact: true })).toBeVisible();
  const desktop = page.locator(".erp-sidebar .ant-menu-item-selected");
  await expect(desktop).toBeVisible();
  const hues = await desktop.evaluate(element =>
    (getComputedStyle(element).backgroundImage.match(/rgb\([^)]+\)/g) ?? []).map(stop => {
      const [r, g, b] = stop.match(/\d+/g)!.map(Number);
      const max = Math.max(r, g, b), delta = max - Math.min(r, g, b);
      if (delta === 0) return 0;
      const hue = max === r ? (g - b) / delta : max === g ? (b - r) / delta + 2 : (r - g) / delta + 4;
      return (hue * 60 + 360) % 360;
    }),
  );
  expect(hues).toHaveLength(2);
  expect(hues[0]).toBeGreaterThanOrEqual(215);
  expect(hues[0]).toBeLessThanOrEqual(240);
  expect(hues[1]).toBeGreaterThanOrEqual(185);
  expect(hues[1]).toBeLessThanOrEqual(205);
  expect(hues[0] - hues[1]).toBeGreaterThanOrEqual(20);
  const gradient = await desktop.evaluate(element => getComputedStyle(element).backgroundImage);
  await desktop.hover();
  await expect(desktop).toHaveCSS("background-image", gradient);
  await expect(desktop).toHaveCSS("color", "rgb(255, 255, 255)");
  await expect(desktop).toHaveCSS("animation-name", "none");
  await page.screenshot({ path: testInfo.outputPath("selected-gradient-desktop.png"), animations: "disabled" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "打开导航" }).click();
  const mobile = page.locator(".erp-mobile-navigation .ant-menu-item-selected");
  await expect(mobile).toHaveCSS("background-image", gradient);
  await expect(mobile).toHaveCSS("color", "rgb(255, 255, 255)");
  await page.screenshot({ path: testInfo.outputPath("selected-gradient-mobile.png"), animations: "disabled" });
});

test("layered shell stays decorative while project filters and keyboard navigation work", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/projects");
  await expect(page.getByRole("searchbox", { name: "搜索项目" })).toBeVisible();
  const atmosphere = page.locator(".erp-atmosphere");
  await expect(atmosphere).toHaveAttribute("aria-hidden", "true");
  await expect(atmosphere).toHaveCSS("pointer-events", "none");
  await expect(atmosphere).toHaveCSS("position", "absolute");
  await expect(atmosphere).toHaveCSS("background-image", /radial-gradient/);
  await expect(page.locator(".erp-topbar-ribbons")).toHaveCSS("background-image", /linear-gradient/);
  await expect(page.locator(".erp-topbar-ribbons")).toHaveCSS("pointer-events", "none");
  await expect(page.locator(".erp-topbar-ribbons")).toHaveCSS("animation-name", "erp-ribbon-reveal");
  await expect(page.locator(".erp-topbar-ribbons")).toHaveCSS("animation-iteration-count", "1");
  const revealSeconds = await page.locator(".erp-topbar-ribbons").evaluate(element => parseFloat(getComputedStyle(element).animationDuration));
  expect(revealSeconds).toBeGreaterThan(0);
  expect(revealSeconds).toBeLessThanOrEqual(1.2);
  const selected = page.locator(".erp-sidebar .ant-menu-item-selected");
  await expect(selected).toHaveCSS("background-image", /linear-gradient/);
  await expect(selected.locator(".erp-navigation-icon")).toHaveAttribute("aria-hidden", "true");
  // A flat backgroundColor check misses the brighter end of a gradient.
  const gradientContrasts = await selected.evaluate(element => {
    const luminance = (color: string) => color.match(/[\d.]+/g)!.slice(0, 3).map(Number).map(channel => {
      const value = channel / 255;
      return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    }).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    const style = getComputedStyle(element);
    const text = luminance(style.color);
    return (style.backgroundImage.match(/rgb\([^)]+\)/g) ?? []).map(stop => {
      const background = luminance(stop);
      return (Math.max(text, background) + 0.05) / (Math.min(text, background) + 0.05);
    });
  });
  expect(gradientContrasts).toHaveLength(2);
  for (const contrast of gradientContrasts) expect(contrast).toBeGreaterThanOrEqual(4.5);
  await page.getByRole("button", { name: "筛选", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "项目状态", exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "客户", exact: true }).click();
  await expect(page.locator(".ant-select-dropdown:visible").getByText("远川智能", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByPlaceholder("开始日期", { exact: true }).click();
  await expect(page.locator(".ant-picker-dropdown:visible")).toBeVisible();
  await page.keyboard.press("Escape");
  const filters = page.getByRole("dialog", { name: "筛选项目" });
  await filters.getByRole("button", { name: "应用筛选" }).click();
  await expect(filters).toBeHidden();
  await page.getByRole("button", { name: /列配置/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: /取消/ }).click();
  const user = page.getByRole("button", { name: "陈宁的个人菜单" });
  await user.focus();
  await user.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "退出登录" })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.mouse.move(1000, 90);
  await page.screenshot({ path: resolve(screenshots, "projects-desktop.png"), fullPage: true, animations: "disabled" });
  await page.getByRole("link", { name: "跳至主要内容" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#main-content")).toBeFocused();
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.getByRole("button", { name: "筛选", exact: true }).click();
    await expect(page.getByRole("combobox", { name: "项目状态", exact: true })).toBeVisible();
    await filters.getByRole("button", { name: "应用筛选" }).click();
    await expect(filters).toBeHidden();
    await page.screenshot({ path: resolve(screenshots, `projects-${width}.png`), fullPage: true, animations: "disabled" });
  }
  await page.getByRole("button", { name: "打开导航" }).click();
  const mobile = page.getByRole("navigation", { name: "移动端导航" });
  await expect(mobile.getByRole("menuitem", { name: "项目主库", exact: true })).toBeVisible();
  await mobile.getByRole("menuitem", { name: "项目主库", exact: true }).click();
  await expect(mobile).not.toBeVisible();
  await page.getByRole("button", { name: "多语种客服语音质量评估", exact: true }).click();
  await expect(page).toHaveURL(/\/projects\/12$/);
});

for (const signing of [false, true]) test(`quotation keeps distinct surfaces and original validation (signing=${signing})`, async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto(`/todos/${signing ? 6 : 5}`);
  const workspace = page.locator(".quotation-todo-workspace");
  await expect(workspace).toBeVisible();
  const decision = page.getByRole("complementary", { name: "审核处理", exact: true });
  await expect(decision).toHaveCSS("background-image", "none");
  const approve = decision.getByRole("button", { name: "通过报价", exact: true });
  if (signing) await approve.scrollIntoViewIfNeeded();
  await expect(approve).toBeInViewport();
  await expect(page.getByRole("region", { name: "本次提交资料", exact: true }).getByText("2.123456", { exact: true })).toBeVisible();
  await page.screenshot({ path: resolve(screenshots, `quotation-${signing ? "signing" : "compact"}-desktop.png`), fullPage: true, animations: "disabled" });
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: resolve(screenshots, `quotation-${signing ? "signing" : "compact"}-${width}.png`), fullPage: true, animations: "disabled" });
  }
  await decision.getByRole("button", { name: "退回报价", exact: true }).click();
  await expect(page.getByText("请填写退回原因", { exact: true })).toBeVisible();
  await expect(decision.getByLabel("确认时间（北京时间）")).toHaveCount(0);
  const submitted = page.waitForRequest(request => request.method() === "POST" && request.url().includes("/review"));
  await approve.click();
  const body = (await submitted).postDataJSON();
  expect(body).toMatchObject({ decision: "APPROVE" });
  expect(body).not.toHaveProperty("signing_file_id");
  await expect(decision.getByRole("alert")).toContainText("视觉样板禁止写入");
});

test("reduced motion preserves the complete static atmosphere and focused controls", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/projects");
  await expect(page.locator(".erp-topbar-ribbons")).toHaveCSS("animation-name", "none");
  await expect(page.locator(".erp-atmosphere")).toHaveCSS("background-image", /radial-gradient/);
  await page.getByRole("button", { name: "筛选", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("combobox", { name: "项目状态", exact: true })).toBeVisible();
  await page.screenshot({ path: resolve(screenshots, "projects-reduced-motion.png"), fullPage: true, animations: "disabled" });
});
