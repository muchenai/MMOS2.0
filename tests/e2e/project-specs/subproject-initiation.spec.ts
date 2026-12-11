import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { test, expect, type Browser, type BrowserContext, type Page } from "@playwright/test";
import type { components } from "../../../packages/api-client/src/generated/schema";

type Application = components["schemas"]["InitiationApplicationOut"];
const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
test.use({ actionTimeout: 15_000 });
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function request(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  return context.request.post(path, { data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
}
async function write(context: BrowserContext, path: string, data: unknown) {
  const response = await request(context, path, data);
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}
async function clickPost<T = Application>(page: Page, path: string, label: string): Promise<T> {
  const response = page.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname === path);
  await page.getByRole("button", { name: label === "发起立项申请" ? /提交立项及报价|提交立项及报价审核/ : label, exact: true }).click();
  const completed = await response;
  expect(completed.status()).toBe(200);
  return completed.json();
}
let bypassRestriction: Record<string, unknown>;
test.beforeEach(async ({ browser }) => {
  const admin = await session(browser, "permission_admin");
  try {
    for (const code of ["assign_application_pm", "create_subproject", "view_application", "edit_application", "submit_application", "withdraw_application"]) await revisionGrant(admin, "pmo", [code]);
    const change = { kind: "exception", person_id: identities.pmo.person_id, effect: "deny", reason: "子项目合成场景要求独立审核", scopes: [{ permission_code: "annotation.bypass_quotation_review", scope: "all" }] };
    const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
    const saved = await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
    bypassRestriction = { ...change, id: saved.id };
  } finally { await admin.close(); }
});
test.afterEach(async ({ browser }) => {
  if (!bypassRestriction) return;
  const admin = await session(browser, "permission_admin");
  try {
    const change = { ...bypassRestriction, is_active: false, reason: "结束合成子项目独立审核场景" };
    const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
    await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
  } finally { await admin.close(); }
});
async function choose(page: Page, label: string) {
  await page.getByLabel("计价方式", { exact: true }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText(label, { exact: true }).click();
}
async function revisionGrant(admin: BrowserContext, role: string, codes: string[]) {
  for (const code of codes) {
    const change = { kind: "exception", person_id: identities[role].person_id, effect: "allow",
      reason: "合成子项目报价修订独立授权", scopes: [{ permission_code: `annotation.${code}`, scope: role === "subproject_pm" ? "self" : "all" }] };
    const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
    await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
  }
}

test("editable child fields survive reload and cross-customer approval uses final roles and customer", async ({ browser }, info) => {
  test.setTimeout(180_000);
  const actor = await session(browser, "pmo");
  const reviewer = await session(browser, "quotation_reviewer");
  try {
    const parent = identities.subproject_parents.own;
    const page = await actor.newPage();
    await page.goto(`/applications/subprojects/new/parent/${parent.id}`);
    await expect(page.getByRole("textbox", { name: "终端", exact: true })).toHaveValue("合成继承终端");
    await page.getByRole("button", { name: "主项目原始资料（仅供对照）", exact: true }).click();
    await expect(page.getByRole("region", { name: "继承自主项目" }).getByText("合成产出PA · SYNTH-OUTPUT_PA", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "主项目原始资料（仅供对照）", exact: true }).click();
    await page.getByLabel("子项目名称", { exact: true }).fill("合成可编辑跨客户子项目");
    await page.getByLabel("终端", { exact: true }).fill("子项目独立终端");
    await page.getByRole("combobox", { name: /^(?:\*\s*)?客户$/ }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("SYNTH-CHILD · 合成子项目独立客户", { exact: true }).click();
    const paField = page.locator(".ant-form-item").filter({ has: page.getByRole("combobox", { name: "PA", exact: true }) });
    await paField.hover();
    await paField.locator(".ant-select-clear").click();
    const qa = page.getByRole("combobox", { name: "QA 负责人", exact: true });
    for (const name of ["合成产出PA", "合成PM一"]) {
      await qa.click(); await qa.fill(name);
      await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: name }).click();
    }
    await qa.press("Escape");
    await choose(page, "计件");
    await page.getByLabel("单价（CNY）", { exact: true }).fill("0.456789");
    const qaField = page.locator(".ant-select").filter({ has: page.getByRole("combobox", { name: "QA 负责人", exact: true }) });
    await expect(qaField.locator(".ant-select-selection-item-content")).toHaveCount(2);
    await expect(page.getByRole("button", { name: "保存草稿", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "保存并继续", exact: true })).toHaveCount(0);
    await expect(page.getByRole("checkbox", { name: "已确认此报价适用于当前选择的客户" })).not.toBeChecked();
    await page.getByRole("button", { name: /提交立项及报价|提交立项及报价审核/, exact: true }).click();
    await expect(page.getByText("请确认子项目报价适用于当前客户", { exact: true })).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`/applications/subprojects/new/parent/${parent.id}$`));
    await page.getByRole("checkbox", { name: "已确认此报价适用于当前选择的客户" }).check();
    await expect(page.getByRole("button", { name: /提交立项及报价|提交立项及报价审核/, exact: true })).toBeEnabled();
    await page.screenshot({ path: info.outputPath("editable-child-desktop.png"), fullPage: true, animations: "disabled" });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByLabel("终端", { exact: true })).toHaveValue("子项目独立终端");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath("editable-child-mobile.png"), fullPage: true, animations: "disabled" });
    const submission = page.waitForResponse(response => response.request().method() === "POST"
      && new RegExp(`^${base}subprojects/applications/\\d+/submit$`).test(new URL(response.url()).pathname));
    await page.getByRole("button", { name: /提交立项及报价|提交立项及报价审核/, exact: true }).click();
    const completed = await submission;
    expect(completed.status()).toBe(200);
    const submitted = await completed.json() as Application;
    expect(submitted.status).toBe("SUBMITTED");
    expect(submitted.quotation_customer_id).toBe(identities.subproject_customer.id);
    expect(submitted.snapshot.customer_id).toBe(identities.subproject_customer.id);
    expect(submitted.snapshot.pa_ids).toEqual([]);
    expect(submitted.snapshot.qa_lead_ids).toEqual(expect.arrayContaining([identities.output_pa.person_id, identities.pm1.person_id]));
    expect(submitted.snapshot.qa_lead_ids).toHaveLength(2);
    await expect(page).toHaveURL(new RegExp(`/applications/${submitted.id}$`));
    await page.reload();
    await expect(page.getByLabel("终端", { exact: true })).toHaveValue("子项目独立终端");
    await expect(page.getByLabel("终端", { exact: true })).toBeDisabled();
    const readonlyPa = page.locator(".ant-form-item").filter({ has: page.locator("label").filter({ hasText: /^PA$/ }) }).getByRole("textbox");
    await expect(readonlyPa).toHaveValue("—");
    await expect(readonlyPa).toBeDisabled();
    const qaReadOnly = page.locator(".ant-form-item").filter({ has: page.getByText("QA 负责人", { exact: true }) }).locator("input");
    await expect(qaReadOnly).toHaveValue("合成产出PA · SYNTH-OUTPUT_PA、合成PM一 · SYNTH-PM1");
    const reviewPage = await reviewer.newPage();
    await reviewPage.goto(`/todos/${submitted.todo_id}`);
    await expect(reviewPage.getByText("合成子项目独立客户", { exact: true })).toBeVisible();
    await expect(reviewPage.getByText("子项目独立终端", { exact: true })).toBeVisible();
    await expect(reviewPage.getByText("合成产出PA · SYNTH-OUTPUT_PA、合成PM一 · SYNTH-PM1", { exact: true })).toBeVisible();
    const result = await clickPost(reviewPage, `/api/v1/approvals/todos/${submitted.todo_id}/review`, "通过并立项");
    expect(result.project_id).toBeTruthy();
    const detail = await (await actor.request.get(`${base}projects/${result.project_id}`)).json();
    expect(detail.customer_id).toBe(identities.subproject_customer.id);
    expect(detail.project_code).toMatch(/^CHD/);
    expect(detail.pa_ids).toEqual([]);
    expect(detail.qa_lead_ids).toEqual(expect.arrayContaining([identities.output_pa.person_id, identities.pm1.person_id]));
    expect(detail.qa_lead_ids).toHaveLength(2);
  } finally { await actor.close(); await reviewer.close(); }
});

