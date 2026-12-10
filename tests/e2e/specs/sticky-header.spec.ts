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
  await page.route("**/api/v1/annotation-projects/capabilities", route => route.fulfill({
    json: {
      ...legacyCapabilities,
      can_view_projects: true,
      manage_all_projects: true,
      operations: { "hr.view_recruitment_requests": true },
    },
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
  const column = page.getByRole("columnheader", { name: "需求ID" });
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

test("workbench weekly report list fixed columns stay below sticky tabs, filters, toolbars, and column headers", async ({ page }, testInfo) => {
  const reports = Array.from({ length: 20 }, (_, index) => ({
    id: index + 1,
    project_id: index + 101,
    project_name: `周报吸顶验证项目 ${index + 1}`,
    project_code: `ZJ2026120${String(index + 1).padStart(3, "0")}`,
    pm_id: 9,
    pm_name: "何贵杰",
    week_start: "2026-12-04",
    week_end: "2026-12-10",
    first_submitted_at: "2026-12-07T08:00:00Z",
    updated_at: "2026-12-07T08:00:00Z",
    version: 1,
    comment_version: 0,
    checked_quantity: "120",
    subsidy: "0",
    extra_cost: "0",
    deviation: "无偏差",
    measures: "正常推进",
    plan_quantity: null,
    staffing_plan: "",
    remarks: "",
    pmo_comment: "",
    can_edit: true,
    can_comment: false,
    confirmation_status: "CONFIRMED",
    calculation_status: "SUCCEEDED",
    computed_at: "2026-12-07T08:05:00Z",
    input_version: 1,
    calculated_version: 1,
    baseline_version: "MMOS1.0-WEEKLY-20261204-V1",
    automatic_quantity: "120",
    output_value: "18150.94",
    total_cost: "11478.86",
    profit: "6672.08",
    profit_margin: "0.3676",
    quantity_unit: "件",
    reference_unit: "件",
    inclusion_reasons: [],
    scope_issues: [],
    issues: [],
    audit: [],
    metrics: [],
    lookups: {},
    financial_summary: null,
  }));
  await page.route("**/api/v1/annotation-projects/operations/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/operations/capabilities")) {
      return route.fulfill({ json: { can_view: true, can_view_cash: false, scope: "all", can_submit: true, current_week_start: "2026-12-04" } });
    }
    if (path.endsWith("/operations/projects")) {
      return route.fulfill({ json: { total: 1, items: [{ id: 101, name: "周报吸顶验证项目 1", code: "ZJ2026120001", pm_id: 9, pm_name: "何贵杰", managers: [{ id: 9, name: "何贵杰" }] }] } });
    }
    if (path.endsWith("/operations/reports")) {
      return route.fulfill({ json: { total: reports.length, items: reports } });
    }
    if (path.endsWith("/operations/unsubmitted")) {
      return route.fulfill({ json: { total: 0, items: [] } });
    }
    return route.fulfill({ json: { total: 0, items: [] } });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/workbench?tab=reports");
  await expect(page.getByRole("button", { name: "周报吸顶验证项目 20", exact: true })).toBeAttached();

  await page.evaluate(() => window.scrollTo({ top: 480, behavior: "instant" }));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(350);
  await page.screenshot({ path: testInfo.outputPath("weekly-report-list-scrolled.png"), animations: "disabled" });

  // Probe the exact fixed-left column x-band (where Ant Design fixed cells previously escaped over tabs/filters/headers).
  for (const [label, locator] of [
    ["topbar", page.locator(".erp-topbar")],
    ["primary-tabs", page.locator(".operating-primary-tabs > .ant-tabs-nav")],
    ["operating-filters", page.locator(".operating-filters")],
    ["weekly-list-controls", page.locator(".weekly-list-controls")],
    ["weekly-report-toolbar", page.locator(".weekly-report-toolbar")],
    ["table-sticky-header", page.locator(".weekly-report-list .ant-table-sticky-holder")],
  ] as const) {
    const blocked = await locator.evaluate(element => {
      const box = element.getBoundingClientRect();
      if (box.height <= 0 || box.width <= 0) return [{ reason: "empty-box", box }];
      const probes = [24, 90, 180, Math.min(240, box.width - 24), box.width / 2, box.width - 40];
      return probes
        .map(offset => {
          const x = box.left + offset;
          const y = box.top + box.height / 2;
          const hit = document.elementFromPoint(x, y);
          return element.contains(hit) ? null : { offset, x, y, hitTag: hit?.tagName, hitClass: hit?.className, hitText: hit?.textContent?.slice(0, 40) };
        })
        .filter(Boolean);
    });
    expect(blocked, `${label} must not be covered by scrolling fixed columns`).toEqual([]);
  }

  // Sticky column header must sit directly below the pinned toolbar (not hidden at top: 0).
  const [toolbarBox, headerBox] = await Promise.all([
    page.locator(".weekly-report-toolbar").boundingBox(),
    page.locator(".weekly-report-list .ant-table-sticky-holder").boundingBox(),
  ]);
  expect(toolbarBox).not.toBeNull();
  expect(headerBox).not.toBeNull();
  expect(Math.abs(headerBox!.y - (toolbarBox!.y + toolbarBox!.height))).toBeLessThanOrEqual(2);

  // Horizontal scroll must keep fixed left/right column headers above non-fixed headers and body cells below headers.
  await page.locator(".weekly-report-list .ant-table-body").evaluate(el => {
    el.scrollLeft = 360;
  });
  for (const colName of ["项目 / PM", "操作"]) {
    const colHeader = page.locator(".weekly-report-list .ant-table-sticky-holder").getByRole("columnheader", { name: colName, exact: true });
    const blocked = await colHeader.evaluate(element => {
      const box = element.getBoundingClientRect();
      const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      return element.contains(hit) ? null : { hitTag: hit?.tagName, hitClass: hit?.className, hitText: hit?.textContent?.slice(0, 40) };
    });
    expect(blocked, `fixed header "${colName}" must remain clickable during horizontal + vertical scroll`).toBeNull();
  }

  // Shorter desktop viewport (e.g. 1440x720) must also never allow fixed columns to overlap pinned chrome.
  await page.setViewportSize({ width: 1440, height: 720 });
  await page.evaluate(() => window.scrollTo({ top: 480, behavior: "instant" }));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(350);
  for (const [label, locator] of [
    ["primary-tabs@720", page.locator(".operating-primary-tabs > .ant-tabs-nav")],
    ["operating-filters@720", page.locator(".operating-filters")],
  ] as const) {
    const blocked = await locator.evaluate(element => {
      const box = element.getBoundingClientRect();
      const hit = document.elementFromPoint(box.left + 90, box.top + box.height / 2);
      return element.contains(hit) ? null : { hitTag: hit?.tagName, hitClass: hit?.className, hitText: hit?.textContent?.slice(0, 40) };
    });
    expect(blocked, `${label} must not be covered on 720px viewport`).toBeNull();
  }
});

test("weekly report detail fixed columns stay below sticky header, tabs, and table column headers", async ({ page }, testInfo) => {
  const rows = Array.from({ length: 20 }, (_, index) => ({
    source_id: `row-${index + 1}`,
    date: "2026-12-04",
    person_name: `测试人员 ${index + 1}`,
    employee_no: `MCE0000${String(index + 1).padStart(4, "0")}`,
    source_kind: "internal",
    work_type: "标注",
    position_name: "AI训练与评测专员",
    quantity: "10",
    settlement_hours: "8",
    attendance_hours: "8",
    unit_price: "20",
    hourly_cost: "15",
    value: "200",
    cost: "120",
    additional_trial_cost: "0",
    cost_quantity_field: "attendance_hours",
    issues: [],
  }));
  const detailReport = {
    id: 1,
    project_id: 101,
    project_name: "周报详情吸顶验证项目",
    project_code: "ZJ2026120001",
    pm_id: 9,
    pm_name: "何贵杰",
    week_start: "2026-12-04",
    week_end: "2026-12-10",
    first_submitted_at: "2026-12-07T08:00:00Z",
    updated_at: "2026-12-07T08:00:00Z",
    version: 1,
    comment_version: 0,
    checked_quantity: "200",
    subsidy: "0",
    extra_cost: "0",
    deviation: "无偏差",
    measures: "正常推进",
    plan_quantity: null,
    staffing_plan: "",
    remarks: "",
    pmo_comment: "",
    can_edit: true,
    can_comment: false,
    confirmation_status: "CONFIRMED",
    calculation_status: "SUCCEEDED",
    computed_at: "2026-12-07T08:05:00Z",
    input_version: 1,
    calculated_version: 1,
    baseline_version: "MMOS1.0-WEEKLY-20261204-V1",
    automatic_quantity: "200",
    output_value: "4000",
    total_cost: "2400",
    profit: "1600",
    profit_margin: "0.4",
    quantity_unit: "件",
    reference_unit: "件",
    inclusion_reasons: [],
    scope_issues: [],
    issues: [],
    audit: [],
    metrics: [],
    lookups: {
      pricing_method: "计件",
    },
    calculation_detail: {
      status: "COMPLETE",
      pricing_method: "计件",
      metrics: [],
      issues: [],
      rows,
      position_attendance: [],
    },
    financial_summary: null,
  };
  await page.route("**/api/v1/annotation-projects/operations/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/operations/capabilities")) {
      return route.fulfill({ json: { can_view: true, can_view_cash: false, scope: "all", can_submit: true, current_week_start: "2026-12-04" } });
    }
    if (path.endsWith("/operations/reports/1")) {
      return route.fulfill({ json: detailReport });
    }
    return route.fulfill({ json: { total: 0, items: [] } });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/workbench/reports/1");
  await page.getByRole("tab", { name: "计算明细" }).click();
  await expect(page.getByText("MCE00000020", { exact: true }).first()).toBeAttached();

  await page.evaluate(() => window.scrollTo({ top: 520, behavior: "instant" }));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(400);
  await page.screenshot({ path: testInfo.outputPath("weekly-report-detail-scrolled.png"), animations: "disabled" });

  for (const [label, locator] of [
    ["topbar", page.locator(".erp-topbar")],
    ["detail-header", page.locator(".weekly-report-header")],
    ["detail-tabs", page.locator(".weekly-report-tabs > .ant-tabs-nav")],
    ["calc-table-sticky-header", page.locator(".weekly-calculation-table .ant-table-sticky-holder").first()],
  ] as const) {
    const blocked = await locator.evaluate(element => {
      const box = element.getBoundingClientRect();
      if (box.height <= 0 || box.width <= 0) return [{ reason: "empty-box", box }];
      const probes = [24, 90, 180, box.width / 2, box.width - 40];
      return probes
        .map(offset => {
          const x = box.left + offset;
          const y = box.top + box.height / 2;
          const hit = document.elementFromPoint(x, y);
          return element.contains(hit) ? null : { offset, x, y, hitTag: hit?.tagName, hitClass: hit?.className, hitText: hit?.textContent?.slice(0, 40) };
        })
        .filter(Boolean);
    });
    expect(blocked, `${label} must not be covered by scrolling fixed columns`).toEqual([]);
  }
});
