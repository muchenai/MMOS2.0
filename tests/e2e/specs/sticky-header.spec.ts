import { expect, test } from "@playwright/test";
import { legacyCapabilities, requirementFixture } from "../../../apps/web-admin/src/test/fixtures";
import { nexerpPreviewResponses } from "../fixtures/nexerp-preview";

test.beforeEach(async ({ page }) => {
  const requirements = Array.from({ length: 20 }, (_, index) => ({
    ...requirementFixture,
    id: index + 1,
    requirement_code: `SYNTH-${index + 1}`,
    name: `吸顶验证需求 ${index + 1}`,
    customer_name: "合成客户",
    customer_code: "KH-SYNTH",
  }));
  await page.route("**/api/v1/**", async route => {
    if (route.request().method() !== "GET") {
      return route.fulfill({ status: 405, json: { detail: "只读布局测试" } });
    }
    const path = new URL(route.request().url()).pathname;
    const json = path.endsWith("/iam/session")
      ? { authenticated: true, configured: true, user: { id: 1, display_name: "测试 PMO", employee_no: "SYNTH001", permissions: [] } }
      : path.endsWith("/capabilities")
        ? { ...legacyCapabilities, can_view_projects: true, manage_all_projects: true }
        : path.endsWith("/todos/count") ? { count: 2 }
        : path.endsWith("/requirements") ? { count: requirements.length, items: requirements }
        : { count: 0, items: [] };
    await route.fulfill({ json });
  });
});

for (const reducedMotion of ["no-preference", "reduce"] as const) for (const scenario of [
  { name: "desktop", width: 1440, height: 900, collapsed: false },
  { name: "collapsed-sidebar", width: 1440, height: 900, collapsed: true },
  { name: "mobile", width: 375, height: 812, collapsed: false },
  { name: "mobile-landscape", width: 740, height: 390, collapsed: false },
]) {
  test(`shared header stays reachable during page scroll (${scenario.name}, ${reducedMotion})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: scenario.width, height: scenario.height });
    await page.emulateMedia({ reducedMotion });
    await page.goto("/requirements");
    await expect(page.getByRole("button", { name: "吸顶验证需求 20", exact: true })).toBeAttached();
    if (scenario.collapsed) {
      await page.getByRole("button", { name: "折叠侧栏", exact: true }).click();
      await expect(page.locator(".erp-sidebar")).toHaveCSS("width", "72px");
    }

    const header = page.locator(".erp-topbar");
    const main = page.locator("#main-content");
    const originalHeader = await header.boundingBox();
    expect(originalHeader).not.toBeNull();
    expect((await main.boundingBox())!.y).toBeGreaterThanOrEqual(originalHeader!.height);
    await page.evaluate(() => window.scrollTo({ top: 500, behavior: "instant" }));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(400);
    await expect.poll(async () => (await header.boundingBox())!.y).toBeCloseTo(0, 0);
    await expect.poll(async () => (await main.boundingBox())!.y).toBeLessThan(0);
    const scrolledHeader = (await header.boundingBox())!;
    expect(scrolledHeader.height).toBe(originalHeader!.height);
    expect(scrolledHeader.x).toBe(originalHeader!.x);
    expect(scrolledHeader.width).toBe(originalHeader!.width);
    expect(await header.evaluate(element => {
      const box = element.getBoundingClientRect();
      return element.contains(document.elementFromPoint(box.x + box.width / 2, box.bottom - 2));
    })).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(scenario.width);
    await page.screenshot({ path: testInfo.outputPath(`sticky-${scenario.name}.png`), animations: "disabled" });

    const userMenu = page.getByRole("button", { name: "测试 PMO的个人菜单" });
    await userMenu.focus();
    await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("menuitem", { name: "个人中心", exact: true })).toBeInViewport();
    await expect(page.getByRole("menuitem", { name: "退出登录", exact: true })).toBeInViewport();
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(500);
    await page.screenshot({ path: testInfo.outputPath(`sticky-menu-${scenario.name}.png`), animations: "disabled" });
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menuitem", { name: "个人中心", exact: true })).not.toBeVisible();

    if (scenario.width < 768) {
      await page.getByRole("button", { name: "打开导航" }).click();
      const drawer = page.locator(".erp-mobile-navigation");
      const close = drawer.locator(".ant-drawer-close");
      await expect(close).toBeInViewport();
      expect(await close.evaluate(element => {
        const box = element.getBoundingClientRect();
        return element.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
      })).toBe(true);
      await close.click();
      await expect(page.getByRole("navigation", { name: "移动端导航" })).not.toBeVisible();
    }

    await page.getByRole("link", { name: "跳至主要内容" }).focus();
    await page.keyboard.press("Enter");
    await expect(main).toBeFocused();
    expect((await main.boundingBox())!.y).toBeGreaterThanOrEqual((await header.boundingBox())!.height - 1);
    await page.getByRole("button", { name: "待办，2 项待处理", exact: true }).click();
    await expect(page).toHaveURL(/\/todos$/);
  });
}

for (const [path, selector] of [
  ["/requirements/new", ".requirement-source-panel"],
  ["/todos/5", ".review-decision--compact"],
] as const) {
  test(`existing sticky panel clears the shared header on ${path}`, async ({ page }) => {
    await page.route("**/api/v1/**", async route => {
      const endpoint = new URL(route.request().url()).pathname;
      if (route.request().method() !== "GET" || !Object.hasOwn(nexerpPreviewResponses, endpoint)) return route.fallback();
      const response = nexerpPreviewResponses[endpoint];
      if (endpoint.endsWith("/todos/5")) {
        const task = response as { submitted_snapshot: Record<string, unknown> };
        return route.fulfill({ json: { ...task, submitted_snapshot: {
          ...task.submitted_snapshot,
          project_plan: Array.from({ length: 24 }, (_, i) => `合成计划第 ${i + 1} 项：保留实际提交内容与审核操作。`).join("\n"),
        } } });
      }
      return route.fulfill({ json: response });
    });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(path);
    const panel = page.locator(selector);
    await expect(panel).toBeVisible();
    await page.evaluate(() => window.scrollTo({ top: 500, behavior: "instant" }));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(400);
    const headerBottom = (await page.locator(".erp-topbar").boundingBox())!.height;
    await expect.poll(async () => (await panel.boundingBox())!.y).toBeGreaterThanOrEqual(headerBottom + 20);
    expect(await panel.locator("h2, h4").first().evaluate(element => {
      const box = element.getBoundingClientRect();
      return element.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
    })).toBe(true);
  });
}
