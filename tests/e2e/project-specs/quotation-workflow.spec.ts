import { randomUUID } from "node:crypto";
import { readFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const captures = resolve(`test-results/project-${process.env.PROJECT_E2E_MODE}/quotation-ui`);
test.use({ actionTimeout: 15_000 });
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown, expected = 200, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(expected);
  return response.json();
}
async function requireIndependentReview(admin: BrowserContext) {
  const change = { kind: "exception", person_id: identities.pmo.person_id, effect: "deny", reason: "合成PMO报价写入与免审分离", scopes: [{ permission_code: "annotation.bypass_quotation_review", scope: "all" }] };
  const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
  const saved = await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
  return { ...change, id: saved.id };
}
async function releaseReviewRestriction(admin: BrowserContext, original: Awaited<ReturnType<typeof requireIndependentReview>>) {
  const change = { ...original, is_active: false, reason: "结束本用例显式免审限制" };
  const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
  await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
}
async function grantPmo(admin: BrowserContext, codes: string[]) {
  const granted: Record<string, unknown>[] = [];
  for (const code of codes) {
    const change = { kind: "exception", person_id: identities.pmo.person_id, effect: "allow", reason: "隔离浏览器验收明确授权", scopes: [{ permission_code: `annotation.${code}`, scope: "all" }] };
    const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
    const saved = await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
    granted.push({ ...change, id: saved.id });
  }
  return granted;
}
async function revokePmo(admin: BrowserContext, granted: Record<string, unknown>[]) {
  for (const exception of granted) {
    const revoke = { ...exception, is_active: false, reason: "结束隔离浏览器验收，撤回临时例外" };
    const preview = await write(admin, "/api/v1/iam/authorization/preview", revoke);
    await write(admin, "/api/v1/iam/authorization/save", { ...revoke, preview_token: preview.preview_token });
  }
}
async function candidate(admin: BrowserContext, pmo: BrowserContext, pm: BrowserContext, title: string, signing = false) {
  const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `${title}客户`, requires_quotation_signing: signing });
  const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
  const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
  const draft = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `claim-${title}` });
  const prepared = await write(pm, `${base}applications/${draft.id}`, { version: draft.version, project_name: title, task_type: "文本", start_date: "2026-09-30" }, 200, "PATCH");
  const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: prepared.version });
  const approved = await write(pmo, `${base}applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
  const pmTrial = await (await pm.request.get(`${base}projects/${approved.project_id}/trial`)).json();
  expect(pmTrial).toMatchObject({ can_record_result: false, can_record_failure: false });
  await write(pm, `${base}trials/${pmTrial.trial_id}/result`, { version: pmTrial.version, result: "SUCCESS" }, 403);
  const trialPage = await pmo.newPage();
  try {
    await trialPage.goto("/trials");
    const row = trialPage.getByRole("row", { name: new RegExp(title) });
    await row.getByRole("button", { name: "试标成功", exact: true }).click();
    await expect(trialPage).toHaveURL(/\/trials$/);
    const passed = trialPage.waitForResponse(response => /\/trials\/\d+\/result$/.test(new URL(response.url()).pathname) && response.request().method() === "POST");
    await trialPage.getByRole("button", { name: "确认成功", exact: true }).click();
    expect((await passed).status()).toBe(200);
    await expect(trialPage).toHaveURL(new RegExp(`/quotations/${approved.project_id}$`));
    const context = await (await pm.request.get(`${base}projects/${approved.project_id}/quotation-context`)).json();
    expect(context.capabilities.can_create).toBe(false);
    expect(context.capabilities.can_request_amendment).toBe(false);
  } finally { await trialPage.close(); }
  return approved.project_id as number;
}
async function price(page: Page, value: string) {
  await page.getByLabel("计价方式", { exact: true }).click();
  const choices = page.locator(".ant-select-dropdown:visible .ant-select-item-option-content");
  await expect(choices).toHaveText(["包时", "包天", "包月", "计件"]);
  await choices.filter({ hasText: "计件" }).click();
  await page.getByLabel("单价", { exact: true }).fill(value);
}
async function submit(page: Page) {
  const response = page.waitForResponse(response => response.request().method() === "POST" && /\/quotations(?:\/\d+\/submit)?$/.test(new URL(response.url()).pathname));
  await page.getByRole("region", { name: "项目报价", exact: true }).getByRole("button", { name: "提交项目报价", exact: true }).click();
  const result = await response; expect(result.status()).toBe(200); return result.json();
}

for (const signing of [false, true]) {
  test(`PMO submits quotation directly with signing=${signing}`, async ({ browser }) => {
    test.setTimeout(120_000);
    const admin = await session(browser, "permission_admin");
    const pmo = await session(browser, "pmo");
    const pm = await session(browser, "pm1");
    const granted = await grantPmo(admin, ["bypass_quotation_review"]);
    try {
      const id = await candidate(admin, pmo, pm, `PMO直接报价-${signing}-${Date.now()}`, signing);
      const page = await pmo.newPage();
      await page.goto(`/quotations/${id}/edit`);
      await price(page, "2.500000");
      await expect(page.getByLabel("确认时间（北京时间）")).toHaveCount(0);
      const quote = await submit(page);
      expect(quote.status).toBe("SUCCEEDED");
      expect(quote.project_status).toBe("OPERATING");
      expect(quote.signing_file_id).toBeNull();
      const signingState = await (await pm.request.get(`${base}projects/${id}/signing`)).json();
      expect(signingState.state).toBe(signing ? "PENDING" : "NOT_REQUIRED");
      await expect(page).toHaveURL(new RegExp(`/quotations/${id}$`));
      await expect(page.getByRole("region", { name: "项目报价", exact: true }).getByText("进行中", { exact: true })).toBeVisible();
      const detail = await (await pmo.request.get(`${base}quotations/${quote.quote_id}`)).json();
      expect(detail.capabilities.can_review).toBe(false);
      expect(detail.events.filter((event: { action: string }) => event.action === "APPROVE")).toHaveLength(1);
    } finally {
      try { await revokePmo(admin, granted); }
      finally { await Promise.all([admin, pmo, pm].map(context => context.close())); }
    }
  });
}

test("quotation drafts, immutable returns, independent review and planned start use real isolated HTTP", async ({ browser }) => {
  test.setTimeout(150_000);
  const admin = await session(browser, "permission_admin"); const pmo = await session(browser, "pmo"); const pm = await session(browser, "pm1"); const other = await session(browser, "pm2"); const reviewer = await session(browser, "quotation_reviewer");
  const title = `报价闭环合成-${Date.now()}`;
  const restriction = await requireIndependentReview(admin);
  try {
    const id = await candidate(admin, pmo, pm, title);
    const writerPage = await pmo.newPage(); const reviewPage = await reviewer.newPage();
    const renderingErrors: string[] = [];
    for (const page of [writerPage, reviewPage]) {
      page.on("pageerror", error => renderingErrors.push(error.message));
      page.on("console", message => {
        if (message.type() === "error" && /NaN|CSS stylesheet|height css/i.test(message.text())) renderingErrors.push(message.text());
      });
    }
    await writerPage.goto("/quotations");
    await writerPage.getByRole("tab", { name: "待报价", exact: true }).click();
    const row = writerPage.getByRole("row", { name: new RegExp(title) }); await expect(row).toBeVisible();
    mkdirSync(captures, { recursive: true }); await writerPage.screenshot({ path: resolve(captures, "quotation-list.png"), fullPage: true });
    await row.getByRole("button", { name: "提交项目报价", exact: true }).click();
    await expect(writerPage).toHaveURL(new RegExp(`/quotations/${id}$`));
    const drawer = writerPage.getByRole("region", { name: "项目报价", exact: true });
    await expect(writerPage.getByLabel("单价", { exact: true })).toBeVisible();
    await expect(drawer.getByRole("tab", { name: "报价内容", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(drawer.getByText("项目关联字段", { exact: true })).toHaveCount(0);
    await expect(drawer.getByText("客户报价确认资料", { exact: true })).toHaveCount(0);
    await writerPage.screenshot({ path: resolve(captures, "quotation-form.png"), fullPage: true });
    await drawer.getByRole("button", { name: "提交项目报价", exact: true }).scrollIntoViewIfNeeded();
    await writerPage.screenshot({ path: resolve(captures, "quotation-form-bottom.png"), fullPage: true });
    await writerPage.setViewportSize({ width: 390, height: 844 });
    await expect(writerPage.locator(".quotation-form-grid")).toHaveCSS("grid-template-columns", /^\d+(?:\.\d+)?px$/);
    for (const field of [writerPage.getByLabel("计价方式", { exact: true }), writerPage.getByLabel("项目计划", { exact: true }), drawer.getByRole("button", { name: "提交项目报价", exact: true })]) {
      await field.scrollIntoViewIfNeeded(); const bounds = await field.boundingBox(); expect(bounds).not.toBeNull();
      expect(bounds!.x).toBeGreaterThanOrEqual(0); expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
    }
    await writerPage.getByRole("heading", { name: "项目报价", exact: true }).scrollIntoViewIfNeeded();
    await writerPage.screenshot({ path: resolve(captures, "quotation-form-mobile.png"), fullPage: true });
    await writerPage.setViewportSize({ width: 1440, height: 1000 });
    const saved = writerPage.waitForResponse(response => response.url().endsWith("/quotations") && response.request().method() === "POST");
    await drawer.getByRole("button", { name: "保存草稿", exact: true }).click(); expect((await saved).status()).toBe(200);
    await price(writerPage, "1.1234567"); await drawer.getByRole("button", { name: "提交项目报价", exact: true }).click();
    await expect(drawer.getByText("单价须为正数，最多六位小数、十二位整数", { exact: true })).toBeVisible();
    await writerPage.getByLabel("单价", { exact: true }).fill("1.123456");
    await writerPage.getByLabel("项目计划", { exact: true }).fill("分两期执行的合成计划");
    await writerPage.getByLabel("理论产值", { exact: true }).fill("按阶段描述产值");
    for (const label of ["项目计划", "理论产值"]) {
      const bounds = await writerPage.getByLabel(label, { exact: true }).boundingBox();
      expect(bounds!.height).toBeGreaterThan(20);
      expect(Number.isFinite(bounds!.height)).toBe(true);
    }
    await writerPage.getByLabel("理论利润测算表", { exact: true }).fill("https://example.com/synthetic-profit");
    await expect(writerPage.getByLabel("单价", { exact: true })).toHaveValue("1.123456");
    await expect(writerPage.getByLabel("项目计划", { exact: true })).toHaveValue("分两期执行的合成计划");
    const first = await submit(writerPage);
    await expect(writerPage).toHaveURL(new RegExp(`/quotations/${id}$`));
    await expect(drawer.getByText("当前报价", { exact: true })).toBeVisible();
    await expect(drawer.getByRole("button", { name: "通过报价", exact: true })).toHaveCount(0);
    await writerPage.goBack();
    await expect(writerPage).toHaveURL(/\/quotations$/);
    await expect(writerPage.getByRole("tab", { name: "全部", exact: true })).toBeVisible();
    await writerPage.goto(`/quotations/${id}`);
    await write(pm, `${base}quotations/${first.quote_id}/review`, { version: first.version, decision: "APPROVE" }, 403);
    await write(pmo, `${base}quotations/${first.quote_id}/review`, { version: first.version, decision: "APPROVE" }, 403);
    expect((await other.request.get(`${base}projects/${id}/quotation-context`)).status()).toBe(404);
    await reviewPage.goto(`/quotations/${id}`); const review = reviewPage.getByRole("region", { name: "项目报价", exact: true });
    await review.getByRole("button", { name: "退回报价", exact: true }).click(); await expect(review.getByText("请填写退回原因", { exact: true })).toBeVisible();
    const reasonInput = reviewPage.getByLabel("处理原因", { exact: true });
    await expect(review.getByText("0 / 1000", { exact: true })).toBeVisible();
    await reasonInput.fill("退".repeat(1001));
    await expect(reasonInput).toHaveValue("退".repeat(1000));
    await expect(review.getByText("1000 / 1000", { exact: true })).toBeVisible();
    await write(reviewer, `${base}quotations/${first.quote_id}/review`, { version: first.version, decision: "RETURN", reason: "退".repeat(1001) }, 422);
    await reviewPage.getByLabel("处理原因", { exact: true }).fill("补充执行计划");
    await expect(review.getByText("6 / 1000", { exact: true })).toBeVisible();
    const returned = reviewPage.waitForResponse(response => response.url().endsWith(`/quotations/${first.quote_id}/review`));
    await review.getByRole("button", { name: "退回报价", exact: true }).click(); expect((await returned).status()).toBe(200);
    await writerPage.reload();
    await drawer.getByRole("button", { name: "提交项目报价", exact: true }).click();
    await expect(writerPage.getByLabel("项目计划", { exact: true })).toHaveValue("分两期执行的合成计划");
    await writerPage.getByLabel("单价", { exact: true }).fill("2.000001");
    const second = await submit(writerPage); expect(second.quote_id).not.toBe(first.quote_id); expect(second.previous_quote_id).toBe(first.quote_id); expect(second.round).toBe(2);
    const history = await (await pm.request.get(`${base}quotations/${first.quote_id}`)).json(); expect(history.unit_price).toBe("1.123456"); expect(history.status).toBe("RETURNED");
    await reviewPage.goto("/todos");
    const todo = reviewPage.getByRole("row", { name: new RegExp(title) });
    const todoLoaded = reviewPage.waitForResponse(response => /\/todos\/\d+$/.test(new URL(response.url()).pathname) && response.request().method() === "GET");
    await todo.getByRole("button", { name: "处理", exact: true }).click();
    expect((await todoLoaded).status()).toBe(200);
    await expect(reviewPage.getByText("按阶段描述产值", { exact: true })).toBeVisible();
    await expect(reviewPage.getByText("2.000001", { exact: true })).toBeVisible();
    const approved = reviewPage.waitForResponse(response => /\/todos\/\d+\/review$/.test(new URL(response.url()).pathname));
    await reviewPage.getByRole("button", { name: "通过报价", exact: true }).click(); expect((await approved).status()).toBe(200);
    await writerPage.reload();
    await expect(drawer.getByRole("button", { name: "开始执行", exact: true })).toHaveCount(0);
    await expect(drawer.getByText("进行中", { exact: true })).toBeVisible();
    // Return to the list and open the succeeded quotation result.
    await writerPage.getByRole("button", { name: "返回列表", exact: true }).click(); await expect(writerPage).toHaveURL(/\/quotations$/);
    await writerPage.getByRole("tab", { name: "报价结果", exact: true }).click();
    await writerPage.getByRole("row", { name: new RegExp(title) }).getByRole("button", { name: "查看详情", exact: true }).click();
    await expect(writerPage).toHaveURL(new RegExp(`/quotations/${id}$`));
    await writerPage.goto(`/projects/${id}`);
    await expect(writerPage.getByRole("heading", { name: title, exact: true })).toBeVisible();
    await writerPage.goto(`/projects/${id}/stages/quotation`); await expect(writerPage.getByRole("button", { name: "登记报价确认", exact: true })).toHaveCount(0);
    const projectsLoaded = writerPage.waitForResponse(response => new URL(response.url()).pathname === `${base}projects` && response.request().method() === "GET");
    await writerPage.goto("/projects");
    expect((await projectsLoaded).status()).toBe(200);
    const stages = writerPage.getByRole("navigation", { name: `${title}的项目阶段`, exact: true });
    const trial = stages.getByRole("link", { name: "试标：试标成功", exact: true });
    await expect(trial).toHaveClass(/erp-stage-tone--complete/);
    await expect(trial).toHaveAttribute("href", `/trials/${id}`);
    await expect(stages.getByRole("link", { name: "报价：已完成", exact: true })).toHaveClass(/erp-stage-tone--complete/);
    await expect(stages.getByRole("link", { name: "执行：进行中", exact: true })).toHaveClass(/erp-stage-tone--active/);
    expect(renderingErrors).toEqual([]);
  } finally { await releaseReviewRestriction(admin, restriction); await Promise.all([admin, pmo, pm, other, reviewer].map(context => context.close())); }
});

test("quotation success without a plan starts execution automatically and revoked access clears the drawer", async ({ browser }) => {
  test.setTimeout(90_000);
  const admin = await session(browser, "permission_admin"); const pmo = await session(browser, "pmo"); const pm = await session(browser, "pm1");
  const reviewer = await session(browser, "quotation_reviewer");
  const restriction = await requireIndependentReview(admin);
  try {
    const id = await candidate(admin, pmo, pm, `无计划报价合成-${Date.now()}`);
    const writer = await pmo.newPage(); await writer.goto(`/quotations/${id}`); await price(writer, "3.5"); const quotation = await submit(writer);
    const reviewed = await write(reviewer, `${base}quotations/${quotation.quote_id}/review`, { version: quotation.version, decision: "APPROVE", reason: "合成审核" }); expect(reviewed.project_status).toBe("OPERATING");
    const page = await pm.newPage();
    const refreshedQuote = page.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${id}/quotation-context` && response.request().method() === "GET");
    await page.goto(`/quotations/${id}`); expect((await refreshedQuote).status()).toBe(200);
    await expect(page.getByRole("region", { name: "项目报价", exact: true }).getByText("进行中", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "开始执行", exact: true })).toHaveCount(0);
    const project = await (await admin.request.get(`${base}projects/${id}`)).json();
    await write(admin, `${base}projects/${id}/reassign`, { version: project.version, pm_id: identities.pm2.person_id, reason: "合成权限收回" });
    await page.reload(); await expect(page.getByText(/已清除页面资料/)).toBeVisible();
    await expect(page.getByRole("region", { name: "项目报价", exact: true }).getByText("项目关联字段", { exact: true })).toHaveCount(0);
    await pm.clearCookies(); await page.getByRole("region", { name: "项目报价", exact: true }).getByRole("button", { name: /^重\s*试$/ }).click();
    await expect(page.getByRole("button", { name: "使用飞书登录", exact: true })).toBeVisible();
  } finally { await releaseReviewRestriction(admin, restriction); await Promise.all([admin, pmo, pm, reviewer].map(context => context.close())); }
});

