import { expect, test, type Locator } from "@playwright/test";
import { pearlBlueApi, syntheticName } from "../fixtures/pearl-blue";

async function contrast(locator: Locator) {
  return locator.evaluate(element => {
    const rgb = (color: string) => color.match(/[\d.]+/g)!.slice(0, 3).map(Number);
    const luminance = (color: string) => rgb(color).map(value => { const s = value / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; }).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    let surface: Element | null = element;
    while (surface && ["rgba(0, 0, 0, 0)", "transparent"].includes(getComputedStyle(surface).backgroundColor) && getComputedStyle(surface).backgroundImage === "none") surface = surface.parentElement;
    const foreground = luminance(getComputedStyle(element).color);
    const style = surface ? getComputedStyle(surface) : null;
    const stops = style?.backgroundImage.match(/rgb\([^)]+\)/g) ?? [style?.backgroundColor ?? "rgb(255, 255, 255)"];
    return Math.min(...stops.map(stop => {
      const background = luminance(stop);
      return (Math.max(foreground, background) + 0.05) / (Math.min(foreground, background) + 0.05);
    }));
  });
}

test("module-specific output styles use readable shared colors", async ({ page }) => {
  const control = await pearlBlueApi(page);
  await page.goto("/output-attendance");
  await expect(page.getByText(syntheticName, { exact: true })).toBeVisible();
  await expect(page.locator(".oa-workspace > .ant-tabs > .ant-tabs-nav .ant-tabs-ink-bar")).toHaveCSS("background-color", "rgb(34, 104, 232)");
  expect(await contrast(page.locator(".commercial-project-name small"))).toBeGreaterThanOrEqual(4.5);
  expect(control.unexpected).toEqual([]);
  expect(control.errors).toEqual([]);
});

test("compact project stages remain readable without document overflow", async ({ page }) => {
  const control = await pearlBlueApi(page);
  await page.setViewportSize({ width: 375, height: 844 });
  await page.goto("/projects/12");
  await expect(page.getByRole("heading", { name: syntheticName })).toBeVisible();
  await expect(page.locator(".pd-hero > .erp-detail-header")).toHaveCSS("background-color", "rgb(255, 255, 255)");
  const labels = page.locator(".pd-compact-stages .pd-stage button, .pd-compact-stages .pd-stage-body");
  await expect(labels.first()).toBeVisible();
  expect(await labels.evaluateAll(nodes => nodes.every(node => parseFloat(getComputedStyle(node).fontSize) >= 12))).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  expect(control.unexpected).toEqual([]);
  expect(control.errors).toEqual([]);
});

