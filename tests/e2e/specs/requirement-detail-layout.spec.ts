import { expect, test } from "@playwright/test";

test("requirement detail groups content and adapts to narrow screens", async ({ page }, testInfo) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "测试 PMO", employee_no: "E001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "LEGACY", operations: {}, can_view_projects: true, manage_all_projects: true, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/requirements/2")) json = { id: 2, name: "智能客服语音标注需求", requirement_code: "REQ-2026-028", version: 1, customer_id: 2, status: "AVAILABLE", can_edit: true, can_submit: false, can_claim: true, can_unpublish: true, expires_at: "2026-10-15T04:00:00Z", business_type: "语音标注", pricing_method: "包月", headcount: 20, claim_deadline: "2026-10-15", confidentiality_level: "内部", business_tags: "语音 / 客服", domain_knowledge: "熟悉客户服务场景，能准确识别对话意图与情绪。\n标注结果需遵循统一的业务规则。", languages: "普通话", tool_capabilities: "熟练使用音频标注平台", personnel_profile: "有语音标注经验，能够稳定参与项目交付。", personnel_level: "中级", accepts_part_time: false, expected_city: "上海", resource_start_date: "2026-10-01", resource_end_date: "2026-12-31", daily_hours: "每天 8 小时", target_efficiency: "每天完成 200 条有效标注", target_accuracy: "准确率不低于 98%", rule_document_url: "https://example.com/rules", source_text: "客户原始需求说明" };
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/requirements/2");
  await expect(page.getByRole("heading", { name: "智能客服语音标注需求" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "人员要求" })).toBeVisible();
  const deliveryTab = page.getByRole("tab", { name: "需求与交付", exact: true });
  await expect(deliveryTab).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("region", { name: "交付目标" }).getByText("准确率不低于 98%", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "资源排期" }).getByText("上海", { exact: true })).toBeVisible();
  await expect(page.getByText("客户原始需求说明")).not.toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("requirement-desktop.png"), fullPage: true });
  await expect(page.getByRole("link", { name: "打开规则文档", exact: true })).toHaveAttribute("href", "https://example.com/rules");
  await page.getByRole("tab", { name: "原始需求", exact: true }).click();
  await expect(page.getByText("客户原始需求说明")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await deliveryTab.click();
  await expect(page.getByText("客户原始需求说明")).not.toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("requirement-mobile.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test("create requirement groups fields and preserves recognition on mobile", async ({ page }, testInfo) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "测试 PMO", employee_no: "E001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "LEGACY", operations: {}, can_view_projects: true, manage_all_projects: true, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else json = { count: 0, items: [] };
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/requirements/new");
  await expect(page.getByRole("heading", { name: "客户与需求" })).toBeVisible();
  await page.getByRole("textbox", { name: "需求原文" }).fill("项目名称：语音标注；业务类型：标注");
  await page.getByRole("button", { name: "识别填充" }).click();
  await expect(page.getByRole("textbox", { name: "需求名称" })).toHaveValue("语音标注");
  await page.getByRole("textbox", { name: "需求原文" }).fill("项目名称：另一需求 需求id：7687542852665999370 业务类型：标采 资源使用周期：2026.09.21~2027.08.26 是否接受兼职作业：是 项目id：7667852272639299343");
  await page.getByRole("button", { name: "识别填充" }).click();
  await expect(page.getByRole("textbox", { name: "需求 ID" })).toHaveValue("7687542852665999370");
  await expect(page.getByLabel("资源开始日期", { exact: true })).toHaveValue("2026-09-21");
  await expect(page.getByText("原文包含项目 ID，未自动用作需求 ID；如需沿用请手动填写。")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "需求名称" })).toHaveValue("语音标注");
  const source = (await page.getByRole("textbox", { name: "需求原文" }).boundingBox())!;
  const form = (await page.getByRole("textbox", { name: "需求名称" }).boundingBox())!;
  expect(source.x + source.width).toBeLessThan(form.x);
  await page.screenshot({ path: testInfo.outputPath("requirement-create-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "创建需求", exact: true }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("requirement-create-mobile.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await expect(page.getByRole("textbox", { name: "需求名称" })).toHaveValue("语音标注");
});
