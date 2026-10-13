import { expect, test } from "@playwright/test";

test("trial detail focuses retrospective and keeps revisions behind a tab", async ({ page }, testInfo) => {
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, user: { id: 1, display_name: "测试 PMO", employee_no: "E001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "LEGACY", can_view_projects: true, manage_all_projects: true, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/projects/12/trial")) json = {
      project_id: 12, trial_id: 8, version: 2, project_status: "RETROSPECTIVE", status: "RETROSPECTIVE", result: "FAILURE",
      started_at: "2026-10-10T01:00:00Z", first_result_at: "2026-10-11T02:00:00Z", retrospective_completed_at: null,
      failure_reason: "复杂场景的一致性未达到要求，需要补充样本校准。", retrospective_content: "统一争议样本口径，增加双人交叉复核，并在正式交付前完成能力验证。",
      lessons_learned: "保留历史经验", improvement_actions: "补充样本", material_url: "https://example.com/review",
      can_record_result: false, can_complete_retrospective: true, can_correct_result: false, can_start_retrospective: false,
      revisions: [{ revision: 1, result: "FAILURE", is_correction: false, reason: "首次登记试标结果", recorded_by_name: "测试负责人", recorded_at: "2026-10-11T02:00:00Z", failure_reason: "准确率未达标", lessons_learned: "", improvement_actions: "", material_url: "" }],
    };
    else return route.fulfill({ status: 404, json: {} });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/trials/12");
  await expect(page.getByRole("tab", { name: "失败复盘", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText("首次登记试标结果", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "提交失败复盘", exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("trial-desktop.png"), fullPage: true });
  await page.getByRole("tab", { name: /结果历史/ }).click();
  await expect(page.getByText("首次登记试标结果", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("tab", { name: "失败复盘", exact: true }).click();
  await expect(page.getByText("复杂场景的一致性未达到要求，需要补充样本校准。", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("trial-mobile.png"), fullPage: true });
});

test("quotation detail separates current content, events, history and source on desktop and mobile", async ({ page }, testInfo) => {
  const capabilities = { can_create: false, can_edit: false, can_submit: false, can_review: true, can_requote: false };
  const source = { project_id: 12, project_code: "MC202610010012", project_name: "星河文本评估项目", customer_name: "合成报价客户", pm_name: "测试项目经理", requirement_code: "REQ-2026-012", trial_id: 8, initiation_id: 4 };
  const quote = { quote_id: 21, round: 2, status: "SUBMITTED", unit_price: "120.000001", pricing_method: "计件", currency: "CNY", submitted_round_count: 2, submitted_at: "2026-10-12T02:00:00Z", project_plan: "首周完成规则培训和样本校准，随后按周交付。每批次安排交叉复核，持续跟踪质量与交付节奏。", theoretical_output: "按交付批次与有效验收数量核算。", profit_url: "https://example.com/profit", profit_file_id: null, capabilities, events: [{ id: 1, action: "SUBMIT", actor_name: "测试项目经理", recorded_at: "2026-10-12T02:00:00Z", reason: "已完成成本测算" }] };
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, user: { id: 1, display_name: "测试 PMO", employee_no: "E001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "LEGACY", can_view_projects: true, manage_all_projects: true, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/projects/12")) json = { project_id: 12, status: "QUOTING", lifecycle_actions: [] };
    else if (path.endsWith("/quotation-context")) json = { source, latest_quote: quote, capabilities, project_id: 12, history: [{ id: 20, round: 1, status: "RETURNED", unit_price: "110.000001", pricing_method: "计件", submitted_at: "2026-10-11T02:00:00Z" }] };
    else if (path.endsWith("/quotations/20")) json = { ...quote, quote_id: 20, round: 1, status: "RETURNED", project_plan: "上一轮计划", capabilities: { ...capabilities, can_review: false } };
    else return route.fulfill({ status: 404, json: {} });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/quotations/12");
  await expect(page.getByRole("heading", { name: "星河文本评估项目", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "报价内容", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText("120.000001", { exact: true })).toBeVisible();
  await expect(page.getByText("试标标识", { exact: true })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("quotation-desktop.png"), fullPage: true });
  await page.getByRole("tab", { name: "处理记录", exact: true }).click();
  await expect(page.getByRole("cell", { name: "已完成成本测算", exact: true })).toBeVisible();
  await page.getByRole("tab", { name: /历史报价/ }).click();
  await page.getByRole("button", { name: "查看历史", exact: true }).click();
  await expect(page.getByText("上一轮计划", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("tab", { name: "关联信息", exact: true }).click();
  await expect(page.getByText("试标标识", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "报价内容", exact: true }).click();
  await expect(page.getByRole("button", { name: "通过报价", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("quotation-mobile.png"), fullPage: true });
});