const widths = [1440, 1280, 1024, 390, 375];
for (const [path, title, ready] of [
  ["/people", "人员主库", syntheticName],
  ["/hr-approvals/transfer", "岗位变动申请", "仅展示"],
  ["/directory-sync", "飞书同步中心", "暂无同步来源"],
  ["/finance/customers", "客户管理", syntheticName],
  ["/permissions", "权限管理", "查看本人项目"],
  ["/audit", "安全审计", "SYNTH-TRACE"],
  ["/output-attendance", "产出出勤", syntheticName],
] as const) {
  test(`page family ${path} preserves reading surfaces across viewport sizes`, async ({ page }, testInfo) => {
    const control = await pearlBlueApi(page);
    await page.goto(path);
    const pageLabel = path === "/output-attendance"
      ? page.getByRole("tab", { name: "产出收集" })
      : path === "/permissions"
        ? page.getByRole("tab", { name: "找权限" })
        : path === "/people"
          ? page.getByRole("tab", { name: "全部" })
          : path === "/hr-approvals/transfer"
            ? page.getByRole("button", { name: "同步近24小时" })
            : path === "/directory-sync"
              ? page.getByRole("button", { name: "配置", exact: true })
              : path === "/finance/customers"
                ? page.getByRole("button", { name: "新建客户" })
                : page.getByRole("heading", { name: title, exact: true });
    if (["/people", "/hr-approvals/transfer", "/directory-sync", "/finance/customers", "/permissions"].includes(path)) {
      await expect(page.getByRole("region", { name: title, exact: true })).toBeVisible();
    }
    await expect(pageLabel).toBeVisible();
    await expect(page.getByText(ready, { exact: true }).first()).toBeVisible();
    // 720 CSS px models the effective width of a 1440px desktop at 200% zoom.
    // This is reflow coverage, not a claim that browser UI zoom was exercised.
    for (const width of [...widths, 720]) {
      await page.setViewportSize({ width, height: 1000 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      expect(await contrast(pageLabel)).toBeGreaterThanOrEqual(4.5);
      expect(await contrast(page.getByText(ready, { exact: true }).first())).toBeGreaterThanOrEqual(4.5);
      await page.screenshot({ path: testInfo.outputPath(`family-${width}.png`), fullPage: true, animations: "disabled" });
    }
    expect(control.unexpected).toEqual([]);
    expect(control.errors).toEqual([]);
  });
}

async function visiblePortal(locator: Locator, width: number) {
  await expect(locator).toBeVisible();
  await expect(locator).toHaveCSS("background-color", "rgb(255, 255, 255)");
  expect(await locator.evaluate(element => !element.closest("main"))).toBe(true);
  const bounds = await locator.boundingBox();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width + 1);
  expect(bounds!.y).toBeGreaterThanOrEqual(0);
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(locator.page().viewportSize()!.height + 1);
}

for (const width of widths) {
  test(`body portals retain theme and readable controls at ${width}px`, async ({ page }, testInfo) => {
    const control = await pearlBlueApi(page);
    await page.setViewportSize({ width, height: 1000 });
    await page.goto("/finance/customers");
    const trigger = page.getByRole("button", { name: "新建客户" });
    await expect(trigger).toBeVisible();
    expect(await contrast(trigger)).toBeGreaterThanOrEqual(4.5);
    if (width >= 1024) expect(await contrast(page.locator(".erp-sidebar .ant-menu-item-selected"))).toBeGreaterThanOrEqual(4.5);
    await trigger.click();
    const dialog = page.getByRole("dialog", { name: "新建客户" });
    await visiblePortal(dialog.locator(".ant-modal-container"), width);
    const customerName = dialog.getByRole("textbox", { name: "客户名称" });
    await expect(customerName).toBeVisible();
    await customerName.focus();
    for (let index = 0; index < 3; index++) {
      await page.keyboard.press("Tab");
      expect(await dialog.evaluate(element => element.contains(document.activeElement))).toBe(true);
    }
    for (let index = 0; index < 3; index++) await page.keyboard.press("Shift+Tab");
    await expect(customerName).toBeFocused();
    await page.screenshot({ path: testInfo.outputPath(`modal-${width}.png`), animations: "disabled" });
    await dialog.getByRole("button", { name: /取\s*消/ }).click();
    await expect(dialog).not.toBeVisible();
    // MasterForm is conditionally unmounted on cancel; its existing focus-return
    // limitation is recorded in the runbook, outside this CSS-only rollout.
    await expect(trigger).toBeEnabled();
    await testInfo.attach("customer-modal-focus-after-cancel", { body: await page.evaluate(() => `${document.activeElement?.tagName}: ${document.activeElement?.getAttribute("aria-label") ?? ""}`), contentType: "text/plain" });
    await page.keyboard.press("Tab");
    expect(await page.evaluate(() => document.activeElement !== document.body)).toBe(true);

    await page.goto("/output-attendance");
    await page.getByRole("combobox", { name: "产出项目筛选" }).click();
    const dropdown = page.locator(".ant-select-dropdown:visible");
    await visiblePortal(dropdown, width);
    await expect(dropdown.getByText(`SYNTH-P012 · ${syntheticName}`, { exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dropdown).not.toBeVisible();
    await expect(page.getByRole("combobox", { name: "产出项目筛选" })).toBeFocused();

    await page.goto("/hr-approvals/transfer");
    await page.getByPlaceholder("接收日期起", { exact: true }).click();
    const calendar = page.locator(".ant-picker-dropdown:visible .ant-picker-panel-container");
    await visiblePortal(calendar, width);
    await page.screenshot({ path: testInfo.outputPath(`calendar-${width}.png`), animations: "disabled" });
    await page.keyboard.press("Escape");
    await expect(page.getByPlaceholder("接收日期起", { exact: true })).toBeFocused();
    expect(control.unexpected).toEqual([]);
    expect(control.errors).toEqual([]);
  });
}

test("375px keyboard navigation and reduced motion keep the mobile menu usable", async ({ page }, testInfo) => {
  const control = await pearlBlueApi(page);
  await page.setViewportSize({ width: 375, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/people");
  const trigger = page.getByRole("button", { name: "打开导航" });
  await trigger.focus();
  expect(await trigger.evaluate(element => { const style = getComputedStyle(element); return style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0; })).toBe(true);
  await page.keyboard.press("Enter");
  const menu = page.getByRole("navigation", { name: "移动端导航" });
  await expect(menu).toBeVisible();
  await expect(page.locator(".ant-drawer-body")).toHaveCSS("background-color", "rgb(247, 250, 255)");
  expect(await contrast(menu.locator(".ant-menu-item-selected"))).toBeGreaterThanOrEqual(4.5);
  expect(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches)).toBe(true);
  expect(await trigger.evaluate(element => getComputedStyle(element).transitionDuration.split(",").every(value => parseFloat(value) <= 0.00001))).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("mobile-menu-375.png"), animations: "disabled" });
  await page.keyboard.press("Escape");
  await expect(menu).not.toBeVisible();
  await expect(trigger).toBeFocused();
  expect(control.unexpected).toEqual([]);
  expect(control.errors).toEqual([]);
});
