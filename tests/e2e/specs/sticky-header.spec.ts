import { expect, test } from "@playwright/test";
import { legacyCapabilities, projectFixture, requirementFixture } from "../../../apps/web-admin/src/test/fixtures";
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

test("project fixed columns cannot cover any part of the shared header", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route("**/api/v1/annotation-projects/projects?*", route => route.fulfill({ json: {
    count: 20,
    items: Array.from({ length: 20 }, (_, index) => ({ ...projectFixture,
      project_id: index + 1, project_code: `HEADER-${index + 1}`, project_name: `固定列验证 ${index + 1}`,
    })),
  } }));
  await page.goto("/projects");
  await expect(page.getByText("固定列验证 20", { exact: true })).toBeAttached();
  await page.evaluate(() => window.scrollTo({ top: 500, behavior: "instant" }));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(500);
  const header = page.locator(".erp-topbar");
  const uncovered = await header.evaluate(element => {
    const box = element.getBoundingClientRect();
    return [20, 100, 220, 350, box.width / 2, box.width - 30].map(offset => {
      const hit = document.elementFromPoint(box.left + offset, box.top + box.height / 2);
      return { offset, coveredBy: hit?.tagName, clear: element.contains(hit) };
    });
  });
  expect(uncovered.filter(point => !point.clear)).toEqual([]);
});

test("recruitment filters and column headers stay visible when the filters wrap", async ({ page }) => {
  const items = Array.from({ length: 20 }, (_, index) => ({
    id: index + 1, ownership_name: "模拟项目", position_name: "数据复核员", headcount: 2,
    status: "RECRUITING", form: { priority: "常规招聘" }, capabilities: {}, deliveries: [],
  }));
  await page.route("**/api/v1/hr/recruitment-requests/options", route => route.fulfill({
    json: { capabilities: {}, hr_people: [] },
  }));
  await page.route("**/api/v1/hr/recruitment-requests?*", route => route.fulfill({
    json: { total: items.length, items },
  }));
  await page.setViewportSize({ width: 1920, height: 800 });
  await page.goto("/recruitment-requests");
  await expect(page.getByRole("button", { name: "#20", exact: true })).toBeAttached();
  const filters = page.getByRole("search", { name: "招聘提报筛选" });
  const nav = page.locator(".erp-topbar");
  const column = page.getByRole("columnheader", { name: "提报编号" });
  const initialHeight = (await filters.boundingBox())!.height;
  await page.evaluate(() => window.scrollTo({ top: 400, behavior: "instant" }));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(200);
  for (const width of [1920, 1024]) {
    await page.setViewportSize({ width, height: 800 });
    if (width === 1024) await expect.poll(async () => (await filters.boundingBox())!.height).toBeGreaterThan(initialHeight);
    await expect.poll(async () => {
      const [bar, panel, heading] = await Promise.all([nav.boundingBox(), filters.boundingBox(), column.boundingBox()]);
      return Math.max(Math.abs(panel!.y - bar!.y - bar!.height), Math.abs(heading!.y - panel!.y - panel!.height));
    }).toBeLessThanOrEqual(1);
  }
  await filters.getByRole("combobox", { name: "业务状态" }).click();
  await expect(page.getByRole("listbox")).toBeAttached();
});

for (const [path, endpoint] of [
  ["/applications", "applications/candidates"],
  ["/quotations", "quotations"],
  ["/trials", "trials"],
  ["/output-attendance", "output-workspace"],
] as const) {
  test(`scrolling table stays below navigation on ${path}`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.route("**/api/v1/**", async route => {
      const url = new URL(route.request().url());
      if (route.request().method() !== "GET" || !Object.hasOwn(nexerpPreviewResponses, url.pathname)) return route.fallback();
      const response = nexerpPreviewResponses[url.pathname];
      if (url.pathname === `/api/v1/annotation-projects/${endpoint}`) {
        const data = response as { items: Record<string, unknown>[] };
        return route.fulfill({ json: { ...data, count: 20, items: Array.from({ length: 20 }, (_, index) => ({
          ...data.items[0], id: index + 1, project_id: index + 1, trial_id: index + 1,
          row_key: `header-${index}`, project_name: `导航层级验证 ${index + 1}`,
        })) } });
      }
      return route.fulfill({ json: response });
    });
    await page.goto(path);
    await expect(page.getByText("导航层级验证 20", { exact: true })).toBeAttached();
    await page.evaluate(() => window.scrollTo({ top: 300, behavior: "instant" }));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(300);
    expect(await page.locator(".erp-topbar").evaluate(element => {
      const box = element.getBoundingClientRect();
      // Probe both fixed edges as well as the breadcrumb area, not only the center.
      return [20, 100, 220, 350, box.width / 2, box.width - 30].every(offset =>
        element.contains(document.elementFromPoint(box.left + offset, box.top + box.height / 2)));
    })).toBe(true);
  });
}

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
    const statusTabs = page.getByRole("tablist").filter({ has: page.getByRole("tab", { name: "全部需求", exact: true }) });
    const column = page.getByRole("columnheader", { name: "需求 ID", exact: true });
    const firstRow = page.getByRole("row").filter({ has: page.getByRole("button", { name: "吸顶验证需求 1", exact: true }) });
    const initialColumn = (await column.boundingBox())!;
    expect((await statusTabs.boundingBox())!.y).toBeGreaterThan(originalHeader!.height);
    expect((await firstRow.boundingBox())!.y).toBeGreaterThanOrEqual(initialColumn.y + initialColumn.height - 1);
    await page.evaluate(() => window.scrollTo({ top: 500, behavior: "instant" }));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(400);
    await expect.poll(async () => (await header.boundingBox())!.y).toBeCloseTo(0, 0);
    await expect.poll(async () => (await main.boundingBox())!.y).toBeLessThan(0);
    const scrolledHeader = (await header.boundingBox())!;
    const filters = page.getByRole("search", { name: "需求列表筛选" });
    const pinFilters = scenario.name !== "mobile-landscape";
    await expect(filters).toHaveAttribute("data-sticky-layer", pinFilters ? "pinned" : "flow");
    if (pinFilters)
      await expect.poll(async () => Math.abs((await filters.boundingBox())!.y - scrolledHeader.height)).toBeLessThanOrEqual(1);
    await expect.poll(async () => {
      const filterHeight = pinFilters ? (await filters.boundingBox())!.height : 0;
      return Math.abs((await statusTabs.boundingBox())!.y - scrolledHeader.height - filterHeight);
    }).toBeLessThanOrEqual(1);
    await expect.poll(async () => {
      const tabs = (await statusTabs.boundingBox())!;
      return Math.abs((await column.boundingBox())!.y - tabs.y - tabs.height);
    }).toBeLessThanOrEqual(1);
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
  ["/requirements/new", "main aside:has(h2:text-is('原文识别'))"],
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
    const overlap = await panel.locator("h2, h4").first().evaluate(element => {
      const box = element.getBoundingClientRect();
      const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
      return element.contains(hit) ? null : { coveredBy: hit?.className, top: box.top, left: box.left };
    });
    expect(overlap).toBeNull();
  });
}
