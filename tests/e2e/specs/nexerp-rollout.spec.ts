import { expect, test, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { pearlBlueApi, syntheticName } from "../fixtures/pearl-blue";
import { nexerpRolloutResponses } from "../fixtures/nexerp-rollout";

const screenshots = resolve(import.meta.dirname, "../../../scratch/nexerp-rollout/task1");

async function installApi(page: Page) {
  const control = await pearlBlueApi(page);
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === "GET" && Object.hasOwn(nexerpRolloutResponses, path)) return route.fulfill({ json: nexerpRolloutResponses[path] });
    return route.fallback();
  });
  await mkdir(screenshots, { recursive: true });
  return control;
}

// These computed styles catch an actual screen omitted from the shared rollout.
// Interaction checks precede appearance checks; the real routed component renders.
for (const family of ["trials", "requirement", "people", "todo", "finance", "permissions", "sync"] as const) {
  test(`shared reading surfaces reach the real ${family} page`, async ({ page }) => {
    const control = await installApi(page);
    await page.setViewportSize({ width: 1440, height: 1000 });
    let surface = page.locator(".erp-table-region");
    if (family === "trials") {
      await page.goto("/trials");
      surface = page.getByRole("region", { name: "试标管理表格区" });
      await expect(page.getByRole("searchbox", { name: "搜索试标" })).toBeVisible();
      await expect(page.getByText("合成试标项目", { exact: true })).toBeVisible();
      const inProgress = page.getByRole("tab", { name: "试标中", exact: true });
      await inProgress.click();
      await expect(inProgress).toHaveAttribute("aria-selected", "true");
    } else if (family === "requirement") {
      await page.goto("/requirements/new");
      await expect(page.getByRole("heading", { name: "创建需求", exact: true })).toBeVisible();
      await page.getByRole("button", { name: "识别填充", exact: true }).click();
      await expect(page.getByText("请填写原始需求", { exact: true })).toBeVisible();
      await page.getByRole("textbox", { name: /需求名称/ }).fill("合成需求录入");
      await expect(page.getByRole("textbox", { name: /需求名称/ })).toHaveValue("合成需求录入");
      surface = page.locator("form section").filter({ has: page.getByRole("heading", { name: "客户与需求", exact: true }) }).locator("..");
    } else if (family === "people") {
      await page.goto("/people");
      await expect(page.getByRole("heading", { name: "人员主库", exact: true })).toBeVisible();
      await expect(page.getByText(syntheticName, { exact: true })).toBeVisible();
      await page.getByRole("searchbox", { name: "搜索人员", exact: true }).fill("合成");
      await page.getByRole("searchbox", { name: "搜索人员", exact: true }).press("Enter");
    } else if (family === "todo") {
      await page.goto("/todos/8");
      await expect(page.getByRole("heading", { name: "合成立项审核", exact: true })).toBeVisible();
      await page.getByRole("button", { name: "退回申请", exact: true }).click();
      await expect(page.getByText("请填写退回原因", { exact: true })).toBeVisible();
      surface = page.getByRole("complementary", { name: "审核处理", exact: true });
    } else if (family === "finance") {
      await page.goto("/invoices");
      await page.getByRole("tab", { name: "发票", exact: true }).click();
      surface = page.getByRole("region", { name: "开票", exact: true }).locator(".erp-scroll-list-body");
      await expect(page.getByText("SYNTH-INV-002", { exact: true })).toBeVisible();
      await page.getByPlaceholder("搜索台账", { exact: true }).fill("SYNTH");
      await page.getByPlaceholder("搜索台账", { exact: true }).press("Enter");
    } else if (family === "permissions") {
      await page.goto("/permissions?tab=roles");
      await expect(page.getByRole("tab", { name: "角色管理", selected: true })).toBeVisible();
      await page.getByRole("button", { name: "新建角色", exact: true }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await page.getByRole("dialog").getByRole("button", { name: /取\s*消/ }).click();
    } else {
      await page.goto("/directory-sync");
      await expect(page.getByRole("heading", { name: "飞书同步中心", exact: true })).toBeVisible();
      await expect(page.getByText("暂无同步来源", { exact: true })).toBeVisible();
      await page.getByRole("button", { name: "配置", exact: true }).click();
      await page.getByRole("tab", { name: "审批映射", exact: true }).click();
      await expect(page.getByRole("tab", { name: "审批映射", exact: true })).toHaveAttribute("aria-selected", "true");
      await expect(page.getByText("暂无同步来源", { exact: true })).toBeVisible();
    }
    if (family === "requirement" || family === "todo") {
      await expect(surface).toHaveCSS("background-color", "rgb(255, 255, 255)");
    } else {
      await expect(surface).toHaveCSS("background-image", /linear-gradient/);
    }
    for (const width of [1440, 1366, 720, 390, 320]) {
      await page.setViewportSize({ width, height: width >= 720 ? 1000 : 844 });
      const layout = await page.evaluate(() => ({
        width: document.documentElement.scrollWidth,
        overflowing: [...document.querySelectorAll("main *")].filter(node => node.getBoundingClientRect().right > innerWidth && getComputedStyle(node).position !== "absolute").slice(0, 12).map(node => ({ tag: node.tagName, class: node.className, right: node.getBoundingClientRect().right, width: getComputedStyle(node).width, minWidth: getComputedStyle(node).minWidth })),
      }));
      expect(layout.width, JSON.stringify(layout.overflowing)).toBeLessThanOrEqual(width);
      if (family === "finance") {
        for (const name of ["上一页", "下一页"]) {
          const bounds = await surface.getByRole("listitem", { name, exact: true }).boundingBox();
          expect(bounds!.x + bounds!.width, `${name} remains inside the viewport`).toBeLessThanOrEqual(width);
        }
      }
      await page.screenshot({ path: resolve(screenshots, `${family}-${width}.png`), fullPage: true, animations: "disabled" });
    }
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect(page.locator(".erp-topbar-ribbons")).toHaveCSS("animation-name", "none");
    expect(control.unexpected).toEqual([]);
    expect(control.errors).toEqual([]);
  });
}

test("login uses the same atmosphere while retaining SSO without status-check controls", async ({ page }) => {
  await mkdir(screenshots, { recursive: true });
  await page.route("**/api/v1/iam/session", route => route.fulfill({ json: { authenticated: false, configured: true, sso_enabled: true } }));
  await page.goto("/");
  await expect(page.getByRole("button", { name: "使用飞书登录", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "使用飞书登录", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "重新检查登录状态" })).toHaveCount(0);
  await expect(page.getByText("正在检查登录状态")).toHaveCount(0);
  await expect(page.locator(".login-page")).toHaveCSS("background-image", /radial-gradient/);
  await expect(page.locator(".login-card")).toHaveCSS("background-image", /linear-gradient/);
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: resolve(screenshots, `login-${width}.png`), animations: "disabled" });
  }
});
