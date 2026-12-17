import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const routing = "/api/v1/approvals/";
test.use({ actionTimeout: 15_000 });
async function session(browser: Browser, role: string) {
 const context = await browser.newContext({ storageState: identities[role].storage });
 await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
 expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200); return context;
}
async function request(context: BrowserContext, path: string, data: unknown, method = "POST") {
 const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
 return context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
}
async function write(context: BrowserContext, path: string, data: unknown, method = "POST") { const response = await request(context, path, data, method); expect(response.status(), await response.text()).toBe(200); return response.json(); }
async function clickWrite(page: Page, label: string, suffix: string, method = "POST") {
 const pending = page.waitForResponse(response => response.request().method() === method && new URL(response.url()).pathname.endsWith(suffix));
 await page.getByRole("button", { name: label, exact: true }).click(); const response = await pending; expect(response.status(), await response.text()).toBe(200); return response.json();
}
async function selectPerson(page: Page, name: string) {
 const input = page.getByRole("combobox", { name: "指定人员", exact: true }); await input.click(); await input.fill(name);
 await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText(name, { exact: true }).click(); await input.press("Escape");
}
test("published routing freezes ordinary and child tasks, isolates assigned reviewers, and reassigns pending work", async ({ browser }, info) => {
 test.setTimeout(180_000);
 const admin = await session(browser, "permission_admin"), pmo = await session(browser, "pmo"), pm = await session(browser, "pm1"), childPm = await session(browser, "subproject_pm"), config = await session(browser, "routing_config"), first = await session(browser, "routing_reviewer"), second = await session(browser, "routing_replacement"), manager = await session(browser, "routing_reassign");
 try {
  const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "路由合成客户" });
  async function ordinary(title: string) {
   const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
   const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
   const draft = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: randomUUID() });
   return write(pm, `${base}applications/${draft.id}`, { version: draft.version, project_name: title, task_type: "文本", start_date: "2026-10-01" }, "PATCH");
  }
  const legacyDraft = await ordinary("路由发布前旧任务"); const legacy = await write(pm, `${base}applications/${legacyDraft.id}/submit`, { version: legacyDraft.version });
  expect((await (await pmo.request.get(`${routing}todos/${legacy.todo_id}`)).json()).routing_mode).toBe("LEGACY");
  const page = await config.newPage(); const configRequests: string[] = []; page.on("request", request => { if (request.url().includes("/api/v1/")) configRequests.push(new URL(request.url()).pathname); });
  await page.goto("/project-group-settings"); await expect(page.getByRole("heading", { name: "审批配置" })).toBeVisible(); await expect(page.getByRole("heading", { name: "自动建群设置" })).toHaveCount(0);
  for (const [label, kind] of [["普通项目", "ORDINARY"], ["子项目", "SUBPROJECT"]]) {
   await page.getByRole("region", { name: "审批配置", exact: true }).getByText(label, { exact: true }).click(); await page.getByRole("switch", { name: "启用审批配置" }).check();
   await selectPerson(page, "合成任务审核甲"); await selectPerson(page, "合成PMO"); await page.getByLabel("变更原因", { exact: true }).fill(`配置${label}候选`);
   await clickWrite(page, "核对审批人", `/project-routing/${kind}/preview`); await expect(page.getByRole("region", { name: "审批人核对" })).toContainText("合成任务审核甲");
   const published = await clickWrite(page, "保存并生效", `/project-routing/${kind}`, "PUT"); expect(published.version).toBe(1); await expect(page.getByText("已发布 · 已启用", { exact: true })).toBeVisible();
  }
  expect(configRequests.some(path => path.includes("/integrations/"))).toBe(false);
  await page.screenshot({ path: info.outputPath("approval-routing-settings.png"), fullPage: true });
  const draft = await ordinary("冻结路由普通申请"); const pmPage = await pm.newPage(); await pmPage.goto(`/applications/${draft.id}`); const submitted = await clickWrite(pmPage, "提交审核", `/applications/${draft.id}/submit`);
  const frozen = await (await first.request.get(`${routing}todos/${submitted.todo_id}`)).json(); expect(frozen.routing_mode).toBe("CONFIGURED"); expect(frozen.candidates).toHaveLength(2);
  const reviewPage = await first.newPage(); const reads: string[] = []; reviewPage.on("request", request => { if (request.method() === "GET" && request.url().includes("/api/v1/")) reads.push(new URL(request.url()).pathname); });
  await reviewPage.goto(`/todos/${submitted.todo_id}`); await expect(reviewPage.getByRole("region", { name: "审批分派" }).getByRole("heading", { name: "审批候选", exact: true })).toBeVisible(); await expect(reviewPage.getByRole("button", { name: "通过并立项" })).toBeVisible();
  const detail = await first.request.get(`${routing}todos/${submitted.todo_id}`); expect(detail.status()).toBe(200); const task = await detail.json(); expect(task.application.can_view_project).toBe(false); expect(task.application.can_view_parent_project).toBe(false);
  expect((await first.request.get(`${base}projects/${identities.subproject_parents.own.id}`)).status()).toBe(403);
  expect(reads.some(path => /annotation-projects\/projects\/\d+/.test(path))).toBe(false);
  await reviewPage.screenshot({ path: info.outputPath("assigned-review-desktop.png"), fullPage: true });
  await reviewPage.setViewportSize({ width: 390, height: 844 }); expect(await reviewPage.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true); await reviewPage.screenshot({ path: info.outputPath("assigned-review-mobile.png"), fullPage: true });
  await reviewPage.getByLabel("处理原因", { exact: true }).fill("普通项目完整审批意见");
  await clickWrite(reviewPage, "通过并立项", `/todos/${submitted.todo_id}/review`);
  await expect(reviewPage.getByRole("button", { name: "通过并立项" })).toHaveCount(0);
  await reviewPage.reload();
  const ordinaryHistory = reviewPage.getByRole("region", { name: "处理记录" });
  await expect(ordinaryHistory.getByText("普通项目完整审批意见", { exact: true })).toBeVisible();
  await expect(ordinaryHistory.getByText("合成任务审核甲", { exact: true })).toBeVisible();
  await expect(ordinaryHistory.getByText("已通过", { exact: true })).toBeVisible();
  await reviewPage.setViewportSize({ width: 1440, height: 1000 });
  await reviewPage.screenshot({ path: info.outputPath("handled-ordinary-history.png"), fullPage: true });
  const competing = await request(pmo, `${routing}todos/${submitted.todo_id}/review`, { version: submitted.version, decision: "RETURN", reason: "其他候选重复处理" }); expect([403,409]).toContain(competing.status());
  const history = await first.request.get(`${routing}todos/${submitted.todo_id}`);
  const handled = await history.json();
  expect(handled.application).toBeNull();
  expect(handled.review_history).toEqual([expect.objectContaining({ round: frozen.round, decision: "APPROVED", reason: "普通项目完整审批意见", reviewer_name: "合成任务审核甲" })]);
  const pendingDraft = await ordinary("等待改派申请"); const pending = await write(pm, `${base}applications/${pendingDraft.id}/submit`, { version: pendingDraft.version });
  const routingTasks = await manager.request.get(`${routing}project-routing-tasks?search=${encodeURIComponent("等待改派申请")}`);
  expect(routingTasks.status()).toBe(200);
  expect((await routingTasks.json()).items.some((item: { id: number }) => item.id === pending.todo_id)).toBe(true);
  const reassignGrant = { kind: "exception", person_id: identities.pmo.person_id, effect: "allow", reason: "审批路由端到端待办详情改派", scopes: [{ permission_code: "approval.reassign_project_approval", scope: "all" }] };
  const reassignPreview = await write(admin, "/api/v1/iam/authorization/preview", reassignGrant);
  const reassignSaved = await write(admin, "/api/v1/iam/authorization/save", { ...reassignGrant, preview_token: reassignPreview.preview_token });
  try {
    const managerPage = await pmo.newPage(); await managerPage.goto(`/todos/${pending.todo_id}`); await managerPage.getByRole("button", { name: "改派", exact: true }).click();
    const dialog = managerPage.getByRole("dialog", { name: "改派审批任务" });
    // Remove all original sources through the real multi-select controls.
    await dialog.locator(".ant-select-selection-item-remove").first().click(); await dialog.locator(".ant-select-selection-item-remove").first().click();
    await selectPerson(managerPage, "合成任务审核乙"); await dialog.getByLabel("变更原因", { exact: true }).fill("审核人轮换"); await clickWrite(managerPage, "核对审批人", `/todos/${pending.todo_id}/reassignment/preview`); const reassigned = await clickWrite(managerPage, "确认改派", `/todos/${pending.todo_id}/reassignment`); expect(reassigned.assignment_version).toBe(2);
    await managerPage.close();
  } finally {
    const revoke = { ...reassignGrant, id: reassignSaved.id, is_active: false, reason: "结束审批路由改派验证，撤回临时例外" };
    const revokePreview = await write(admin, "/api/v1/iam/authorization/preview", revoke);
    await write(admin, "/api/v1/iam/authorization/save", { ...revoke, preview_token: revokePreview.preview_token });
  }
  expect((await first.request.get(`${routing}todos/${pending.todo_id}`)).status()).toBe(403); expect((await second.request.get(`${routing}todos/${pending.todo_id}`)).status()).toBe(200);
  const child = identities.historical_routing_child;
  const historicalPage = await pmo.newPage();
  await historicalPage.goto(`/todos/${child.todo_id}`); await expect(historicalPage.getByText("历史冻结路由子项目", { exact: true }).first()).toBeVisible(); await expect(historicalPage.getByRole("button", { name: "查看项目", exact: true })).toHaveCount(0);
  await historicalPage.screenshot({ path: info.outputPath("historical-child-review.png"), fullPage: true });
  await historicalPage.getByLabel("处理原因", { exact: true }).fill("子项目资料待补充"); await clickWrite(historicalPage, "退回申请", `/todos/${child.todo_id}/review`);
  await historicalPage.reload();
  const childHistory = historicalPage.getByRole("region", { name: "处理记录" });
  await expect(childHistory.getByText("子项目资料待补充", { exact: true })).toBeVisible();
  await expect(childHistory.getByText("合成PMO", { exact: true })).toBeVisible();
  await expect(childHistory.getByText("已退回", { exact: true })).toBeVisible();
  await expect(historicalPage.getByRole("button", { name: "退回申请", exact: true })).toHaveCount(0);
  await historicalPage.screenshot({ path: info.outputPath("handled-child-return-history.png"), fullPage: true });
  expect(reads.some(path => /annotation-projects\/(?:applications|projects)\/\d+/.test(path))).toBe(false);
  const legacyTask = await pmo.request.get(`${routing}todos/${legacy.todo_id}`); expect(legacyTask.status()).toBe(200); expect((await legacyTask.json()).routing_mode).toBe("LEGACY");
  await write(pmo, `${routing}todos/${legacy.todo_id}/review`, { version: legacy.version, decision: "APPROVE", reason: "旧任务兼容" });
  // Review authority alone cannot authorize quotation bypass.
  const capabilities = await first.request.get(`${base}capabilities`); expect(capabilities.status()).toBe(200); const rights = await capabilities.json(); expect(rights.operations["annotation.bypass_quotation_review"]).toBe(false);
 } finally { for (const context of [admin,pmo,pm,childPm,config,first,second,manager]) await context.close(); }
});
