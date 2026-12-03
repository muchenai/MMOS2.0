import { expect, test } from "@playwright/test";

test("requirement navigation loads only its page and preserves the loading layout", async ({ page }) => {
  let finishList!: () => void;
  let markListRequested!: () => void;
  const listReady = new Promise<void>((resolve) => { finishList = resolve; });
  const listRequested = new Promise<void>((resolve) => { markListRequested = resolve; });
  const requests: string[] = [];
  page.on("request", (request) => requests.push(new URL(request.url()).pathname));
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let body: unknown;
    if (path.endsWith("/iam/session")) {
      body = { authenticated: true, configured: true, sso_enabled: true,
        user: { id: 1, display_name: "测试 PMO", employee_no: "TEST-001", permissions: [] } };
    } else if (path.endsWith("/capabilities")) {
      body = { permissions_mode: "LEGACY", operations: {}, can_view_projects: true, can_edit_projects: true, manage_all_projects: true,
        can_direct_create_project: false, manage_customers: false, manage_people: false,
        manage_person_links: false, person_id: 1 };
    } else if (path.endsWith("/requirements")) {
      markListRequested();
      await listReady;
      body = { count: 1, items: [{ id: 1, requirement_code: "REQ-TEST-001", name: "加载验证需求",
        customer_id: 1, business_type: "标注", confidentiality_level: "内部", status: "AVAILABLE", version: 1 }] };
    } else if (path.endsWith("/requirements/1")) {
      body = { id: 1, requirement_code: "REQ-TEST-001", name: "加载验证需求", customer_id: 1,
        business_type: "标注", confidentiality_level: "内部", status: "AVAILABLE", version: 1,
        source_text: "", pricing_method: "按量" };
    } else {
      body = { count: 0, items: [] };
    }
    await route.fulfill({ json: body });
  });
  await page.goto("/requirements");
  await listRequested;
  const loading = page.getByRole("status", { name: "正在加载需求列表" });
  await expect(loading).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "需求 ID" })).toBeVisible();
  const toolbar = page.getByRole("search", { name: "需求列表筛选" });
  await expect(toolbar).toBeVisible();
  const toolbarBefore = await toolbar.boundingBox();
  expect(toolbarBefore).not.toBeNull();
  finishList();
  await expect(page.getByRole("row", { name: /加载验证需求/ })).toBeVisible();
  await expect(loading).toHaveCount(0);
  expect((await toolbar.boundingBox())?.y).toBe(toolbarBefore!.y);
  expect(requests.some((path) => /\/(ProjectDetail|ProjectRecruitment|OrganizationPage|FinanceLedgers|AcceptanceV2)\.tsx$/.test(path))).toBe(false);
  await page.getByRole("button", { name: "加载验证需求" }).click();
  await expect(page).toHaveURL(/\/requirements\/1$/);
  await expect(page.getByRole("button", { name: "返回需求列表" })).toBeVisible();
  await page.getByRole("button", { name: "返回需求列表" }).click();
  await expect(page.getByRole("row", { name: /加载验证需求/ })).toBeVisible();
});