test("child draft, one PMO return/resubmit/withdraw/approve and accepted quote use real scoped HTTP", async ({ browser }, info) => {
  test.setTimeout(240_000);
  const actor = await session(browser, "pmo");
  const reviewer = await session(browser, "quotation_reviewer");
  const pa = await session(browser, "output_pa");
  const admin = await session(browser, "permission_admin");
  try {
    const parent = identities.subproject_parents.other;
    expect((await actor.request.get(`${base}projects/${parent.id}`)).status()).toBe(200);
    expect((await pa.request.get(`${base}subprojects/parent-options`)).status()).toBe(403);
    const page = await actor.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/applications");
    await page.getByRole("button", { name: "发起项目立项申请", exact: true }).click();
    await page.getByRole("menuitem", { name: "子项目立项", exact: true }).click();
    await expect(page).toHaveURL(/\/applications\/pmo\/subprojects\/new$/);
    const parentSelector = page.locator(".subproject-form").getByRole("combobox").first();
    await parentSelector.click();
    const searchedParents = page.waitForResponse(response => {
      const url = new URL(response.url());
      return response.request().method() === "GET" && url.pathname === `${base}subprojects/parent-options`
        && url.searchParams.get("search") === parent.code;
    });
    await parentSelector.fill(parent.code);
    expect((await searchedParents).status()).toBe(200);
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: parent.code }).click();
    await expect(page.getByRole("textbox", { name: "终端", exact: true })).toHaveValue("合成继承终端");
    await expect(page.getByRole("textbox", { name: "单价（CNY）", exact: true })).toHaveValue("");
    await expect(page.getByRole("combobox", { name: "PA", exact: true })).toBeEnabled();
    await page.getByLabel("子项目名称", { exact: true }).fill("合成跨PM子项目");
    // Historical incomplete drafts remain editable after the draft button is removed.
    const inheritanceResponse = await actor.request.get(`${base}subprojects/parents/${parent.id}/inheritance`);
    expect(inheritanceResponse.status()).toBe(200);
    const inherited = await inheritanceResponse.json();
    let application = await write(actor, `${base}subprojects/applications`, {
      initiation_entry: "PMO", pm_id: identities.subproject_pm.person_id,
      parent_id: parent.id, parent_version: inherited.parent_version,
      inheritance_token: inherited.inheritance_token, version: 0,
      project_name: "合成跨PM子项目", idempotency_key: randomUUID(),
    }) as Application;
    expect(application.can_submit).toBe(false);
    expect(application.requirement_id).toBeNull();
    expect(application.project_type).toBe("SUBPROJECT");
    expect(application.parent_name).toBe(application.snapshot.main_project_name);
    const applicationId = application.id;
    await page.goto("/applications");
    const search = page.getByRole("searchbox", { name: "搜索立项申请" });
    await search.fill("合成跨PM子项目"); await search.press("Enter");
    await page.getByRole("button", { name: "合成跨PM子项目", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/applications/${applicationId}$`));
    await choose(page, "计件");
    await page.getByRole("textbox", { name: "单价（CNY）", exact: true }).fill("0.125678");
    await expect(page.getByRole("button", { name: /提交立项及报价|提交立项及报价审核/, exact: true })).toBeEnabled();
    await page.screenshot({ path: info.outputPath("subproject-desktop.png"), fullPage: true, animations: "disabled" });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await expect(page.getByRole("button", { name: "保存草稿", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /提交立项及报价|提交立项及报价审核/, exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath("subproject-mobile.png"), fullPage: true, animations: "disabled" });
    application = await clickPost(page, `${base}subprojects/applications/${applicationId}/submit`, "发起立项申请");
    expect(application.status).toBe("SUBMITTED");
    await expect(page.getByLabel("子项目名称", { exact: true })).toBeDisabled();
    await expect(page.locator(".ant-form-item").filter({ has: page.getByText("PA", { exact: true }) }).locator("input")).toHaveValue("合成产出PA · SYNTH-OUTPUT_PA");
    const selfReview = await request(actor, `/api/v1/approvals/todos/${application.todo_id}/review`, { version: application.version, decision: "APPROVE", idempotency_key: randomUUID() });
    expect(selfReview.status()).toBe(403);
    const reviewPage = await reviewer.newPage();
    await reviewPage.goto(`/todos/${application.todo_id}`);
    await expect(reviewPage.getByText("子项目立项审核（含报价）", { exact: false })).toBeVisible();
    await expect(reviewPage.getByText("0.125678", { exact: true })).toBeVisible();
    await expect(reviewPage.getByText("合成产出PA · SYNTH-OUTPUT_PA", { exact: true })).toBeVisible();
    await reviewPage.getByRole("button", { name: "退回申请", exact: true }).click();
    await expect(reviewPage.getByText("请填写退回原因", { exact: true })).toBeVisible();
    await reviewPage.getByLabel("处理原因", { exact: true }).fill("合成退回修订报价");
    await clickPost(reviewPage, `/api/v1/approvals/todos/${application.todo_id}/review`, "退回申请");
    await page.reload();
    await expect(page.getByText("已退回", { exact: true }).first()).toBeVisible();
    await page.getByRole("textbox", { name: "单价（CNY）", exact: true }).fill("0.225678");
    application = await clickPost(page, `${base}subprojects/applications/${applicationId}/submit`, "发起立项申请");
    const cancelledTaskId = application.todo_id;
    await page.getByRole("button", { name: "撤回申请", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "撤回子项目立项申请" });
    await expect(dialog.getByRole("button", { name: "确认撤回" })).toBeDisabled();
    await dialog.getByRole("textbox", { name: "撤回原因", exact: true }).fill("合成主动撤回并保留历史");
    application = await clickPost(page, `${base}subprojects/applications/${applicationId}/withdraw`, "确认撤回");
    expect(application.status).toBe("WITHDRAWN");
    expect(application.withdrawal_history).toHaveLength(1);
    await expect(page.getByText("已撤回", { exact: true }).first()).toBeVisible();
    await page.goto("/applications");
    const candidateResponse = page.waitForResponse(response => {
      const url = new URL(response.url());
      return response.request().method() === "GET" && url.pathname === `${base}applications/candidates`
        && url.searchParams.get("search") === "合成跨PM子项目";
    });
    await search.fill("合成跨PM子项目");
    await search.press("Enter");
    const completedCandidates = await candidateResponse;
    expect(completedCandidates.status()).toBe(200);
    const candidates = await completedCandidates.json() as components["schemas"]["ApplicationCandidatePage"];
    expect(candidates.count).toBe(1);
    expect(candidates.items).toHaveLength(1);
    expect(candidates.items[0]).toMatchObject({ application_id: applicationId, project_type: "SUBPROJECT", status: "WITHDRAWN", requirement_id: null });
    const withdrawnRow = page.getByRole("row").filter({ has: page.getByRole("button", { name: "合成跨PM子项目", exact: true }) });
    await expect(withdrawnRow.getByText("已撤回", { exact: true })).toBeVisible();
    await withdrawnRow.getByRole("button", { name: "继续填写", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/applications/${applicationId}$`));
    await expect(page.getByText("已撤回", { exact: true }).first()).toBeVisible();
    await expect(page.getByRole("textbox", { name: "单价（CNY）", exact: true })).toHaveValue("0.225678");
    application = await clickPost(page, `${base}subprojects/applications/${applicationId}/submit`, "发起立项申请");
    expect(application.todo_id).not.toBe(cancelledTaskId);
    await reviewPage.goto(`/todos/${application.todo_id}`);
    const approved = await clickPost(reviewPage, `/api/v1/approvals/todos/${application.todo_id}/review`, "通过并立项");
    expect(approved.project_id).toBeGreaterThan(0);
    await page.reload();
    await page.getByRole("button", { name: "查看项目", exact: true }).click();
    const projectId = approved.project_id!;
    await expect(page).toHaveURL(new RegExp(`/projects/${projectId}$`));
    await expect(page.getByRole("button", { name: /试标/ })).toHaveCount(0);
    await expect(page.getByLabel("试标：不适用", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: /来源需求|需求快照/ })).toHaveCount(0);
    const project = await (await actor.request.get(`${base}projects/${projectId}`)).json();
    expect(project.status).toBe("OPERATING"); expect(project.requirement_id).toBeNull();
    expect(project.pm_id).toBe(identities.subproject_pm.person_id);
    expect(project.parent.project_code).toBe(parent.code);
    const projects = await (await actor.request.get(`${base}projects?search=合成跨PM子项目&offset=0&limit=20`)).json();
    expect(projects.count).toBe(1);
    const quotation = await (await actor.request.get(`${base}projects/${projectId}/quotation-context`)).json();
    expect(quotation.latest_quote).toMatchObject({ source_type: "SUBPROJECT", source_application_id: applicationId, status: "SUCCEEDED", unit_price: "0.225678" });
    for (const operation of ["can_create", "can_edit", "can_submit", "can_review", "can_requote"]) expect(quotation.capabilities[operation]).toBe(false);
    await page.goto(`/quotations/${projectId}`);
    await expect(page.getByText("初始报价已随子项目立项确认", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "提交项目报价", exact: true })).toHaveCount(0);
    await revisionGrant(admin, "pmo", ["request_quotation_amendment"]);
    await revisionGrant(admin, "quotation_reviewer", ["review_quotation_amendment", "apply_quotation_amendment"]);
    await page.reload();
    await page.getByRole("button", { name: "修改报价", exact: true }).click();
    await page.getByLabel("拟修改单价", { exact: true }).fill("0.325678");
    await page.getByLabel("修改原因", { exact: true }).fill("合成客户确认子项目调价");
    await clickPost(page, `${base}projects/${projectId}/quotation-amendments/preview`, "预览修改影响");
    const proposal = await clickPost<components["schemas"]["QuotationAmendmentOut"]>(page, `${base}projects/${projectId}/quotation-amendments`, "提交修改审核");
    expect(proposal.status).toBe("SUBMITTED");
    const unchanged = await (await actor.request.get(`${base}projects/${projectId}/quotation-context`)).json();
    expect(unchanged.latest_quote.unit_price).toBe("0.225678");
    expect((await request(actor, `${base}quotation-amendments/${proposal.id}/review`, { version: proposal.version, decision: "APPROVE" })).status()).toBe(403);
    const pending = await (await reviewer.request.get("/api/v1/approvals/todos?tab=PENDING&limit=100")).json();
    const revisionTask = pending.items.find((item: { amendment_id: number }) => item.amendment_id === proposal.id);
    expect(revisionTask.type).toBe("PROJECT_QUOTATION_AMENDMENT");
    await reviewPage.goto(`/todos/${revisionTask.id}`);
    await clickPost(reviewPage, `/api/v1/approvals/todos/${revisionTask.id}/review`, "通过修改并生效");
    const revised = await (await actor.request.get(`${base}projects/${projectId}/quotation-context`)).json();
    expect(revised.latest_quote).toMatchObject({ unit_price: "0.325678", source_type: "SUBPROJECT", source_application_id: applicationId });
    await reviewPage.goto(`/quotations/${projectId}/amend`);
    await reviewPage.getByLabel("拟修改单价", { exact: true }).fill("0.425678");
    await reviewPage.getByLabel("修改原因", { exact: true }).fill("合成PMO授权直接改价");
    await clickPost(reviewPage, `${base}projects/${projectId}/quotation-amendments/preview`, "预览修改影响");
    await reviewPage.screenshot({ path: info.outputPath("child-amendment-desktop.png"), fullPage: true, animations: "disabled" });
    await reviewPage.setViewportSize({ width: 390, height: 844 });
    expect(await reviewPage.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await reviewPage.screenshot({ path: info.outputPath("child-amendment-mobile.png"), fullPage: true, animations: "disabled" });
    await clickPost(reviewPage, `${base}projects/${projectId}/quotation-amendments`, "保存并生效");
    const direct = await (await actor.request.get(`${base}projects/${projectId}/quotation-context`)).json();
    expect(direct.latest_quote.unit_price).toBe("0.425678");
    const original = await (await actor.request.get(`${base}applications/${applicationId}`)).json();
    expect(original.quotation.unit_price).toBe("0.225678");
    await revisionGrant(admin, "quotation_reviewer", [process.env.PROJECT_E2E_MODE === "LEGACY" ? "view_settlement" : "view_settlement_invoice"]);
    const financialProject = await (await reviewer.request.get(`${base}projects/${projectId}`)).json();
    expect(financialProject.can_view_settlement_invoice).toBe(true);
    await reviewPage.setViewportSize({ width: 1440, height: 1000 });
    await reviewPage.goto(`/projects/${projectId}/finance`);
    await expect(reviewPage.getByRole("tab", { name: "报价财务差额", exact: true })).toBeVisible();
    await reviewPage.getByRole("tab", { name: "报价财务差额", exact: true }).click();
    await expect(reviewPage.getByRole("region", { name: "报价财务差额", exact: true })).toBeVisible();
    const tasks = await (await actor.request.get("/api/v1/approvals/todos?tab=INITIATED&offset=0&limit=20")).json();
    const related = tasks.items.filter((task: { application_id: number; type: string }) => task.application_id === applicationId);
    expect(related).toHaveLength(3);
    expect(related.every((task: { type: string }) => task.type === "PROJECT_SUBPROJECT")).toBe(true);
    expect(errors).toEqual([]);
  } finally { await actor.close(); await reviewer.close(); await pa.close(); await admin.close(); }
});

