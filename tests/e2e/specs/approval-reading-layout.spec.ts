import { expect, test } from "@playwright/test";
import { quotationFixture } from "../../../apps/web-admin/src/test/quotationFixture";
import { applicationFixture } from "../../../apps/web-admin/src/test/fixtures";

for (const signing of [false, true]) test(`quotation review has readable material and a distinct decision area at desktop and mobile widths (signing=${signing})`, async ({ page }, testInfo) => {
  const requests: unknown[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const task = { id: 5, type: "PROJECT_QUOTATION", title: "多语种客服语音质量评估与精细化标注项目", project_id: 12, quote_id: 21,
    customer_name: "远川智能科技有限公司", initiator_name: "林清", initiator_department_name: "数据交付一部", status: "PENDING", round: 2,
    initiator_id: 2, created_at: "2026-10-14T02:30:00Z", handled_at: null, can_review: true,
    submitted_snapshot: { project_name: "多语种客服语音质量评估与精细化标注项目", customer_name: "远川智能科技有限公司", task_type: "语音标注", security_level: "内部",
      pricing_method: "计件", unit_price: "2.123456", pm_name: "林清",
      project_plan: "先完成 500 条样本的规则对齐，再分批交付正式数据。\n每批数据由独立质检人员复核，争议样本保留原始标注与复核意见，便于客户追溯。",
      theoretical_output: "计划在四周内完成 60,000 条有效语音标注，按客户验收通过的有效条数结算。",
      profit_url: "https://example.com/review/estimate" },
    quotation: { ...quotationFixture, requires_signing_confirmation: signing } };
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== "GET") { requests.push(route.request().postDataJSON()); return route.fulfill({ status: 409, json: { detail: "测试预览不提交业务审批" } }); }
    if (path.endsWith("/iam/session")) return route.fulfill({ json: { authenticated: true, configured: true, user: { id: 1, display_name: "陈宁", employee_no: "TEST001", permissions: [] } } });
    if (path.endsWith("/capabilities")) return route.fulfill({ json: { permissions_mode: "LEGACY", can_view_projects: true, manage_all_projects: true, person_id: 7 } });
    if (path.endsWith("/todos/count")) return route.fulfill({ json: { count: 3 } });
    if (path.endsWith("/todos/5")) return route.fulfill({ json: task });
    return route.fulfill({ status: 404, json: { detail: "未配置的测试接口" } });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/todos/5");
  await expect(page.getByRole("heading", { name: task.title, exact: true })).toBeVisible();
  const material = page.getByRole("region", { name: "本次提交资料", exact: true });
  const decision = page.getByRole("complementary", { name: "审核处理", exact: true });
  await expect(material).toBeVisible();
  const approve = decision.getByRole("button", { name: "通过报价", exact: true });
  await expect(approve).toBeVisible();
  const contentBox = (await material.boundingBox())!;
  const decisionBox = (await decision.boundingBox())!;
  if (signing) {
    expect(decisionBox.y).toBeGreaterThanOrEqual(contentBox.y + contentBox.height);
    expect(decisionBox.width).toBeCloseTo(contentBox.width, 0);
  } else {
    expect(decisionBox.x).toBeGreaterThan(contentBox.x + contentBox.width);
    await expect(approve).toBeInViewport();
  }
  await expect(material.getByText("2.123456", { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("quotation-review-desktop.png"), fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 1366, height: 768 });
  if (signing) await approve.scrollIntoViewIfNeeded();
  await expect(approve).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1366);
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileContent = (await material.boundingBox())!;
  const mobileDecision = (await decision.boundingBox())!;
  expect(mobileDecision.y).toBeGreaterThan(mobileContent.y);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath("quotation-review-mobile.png"), fullPage: true, animations: "disabled" });
  await decision.getByRole("button", { name: "退回报价", exact: true }).click();
  await expect(page.getByText("请填写退回原因", { exact: true })).toBeVisible();
  expect(requests).toEqual([]);
  await expect(decision.getByLabel("确认时间（北京时间）")).toHaveCount(0);
  await approve.click();
  await expect(decision.getByRole("alert")).toContainText("测试预览不提交业务审批");
  expect(requests).toHaveLength(1);
  expect(requests[0]).toMatchObject({ decision: "APPROVE" });
  expect(requests[0]).not.toHaveProperty("signing_file_id");
  expect(errors).toEqual([]);
});

