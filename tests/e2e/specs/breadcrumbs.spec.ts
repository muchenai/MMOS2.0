import { expect, test, type Locator } from "@playwright/test";

async function expectMobileBreadcrumb(crumbs: Locator, title: string) {
  const current = crumbs.locator('[aria-current="page"]');
  await expect(current).toBeVisible();
  await expect(current).toHaveText(title);
  await expect(crumbs.getByRole("link")).toHaveCount(0);
  await expect(crumbs.locator(".ant-breadcrumb-separator:visible")).toHaveCount(0);
}

test("only the current page is emphasized in the customer breadcrumb", async ({ page }, testInfo) => {
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    const json = path.endsWith("/iam/session")
      ? { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "合成管理员", employee_no: "E001", permissions: [] } }
      : path.endsWith("/capabilities") ? { permissions_mode: "GRANULAR", finance_access: true, operations: { "annotation.view_customers": true } }
      : path.endsWith("/customers/7") ? { customer_id: 7, customer_code: "KH7", customer_name: "合成客户", customer_full_name: "", taxpayer_id: "", payment_terms_days: null, status: "ACTIVE", project_prefix: "C7" }
      : { count: 0, items: [] };
    await route.fulfill({ json });
  });
  await page.goto("/finance/customers/7");
  const crumbs = page.getByRole("navigation", { name: "当前位置" });
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(crumbs.locator("strong")).toHaveText(["客户详情"]);
    if (width === 390) {
      await expectMobileBreadcrumb(crumbs, "客户详情");
      await expect(page.getByRole("button", { name: "返回客户管理" })).toBeVisible();
    } else {
      const parent = crumbs.getByRole("link", { name: "客户管理", exact: true });
      await expect(parent).toHaveAttribute("href", "/finance/customers");
      await expect(parent).toHaveCSS("font-weight", "400");
    }
    await expect(crumbs.locator('[aria-current="page"]')).toHaveCSS("font-weight", "600");
    await crumbs.locator('[aria-current="page"]').scrollIntoViewIfNeeded();
    await page.locator(".erp-topbar").screenshot({ path: testInfo.outputPath(`customer-breadcrumb-${width}.png`) });
  }
  await crumbs.getByRole("link", { name: "客户管理", exact: true }).click();
  await expect(page).toHaveURL(/\/finance\/customers$/);
  await expect(crumbs.locator("strong")).toHaveText(["客户管理"]);
  await expect(crumbs.getByRole("link")).toHaveText(["MMOS"]);
  await expect(crumbs.getByRole("link", { name: "MMOS" })).toHaveCSS("font-weight", "400");
});

test("breadcrumbs return through real parent routes after deep links, refresh and browser history", async ({ page }, testInfo) => {
  const project = { project_id: 12, project_code: "P-12", project_name: "客服评测项目", status: "QUOTING", customer_name: "客户甲", pm_name: "测试 PM", parent: null };
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "测试 PM", employee_no: "E001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "LEGACY", operations: {}, can_view_projects: true, can_edit_projects: false, manage_all_projects: false, can_direct_create_project: false, manage_customers: false, manage_people: false, manage_person_links: false, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/projects/12/settlement-summary")) json = { batches: [], lifecycle_actions: [], can_create_acceptance: false, can_view_finance: false };
    else if (path.endsWith("/projects/12/history")) json = { application: { actor_id: 1, created_at: "2026-09-30T00:00:00Z", snapshot: {}, reviews: [] }, statuses: [], operations: [] };
    else if (path.endsWith("/projects/12")) json = project;
    else if (path.endsWith("/projects") || path.endsWith("/requirements")) json = { count: 0, items: [] };
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/projects/12/stages/acceptance");
  const crumbs = page.getByRole("navigation", { name: "当前位置" });
  const expectAlignedText = async () => {
    // Measure glyph boxes, not differently-sized link/strong hit areas.
    await expect.poll(async () => crumbs.locator("a, [aria-current='page'], .ant-breadcrumb-separator").evaluateAll((elements) => {
      if (elements.length < 2) return Number.POSITIVE_INFINITY;
      const centers = elements.map((element) => {
        const range = document.createRange();
        range.selectNodeContents(element);
        const rect = range.getBoundingClientRect();
        return rect.top + rect.height / 2;
      });
      return Math.max(...centers) - Math.min(...centers);
    }), { message: "Ancestor links, separators and current-page text must stay vertically aligned" }).toBeLessThanOrEqual(1);
  };
  await expect(crumbs.getByRole("link")).toHaveText(["MMOS", "项目主库", "项目详情"]);
  await expect(crumbs.locator('[aria-current="page"]')).toHaveText("验收");
  await expectAlignedText();
  await page.reload();
  await expect(crumbs.getByRole("link", { name: "项目详情" })).toHaveAttribute("href", "/projects/12");
  await expect(page.getByRole("heading", { name: "客服评测项目" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("breadcrumbs-desktop.png"), fullPage: true });
  await page.locator(".erp-topbar").screenshot({ path: testInfo.outputPath("breadcrumbs-header.png") });
  await crumbs.getByRole("link", { name: "项目详情" }).click();
  await expect(page).toHaveURL(/\/projects\/12$/);
  await expect(crumbs.locator('[aria-current="page"]')).toHaveText("项目详情");
  await expectAlignedText();
  await crumbs.getByRole("link", { name: "项目主库" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByRole("searchbox", { name: "搜索项目" })).toBeVisible();
  await page.goBack();
  await expect(crumbs.locator('[aria-current="page"]')).toHaveText("项目详情");
  await page.goBack();
  await expect(crumbs.locator('[aria-current="page"]')).toHaveText("验收");
  await page.goForward();
  await expect(crumbs.locator('[aria-current="page"]')).toHaveText("项目详情");
  await page.goto("/projects/12/stages/acceptance");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("heading", { name: "客服评测项目" })).toBeVisible();
  await expectMobileBreadcrumb(crumbs, "验收");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath("breadcrumbs-mobile.png"), fullPage: true });
  await page.getByRole("button", { name: "返回项目详情" }).click();
  await expect(page).toHaveURL(/\/projects\/12$/);
  await expectMobileBreadcrumb(crumbs, "项目详情");
  await page.setViewportSize({ width: 1440, height: 900 });
  await expectAlignedText();
  await crumbs.getByRole("link", { name: "项目主库" }).click();
  await expect(page).toHaveURL(/\/projects$/);
  await crumbs.getByRole("link", { name: "MMOS" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(crumbs.locator('[aria-current="page"]')).toHaveText("工作台");
  await expectAlignedText();
  await page.goto("/requirements/3");
  await expect(crumbs.locator('[aria-current="page"]')).toHaveText("需求详情");
  await crumbs.getByRole("link", { name: "需求列表" }).click();
  await expect(page).toHaveURL(/\/requirements$/);
  await expect(page.getByRole("searchbox", { name: "搜索需求" })).toBeVisible();
});
