import { expect, test } from "@playwright/test";

test("project stage dots navigate by mouse and keyboard, preserve context and support deep links", async ({ page }, testInfo) => {
  const project = {
    project_id: 12, project_code: "ZJ20260919022", project_name: "星河智能客服项目",
    customer_id: 1, customer_name: "星河科技", pm_id: 7, pm_name: "王然", status: "QUOTING",
    business_type: "评测", confidentiality_level: "L4", risk_level: "中", started_on: "2026-09-10", ended_on: null,
    purpose: "智能客服评测", key_progress: "试标通过，正在准备报价", management_document_url: "", remarks: "",
    requirement_id: 1, requirement_name: "客服评测需求", parent: null, can_edit: false, can_reassign: false, can_void: false, can_view_finance: false,
    can_view_trial: true, can_view_acceptance: true, can_view_settlement_summary: true, can_view_settlement_receivable: false,
    can_view_settlement_invoice: false, can_view_settlement_receipt: false, lifecycle_actions: [],
    created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-30T00:00:00Z", version: 1, invoice_status: "UNINVOICED", receipt_status: "UNPAID",
  };
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "测试 PM", employee_no: "E001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "LEGACY", operations: {}, can_view_projects: true, can_view_settlement: true, can_edit_projects: false, manage_all_projects: false, can_direct_create_project: false, manage_customers: false, manage_people: false, manage_person_links: false, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/projects")) json = { count: 4, items: [project,
      { ...project, project_id: 13, project_code: "ZJ20260911880", project_name: "海外内容审核产线", status: "TRIAL" },
      { ...project, project_id: 14, project_code: "ZJ20260912006", project_name: "语音质检专项", status: "RETROSPECTIVE" },
      { ...project, project_id: 15, project_code: "ZJ20260913041", project_name: "数字 OCR 试标项目", status: "WAITING_TRIAL" },
    ] };
    else if (path.endsWith("/projects/12/settlement-summary")) return route.fulfill({ status: 404, json: { detail: "Not found" } });
    else if (path.endsWith("/acceptances") && new URL(route.request().url()).searchParams.get("project_id") === "12") json = { count: 0, items: [] };
    else if (path.endsWith("/projects/12/history")) json = { application: { actor_id: 1, created_at: project.created_at, snapshot: {}, reviews: [] }, statuses: [], operations: [] };
    else if (path.endsWith("/projects/12/trial")) json = { project_id: 12, trial_id: 1, version: 1, project_status: "QUOTING", status: "SUCCEEDED", result: "SUCCESS", revisions: [], can_record_result: false, can_correct_result: false, can_start_retrospective: false, can_complete_retrospective: false };
    else if (path.endsWith("/projects/12")) json = project;
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/projects");
  const row = page.getByRole("row", { name: /ZJ20260919022/ });
  await expect(row.getByRole("link")).toHaveCount(7);
  await row.getByRole("link", { name: /结项/ }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("project-stages-desktop.png"), fullPage: true });
  const dots = row.locator(".erp-stage-dot");
  const positions = await dots.evaluateAll((nodes) => nodes.map((node) => {
    const r = node.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height };
  }));
  expect(positions.every((r) => r.width === 12 && r.height === 12 && Math.abs(r.y - positions[0].y) < 1)).toBe(true);
  expect(positions[6].x - positions[0].x).toBe(144);
  await row.getByRole("link", { name: "报价：进行中" }).hover();
  await expect(page.getByRole("tooltip")).toContainText("报价：进行中");
  await row.getByRole("link", { name: /验收/ }).click();
  await expect(page).toHaveURL(/\/projects\/12\/acceptances$/);
  await expect(page.getByRole("heading", { name: "星河智能客服项目" })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "验收编号 / 批次" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("columnheader", { name: "验收编号 / 批次" })).toBeVisible();
  await page.getByRole("button", { name: "返回项目详情" }).click();
  await expect(page).toHaveURL(/\/projects\/12$/);
  await page.getByRole("button", { name: "返回项目列表" }).click();
  const trial = row.getByRole("link", { name: "试标：已完成" });
  await trial.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/trials\/12$/);
  await expect(page.getByRole("heading", { name: "试标详情", exact: true })).toBeVisible();
  await page.goBack();
  await page.setViewportSize({ width: 390, height: 844 });
  await row.getByRole("link", { name: /结算/ }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("project-stages-mobile.png"), fullPage: true });
  await row.getByRole("link", { name: /结算/ }).click();
  await expect(page).toHaveURL(/\/projects\/12\/finance$/);
  await expect(page.getByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
  await expect(page.getByRole("tab", { name: "阶段资料" })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "项目摘要" })).toHaveCount(0);
  await page.goBack();
  await expect(page).toHaveURL(/\/projects(?:\?.*)?$/);
  await row.getByRole("button", { name: project.project_name, exact: true }).click();
  await expect(page).toHaveURL(/\/projects\/12$/);
  const lifecycleTab = page.getByRole("tab", { name: "生命周期与风险", exact: true });
  await lifecycleTab.scrollIntoViewIfNeeded();
  await lifecycleTab.click();
  await expect(lifecycleTab).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText(project.key_progress)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("project-stage-detail-mobile.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