for (const acceptance of [false, true]) test(`review layout preserves ${acceptance ? "acceptance period decisions" : "handled initiation read-only state"}`, async ({ page }, testInfo) => {
  const writes: unknown[] = [];
  const base = { id: 8, title: acceptance ? "客服语音标注项目 · 十月第一批验收" : "驾驶场景目标识别项目 · 立项申请", customer_name: "远川智能", initiator_id: 2, initiator_name: "林清", initiator_department_name: "数据交付一部", round: 1, created_at: "2026-10-14T02:30:00Z", handled_at: acceptance ? null : "2026-10-14T03:30:00Z", status: acceptance ? "PENDING" : "RETURNED", can_review: acceptance };
  const task = acceptance ? { ...base, type: "PROJECT_ACCEPTANCE", project_id: 12, acceptance_id: 30,
    submitted_snapshot: { title: "十月第一批验收", acceptance_no: "YS2026100012", amount: "0.00", period_start: "2026-10-01", period_end: "2026-10-07", quantity_description: "3,000 条有效语音", delivery_scope: "首批规则校准样本，保留交付批次与复核记录。", remarks: "仅测试界面，未提交业务验收。" },
    acceptance: { acceptance_id: 30, version: 4, title: "十月第一批验收", amount: "0.00", period_start: "2026-10-01", period_end: "2026-10-07", can_approve: true, can_return: false, revisions: [], evidence_file_id: null, acceptance_file_id: null } }
    : { ...base, type: "PROJECT_INITIATION", application_id: 9, submitted_snapshot: { project_name: "驾驶场景目标识别项目", customer_name: "星行科技", task_type: "图像标注", start_date: "2026-10-20", purpose: "先完成试标并核对交付标准。" }, application: { ...applicationFixture, can_approve: true, can_return: true, review_history: [{ round: 1, decision: "RETURNED", reviewer_name: "陈宁", reviewer_id: 1, reason: "请补充复杂场景的复核说明，再提交审核。", decided_at: "2026-10-14T03:30:00Z" }] } };
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== "GET") { writes.push(route.request().postDataJSON()); return route.fulfill({ status: 409, json: { detail: "测试预览不提交业务审批" } }); }
    if (path.endsWith("/iam/session")) return route.fulfill({ json: { authenticated: true, configured: true, user: { id: 1, display_name: "陈宁", employee_no: "TEST001", permissions: [] } } });
    if (path.endsWith("/capabilities")) return route.fulfill({ json: { permissions_mode: "LEGACY", can_view_projects: true, manage_all_projects: true, person_id: 7 } });
    if (path.endsWith("/todos/count")) return route.fulfill({ json: { count: 3 } });
    if (path.endsWith("/todos/8")) return route.fulfill({ json: task });
    return route.fulfill({ status: 404, json: {} });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/todos/8");
  const decision = page.getByRole("complementary", { name: "审核处理", exact: true });
  await expect(decision).toBeVisible();
  const dialog = page.getByRole("dialog", { name: "审核验收" });
  if (acceptance) {
    await expect(page.getByText("0.00", { exact: true })).toBeVisible();
    const openReview = decision.getByRole("button", { name: "审核验收", exact: true });
    await expect(openReview).toBeInViewport();
    await openReview.click();
    await expect(dialog.getByRole("button", { name: "通过验收", exact: true })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "退回验收", exact: true })).toHaveCount(0);
  } else {
    await expect(decision.getByRole("textbox")).toHaveCount(0);
    await expect(decision.getByRole("button")).toHaveCount(0);
    await expect(page.getByText("请补充复杂场景的复核说明，再提交审核。", { exact: true })).toBeVisible();
  }
  await page.screenshot({ path: testInfo.outputPath(`${acceptance ? "acceptance" : "handled-initiation"}-desktop.png`), fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath(`${acceptance ? "acceptance" : "handled-initiation"}-mobile.png`), fullPage: true, animations: "disabled" });
  if (acceptance) {
    const endDate = dialog.getByLabel("审核调整结束日期");
    await endDate.fill("2026-09-30");
    await endDate.press("Enter");
    await expect(endDate).toHaveValue("2026-09-30");
    await dialog.getByRole("button", { name: "通过验收", exact: true }).click();
    await expect(dialog.getByText("结束日期不能早于开始日期", { exact: true })).toBeVisible();
  }
  expect(writes).toEqual([]);
});