test("own project fixes its parent and revoked create access clears browser and denies writes", async ({ browser }) => {
  const actor = await session(browser, "pmo");
  const revoked = await session(browser, "subproject_revoked");
  const admin = await session(browser, "permission_admin");
  try {
    const own = identities.subproject_parents.own;
    const page = await actor.newPage();
    await page.goto(`/projects/${own.id}`);
    await page.getByRole("button", { name: "更多操作", exact: true }).click();
    await page.getByRole("menuitem", { name: "发起子项目立项", exact: true }).click();
    await expect(page.getByRole("textbox", { name: "固定主项目", exact: true })).toHaveValue(own.name);
    await expect(page.getByRole("textbox", { name: "固定主项目", exact: true })).toBeDisabled();
    await page.getByLabel("子项目名称", { exact: true }).fill("合成固定主项目一次提交");
    await choose(page, "计件");
    await page.getByLabel("单价（CNY）", { exact: true }).fill("0.5");
    const submission = page.waitForResponse(response => response.request().method() === "POST"
      && new RegExp(`^${base}subprojects/applications/\\d+/submit$`).test(new URL(response.url()).pathname));
    await page.getByRole("button", { name: /提交立项及报价|提交立项及报价审核/, exact: true }).click();
    const completed = await submission;
    expect(completed.status()).toBe(200);
    const saved = await completed.json() as Application;
    expect(saved.status).toBe("SUBMITTED");
    await expect(page).toHaveURL(new RegExp(`/applications/${saved.id}$`));
    expect(saved.entry_source).toBe("PROJECT_DETAIL"); expect(saved.parent_id).toBe(own.id);
    const deniedPage = await revoked.newPage();
    await deniedPage.goto("/applications/subprojects/new");
    await expect(deniedPage.getByLabel("子项目名称", { exact: true })).toHaveCount(0);
    const change = { kind: "exception", id: identities.subproject_revoked.creation_scope_id, person_id: identities.subproject_revoked.person_id, effect: "allow", is_active: false, reason: "合成撤销子项目创建权", scopes: [{ permission_code: "annotation.create_subproject", scope: "self" }] };
    const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
    await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
    expect((await revoked.request.get(`${base}subprojects/parent-options`)).status()).toBe(403);
    const result = await request(revoked, `${base}subprojects/applications`, { parent_id: own.id, parent_version: 1, inheritance_token: "forbidden", version: 0, entry_source: "CREATE", idempotency_key: randomUUID() });
    expect(result.status()).toBe(403);
    await deniedPage.reload();
    await expect(deniedPage.getByLabel("子项目名称", { exact: true })).toHaveCount(0);
  } finally { await actor.close(); await revoked.close(); await admin.close(); }
});