test("PMO maintains signing independently before quotation and PM reads it", async ({ browser }) => {
  test.setTimeout(120_000);
  const [admin, pmo, pm, other] = await Promise.all(["permission_admin", "pmo", "pm1", "pm2"].map(role => session(browser, role)));
  const granted = await grantPmo(admin, process.env.PROJECT_E2E_MODE === "LEGACY" ? ["bypass_quotation_review"] : ["manage_project_signing", "bypass_quotation_review"]);
  try {
    const title = `独立签单合成-${Date.now()}`;
    const id = await candidate(admin, pmo, pm, title, true);
    expect((await (await pmo.request.get(`${base}projects/${id}/quotation-context`)).json()).latest_quote).toBeNull();
    const page = await pmo.newPage();
    await page.goto("/todos");
    await page.getByRole("tab", { name: "签单待办", exact: true }).click();
    const task = page.getByRole("row", { name: new RegExp(title) });
    await task.getByRole("button", { name: "填写签单", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${id}/signing$`));
    await page.getByRole("button", { name: "填写签单", exact: true }).click();
    const panel = page.getByRole("dialog");
    await panel.getByRole("button", { name: "保存签单", exact: true }).click();
    await expect(panel.getByText("请填写确认时间", { exact: true })).toBeVisible();
    await expect(panel.getByText("请上传签单凭证", { exact: true })).toBeVisible();
    await panel.getByLabel("AIDP项目ID", { exact: true }).fill("AIDP-E2E");
    const at = panel.getByLabel("确认时间（北京时间）", { exact: true });
    await at.fill("2026-10-14 10:30"); await at.press("Enter"); await at.press("Tab");
    const uploaded = page.waitForResponse(response => new URL(response.url()).pathname === "/api/v1/integrations/files" && response.request().method() === "POST");
    await panel.getByLabel("上传受控文件").setInputFiles({ name: "signing.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") });
    const upload = await uploaded; expect(upload.status()).toBe(200); const file = await upload.json();
    await expect(panel.getByRole("button", { name: "signing.png", exact: true })).toBeVisible();
    mkdirSync(captures, { recursive: true });
    await page.screenshot({ path: resolve(captures, "project-signing-modal-desktop.png"), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: resolve(captures, "project-signing-modal-mobile.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 1100 });
    const saved = page.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${id}/signing` && response.request().method() === "PUT");
    await panel.getByRole("button", { name: "保存签单", exact: true }).click();
    const result = await saved; expect(result.status()).toBe(200);
    const body = await result.json(); expect(body.state).toBe("CONFIRMED"); expect(body.aidp_project_id).toBe("AIDP-E2E");
    expect(new Date(body.signing_confirmed_at).toISOString()).toBe("2026-10-14T02:30:00.000Z");
    const signing = page.getByRole("region", { name: "客户标识与签单", exact: true });
    await expect(signing).toContainText("已签单");
    await expect(signing.getByRole("region", { name: "签单修改记录" })).toContainText("确认签单");
    mkdirSync(captures, { recursive: true });
    await page.screenshot({ path: resolve(captures, "project-signing-desktop.png"), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await page.screenshot({ path: resolve(captures, "project-signing-mobile.png"), fullPage: true });
    const readOnly = await pm.newPage(); await readOnly.goto(`/projects/${id}/signing`);
    await expect(readOnly.getByRole("button", { name: "signing.png", exact: true })).toBeVisible();
    await expect(readOnly.getByRole("button", { name: /填写签单|修改签单/ })).toHaveCount(0);
    expect((await pm.request.get(`/api/v1/integrations/files/${file.file_id}/preview`)).status()).toBe(200);
    expect((await other.request.get(`/api/v1/integrations/files/${file.file_id}/download`)).status()).toBe(404);
    const remaining = await (await pmo.request.get(`${base}project-signing-todos`)).json();
    expect(remaining.items.some((item: { project_id: number }) => item.project_id === id)).toBe(false);
    const quote = await write(pmo, `${base}quotations`, { project_id: id, submit: true, pricing_method: "计件", unit_price: "1.123456", idempotency_key: title });
    expect(quote.status).toBe("SUCCEEDED"); expect(quote.signing_file_id).toBeNull();
    expect((await (await pmo.request.get(`${base}projects/${id}/signing`)).json()).version).toBe(body.version);
  } finally {
    try { await revokePmo(admin, granted); }
    finally { await Promise.all([admin, pmo, pm, other].map(context => context.close())); }
  }
});

test("customer signing defaults stay frozen while a pending quotation is approved", async ({ browser }) => {
  const [admin, pmo, pm, reviewer] = await Promise.all(["permission_admin", "pmo", "pm1", "quotation_reviewer"].map(role => session(browser, role)));
  const restriction = await requireIndependentReview(admin);
  try {
    const title = `签单要求快照-${Date.now()}`;
    const id = await candidate(admin, pmo, pm, title);
    const quote = await write(pmo, `${base}quotations`, { project_id: id, submit: true, pricing_method: "计件", unit_price: "1.123456", idempotency_key: title });
    const project = await (await admin.request.get(`${base}projects/${id}`)).json();
    const customer = await (await admin.request.get(`${base}customers/${project.customer_id}`)).json();
    await write(admin, `${base}customers/${project.customer_id}`, { version: customer.version, customer_name: project.customer_name, requires_quotation_signing: true }, 200, "PATCH");
    const accepted = await write(reviewer, `${base}quotations/${quote.quote_id}/review`, { version: quote.version, decision: "APPROVE" });
    expect(accepted.status).toBe("SUCCEEDED");
    const signing = await (await pm.request.get(`${base}projects/${id}/signing`)).json();
    expect(signing.required).toBe(false); expect(signing.state).toBe("NOT_REQUIRED");
  } finally { await releaseReviewRestriction(admin, restriction); await Promise.all([admin, pmo, pm, reviewer].map(context => context.close())); }
});
