import { expect, test } from "@playwright/test";
import { legacyCapabilities, projectFixture, requirementFixture } from "../../../apps/web-admin/src/test/fixtures";

for (const [path, title, imageName] of [
  ["/projects", "项目主库", "project-list"],
  ["/requirements/new", "创建需求", "requirement-form"],
  ["/requirements/2", "智能客服语音标注需求", "requirement-detail"],
] as const) test(`shared reading standards preserve the ${imageName} layout and controls`, async ({ page }, testInfo) => {
  const writes: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    if (route.request().method() !== "GET") { writes.push(url.pathname); return route.fulfill({ status: 409, json: { detail: "仅作界面验收" } }); }
    if (url.pathname.endsWith("/iam/session")) return route.fulfill({ json: { authenticated: true, configured: true, user: { id: 1, display_name: "陈宁", employee_no: "TEST001", permissions: [] } } });
    if (url.pathname.endsWith("/capabilities")) return route.fulfill({ json: { ...legacyCapabilities, can_view_projects: true, manage_all_projects: true, person_id: 7 } });
    if (url.pathname.endsWith("/todos/count")) return route.fulfill({ json: { count: 3 } });
    if (url.pathname.endsWith("/projects")) return route.fulfill({ json: { count: 3, items: [
      { ...projectFixture, project_id: 12, project_code: "MC2026100012", project_name: "多语种客服语音质量评估", customer_name: "远川智能", pm_name: "林清", started_on: "2026-10-01", ended_on: "2026-11-30", status: "QUOTING" },
      { ...projectFixture, project_id: 13, project_code: "MC2026100013", project_name: "驾驶场景目标识别与数据复核", customer_name: "星行科技", pm_name: "周然", started_on: "2026-10-10", ended_on: "2026-12-31", status: "OPERATING" },
      { ...projectFixture, project_id: 14, project_code: "MC2026100014", project_name: "知识库问答对标注", customer_name: "远川智能", pm_name: "林清", started_on: "2026-10-12", status: "TRIAL", risk_level: "MEDIUM" },
    ] } });
    if (url.pathname.endsWith("/requirements/2")) return route.fulfill({ json: { ...requirementFixture, id: 2, name: "智能客服语音标注需求", requirement_code: "REQ-2026-028", status: "AVAILABLE", can_edit: true, can_claim: true,
      business_type: "语音标注", confidentiality_level: "内部", headcount: 20, pricing_method: "计件", languages: "普通话、粤语", domain_knowledge: "熟悉客服场景，准确识别对话意图和情绪。\n保留争议样本，并遵循客户确认的统一标注规则。", personnel_profile: "具备语音标注经验，能稳定参与项目交付。", personnel_level: "中级", target_accuracy: "不低于 98%" } });
    return route.fulfill({ json: { count: 0, items: [] } });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(path);
  await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
  await expect(page.locator(".erp-sidebar")).toHaveCSS("background-image", "none");
  await expect(page.locator(".erp-sidebar")).toHaveCSS("background-color", "rgb(247, 250, 255)");
  await expect(page.locator("#page-title")).toHaveCSS("font-size", "24px");
  if (path === "/projects") {
    await expect(page.getByText("驾驶场景目标识别与数据复核", { exact: true })).toBeVisible();
    const shadowPattern = /^rgba\(34, 91, 170, ([\d.]+)\) 0px 6px 24px 0px$/;
    await expect(page.locator(".erp-table-region")).toHaveCSS("box-shadow", shadowPattern);
    const shadow = await page.locator(".erp-table-region").evaluate(element => getComputedStyle(element).boxShadow);
    // Chromium quantizes alpha to 8 bits when serializing a computed shadow.
    expect(Math.abs(Number(shadow.match(shadowPattern)![1]) - 0.045)).toBeLessThanOrEqual(1 / 255);
    await page.getByRole("button", { name: /列配置/ }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: /取消/ }).click();
  }
  if (path === "/requirements/new") {
    await page.getByRole("textbox", { name: "原始需求文字" }).fill("项目名称：客服语音标注；业务类型：语音标注");
    await page.getByRole("button", { name: "识别并填充" }).click();
    await expect(page.getByRole("textbox", { name: /需求名称$/ })).toHaveValue("客服语音标注");
  }
  await page.screenshot({ path: testInfo.outputPath(`${imageName}-desktop.png`), fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 390, height: 844 });
  if (path === "/requirements/new") expect((await page.getByRole("textbox", { name: "原始需求文字" }).boundingBox())!.height).toBeLessThanOrEqual(280);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath(`${imageName}-mobile.png`), fullPage: true, animations: "disabled" });
  expect(writes).toEqual([]);
  expect(errors).toEqual([]);
});
