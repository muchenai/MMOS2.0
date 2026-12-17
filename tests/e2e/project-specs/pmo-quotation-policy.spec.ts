import { mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { randomUUID } from "node:crypto";
import { test, expect, type Browser, type BrowserContext, type Page } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const approvals = "/api/v1/approvals/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const evidence = resolve("../../scratch/pmo-quotation-policy-evidence");
test.use({ actionTimeout: 15_000 });
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function request(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  return context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
}
async function write(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const response = await request(context, path, data, method);
  expect(response.status(), await response.text()).toBe(200); return response.json();
}
async function read(context: BrowserContext, path: string) {
  const response = await context.request.get(path); expect(response.status(), await response.text()).toBe(200); return response.json();
}
async function grant(admin: BrowserContext, actor: string, operations: string[]) {
  for (const code of operations) {
    const change = { kind: "exception", person_id: identities[actor].person_id, effect: "allow", reason: "隔离报价策略浏览器明确授权", scopes: [{ permission_code: `annotation.${code}`, scope: "all" }] };
    const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
    await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
  }
}
async function publish(config: BrowserContext, kind: string, mode: string) {
  const current = await read(config, `${approvals}quotation-policies/${kind}`);
  const body = { version: current.version, mode, person_ids: [identities.quotation_reviewer.person_id], departments: [], reason: "合成报价策略验收" };
  const preview = await write(config, `${approvals}quotation-policies/${kind}/preview`, body);
  return write(config, `${approvals}quotation-policies/${kind}`, { ...body, preview_token: preview.preview_token }, "PUT");
}
async function clickWrite(page: Page, name: string, suffix: string, method = "POST") {
  const pending = page.waitForResponse(response => response.request().method() === method && new URL(response.url()).pathname.endsWith(suffix));
  await page.getByRole("button", { name, exact: true }).click(); const response = await pending;
  expect(response.status(), await response.text()).toBe(200); return response.json();
}
async function choose(page: Page, label: string, text: string) {
  const input = page.getByLabel(label, { exact: true }); await input.click();
  if (label === "QA 负责人" || label === "项目 PM") await input.fill(text);
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: text }).click(); await input.press("Escape");
}
async function capture(page: Page, name: string) {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); window.scrollTo(0, 0); });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  mkdirSync(evidence, { recursive: true });
  await page.screenshot({ path: resolve(evidence, `${process.env.PROJECT_E2E_MODE}-${name}.png`), fullPage: true, animations: "disabled" });
}
test("PM remains read-only while independent policies control PMO child, ordinary quote and amendment", async ({ browser }) => {
  test.setTimeout(240_000);
  const admin = await session(browser, "permission_admin"), pmo = await session(browser, "pmo"), pm = await session(browser, "pm1"), oldChildPm = await session(browser, "subproject_pm"), reviewer = await session(browser, "quotation_reviewer"), config = await session(browser, "routing_config");
  try {
    await grant(admin, "pmo", ["assign_application_pm", "create_subproject", "view_application", "edit_application", "submit_application", "bypass_quotation_review", "request_quotation_amendment", "apply_quotation_amendment"]);
    await grant(admin, "quotation_reviewer", ["view_application", "approve_application", "return_application", "view_quotation", "review_quotation", "review_quotation_amendment"]);
    const pmCaps = await read(pm, `${base}capabilities`);
    expect(pmCaps.operations["annotation.change_quotation"]).toBe(false);
    expect(pmCaps.operations["annotation.create_subproject"]).toBe(false);
    const parent = identities.subproject_parents.own.id;
    const denied = await request(oldChildPm, `${base}subprojects/applications`, { parent_id: parent, parent_version: 1, inheritance_token: "forged", idempotency_key: randomUUID() });
    expect(denied.status()).toBe(403);
    const pmPage = await oldChildPm.newPage(); await pmPage.goto(`/applications/subprojects/new/parent/${parent}`);
    await expect(pmPage.getByRole("textbox", { name: "子项目名称", exact: true })).toHaveCount(0);
    const page = await pmo.newPage();
    async function child(title: string, direct: boolean) {
      await page.goto(`/applications/subprojects/new/parent/${parent}`);
      await page.getByLabel("子项目名称", { exact: true }).fill(title);
      await choose(page, "项目 PM", "合成PM一");
      await choose(page, "客户", "SYNTH-CHILD");
      await choose(page, "QA 负责人", "合成产出PA");
      await choose(page, "计价方式", "计件");
      await page.getByLabel("单价（CNY）", { exact: true }).fill("1.250001");
      await page.getByRole("checkbox", { name: "已确认此报价适用于当前选择的客户" }).check();
      await expect(page.getByRole("combobox", { name: "PA", exact: true })).toBeEnabled();
      await capture(page, direct ? "child-inline-direct-form" : "child-inline-required-form");
      const saved = page.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname.endsWith("/subprojects/applications")).then(async response => {
        expect(response.status(), await response.text()).toBe(200);
        const application = await response.json();
        expect(application[direct ? "can_direct_initiate" : "can_submit"], JSON.stringify(application.submission_policy)).toBe(true);
      });
      const pending = page.waitForResponse(response => response.request().method() === "POST" && new RegExp(`/subprojects/applications/\\d+/${direct ? "direct-initiate" : "submit"}$`).test(new URL(response.url()).pathname));
      const submitted = Promise.all([saved, pending]);
      await page.getByRole("button", { name: "提交立项及报价", exact: true }).click();
      const [, response] = await submitted; expect(response.status(), await response.text()).toBe(200); return response.json();
    }
    await publish(config, "SUBPROJECT_INITIAL", "AUTHORIZED_BYPASS");
    const direct = await child("合成PMO直接立项报价", true);
    expect(direct.status).toBe("APPROVED"); expect(direct.project_id).toBeTruthy(); expect(direct.todo_id).toBeNull();
    const quoteContext = await read(pm, `${base}projects/${direct.project_id}/quotation-context`);
    expect(quoteContext.latest_quote.source_type).toBe("SUBPROJECT");
    expect(quoteContext.latest_quote.unit_price).toBe("1.250001");
    expect(quoteContext.capabilities.can_edit).toBe(false); expect(quoteContext.capabilities.can_request_amendment).toBe(false);
    const pmQuote = await pm.newPage(); await pmQuote.goto(`/quotations/${direct.project_id}`);
    await expect(pmQuote.getByText("1.250001", { exact: true }).first()).toBeVisible();
    await expect(pmQuote.getByRole("button", { name: "修改报价", exact: true })).toHaveCount(0); await capture(pmQuote, "pm-read-only");
    await publish(config, "SUBPROJECT_INITIAL", "REQUIRED");
    const pending = await child("合成必须审批冻结子项目", false);
    expect(pending.status).toBe("SUBMITTED"); expect(pending.project_id).toBeNull(); expect(pending.can_convert_to_direct).toBe(false);
    await publish(config, "SUBPROJECT_INITIAL", "AUTHORIZED_BYPASS");
    expect((await request(pmo, `${base}subprojects/applications/${pending.id}/direct-initiate`, { version: pending.version, idempotency_key: randomUUID() })).status()).toBe(409);
    const reviewPage = await reviewer.newPage(); await reviewPage.goto(`/todos/${pending.todo_id}`);
    await expect(reviewPage.getByText(/本轮审批规则 · 子项目立项及初始报价 · 必须审批/)).toBeVisible();
    await expect(reviewPage.getByText("1.250001", { exact: true })).toBeVisible(); await capture(reviewPage, "pending-composite-approval");
    await clickWrite(reviewPage, "通过并立项", `/todos/${pending.todo_id}/review`);
    await reviewPage.reload(); const handled = await read(reviewer, `${approvals}todos/${pending.todo_id}`); expect(handled.application).toBeNull();
    await expect(reviewPage.getByText("1.250001", { exact: true })).toBeVisible();
    await expect(reviewPage.getByRole("button", { name: "通过并立项", exact: true })).toHaveCount(0);
    // PM initiates and records trial; the PMO is the quotation writer.
    const requirement = await write(pmo, `${base}requirements`, { name: "合成普通报价策略", customer_id: identities.subproject_customer.id, business_type: "文本", pricing_method: "计件" });
    const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
    const draft = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: randomUUID() });
    const prepared = await write(pm, `${base}applications/${draft.id}`, { version: draft.version, project_name: "合成普通报价策略", task_type: "文本", start_date: "2026-10-01" }, "PATCH");
    const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: prepared.version });
    const approved = await write(pmo, `${base}applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
    const trials = await read(pm, `${base}trials?limit=100`); const trial = trials.items.find((row: { project_id: number }) => row.project_id === approved.project_id);
    await write(pm, `${base}trials/${trial.trial_id}/result`, { version: trial.version, result: "SUCCESS" });
    await publish(config, "ORDINARY_QUOTATION", "REQUIRED");
    await page.goto(`/quotations/${approved.project_id}/edit`); await page.getByLabel("单价", { exact: true }).fill("2.500001");
    await expect(page.getByText(/本次报价规则 · 普通项目首次报价 · 必须审批/)).toBeVisible();
    const quote = await clickWrite(page, "提交项目报价", "/quotations"); expect(quote.status).toBe("SUBMITTED");
    await write(reviewer, `${base}quotations/${quote.quote_id}/review`, { version: quote.version, decision: "APPROVE" });
    await publish(config, "QUOTATION_AMENDMENT", "REQUIRED");
    await page.goto(`/quotations/${approved.project_id}/amend`); await page.getByLabel("拟修改单价", { exact: true }).fill("3.500001"); await page.getByLabel("修改原因", { exact: true }).fill("合成客户确认调整");
    await expect(page.getByRole("button", { name: "保存并生效", exact: true })).toHaveCount(0);
    await clickWrite(page, "预览修改影响", "/quotation-amendments/preview");
    const amendment = await clickWrite(page, "提交修改审核", "/quotation-amendments"); expect(amendment.status).toBe("SUBMITTED");
    const context = await read(pmo, `${base}projects/${approved.project_id}/quotation-context`); expect(context.latest_quote.unit_price).toBe("2.500001");
    const todos = await read(reviewer, `${approvals}todos?tab=PENDING&limit=100`);
    const amendmentTask = todos.items.find((row: { amendment_id?: number }) => row.amendment_id === amendment.id);
    expect(amendmentTask).toBeTruthy(); await reviewPage.goto(`/todos/${amendmentTask.id}`);
    await clickWrite(reviewPage, "通过修改并生效", `/todos/${amendmentTask.id}/review`);
    expect((await read(pmo, `${base}projects/${approved.project_id}/quotation-context`)).latest_quote.unit_price).toBe("3.500001");
    const policyPage = await config.newPage(); await policyPage.goto("/project-group-settings"); await policyPage.getByRole("tab", { name: "报价审批", exact: true }).click();
    await expect(policyPage.getByText("已发布 · 必须审批", { exact: true })).toBeVisible();
    await policyPage.getByLabel("变更原因", { exact: true }).fill("通过真实配置页面复核发布");
    await clickWrite(policyPage, "核对审批人", "/quotation-policies/ORDINARY_QUOTATION/preview");
    await clickWrite(policyPage, "保存并生效", "/quotation-policies/ORDINARY_QUOTATION", "PUT");
    await expect(policyPage.getByText("报价审批设置已保存生效", { exact: true })).toBeVisible(); await capture(policyPage, "published-policy-settings");
  } finally { for (const context of [admin, pmo, pm, oldChildPm, reviewer, config]) await context.close(); }
});
