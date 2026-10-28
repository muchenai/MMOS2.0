import { mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

const fixtureIdentities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
// This compatibility suite explicitly tests an old PM's personal quotation grant.
// The normal default PM is exercised separately without quotation writes.
const identities = { ...fixtureIdentities, pm1: fixtureIdentities.historical_quote_pm, pm2: fixtureIdentities.historical_quote_pm, default_pm: fixtureIdentities.pm1 };
const base = "/api/v1/annotation-projects/";
const auth = "/api/v1/iam/authorization/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const captures = resolve(`test-results/project-${process.env.PROJECT_E2E_MODE}/quotation-amendments-ui`);
const testBindings = new WeakMap<BrowserContext, Record<string, unknown>[]>();
test.use({ actionTimeout: 15_000 });
async function session(browser: Browser, actor: string) {
  const context = await browser.newContext({ storageState: identities[actor].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown, expected = 200, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(expected);
  return response.json();
}
async function read(context: BrowserContext, path: string) {
  const response = await context.request.get(path); expect(response.status(), await response.text()).toBe(200); return response.json();
}
async function invoiceFile(context: BrowserContext, id: number) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post("/api/v1/integrations/files", { multipart: { project_id: String(id), purpose: "INVOICE", file: { name: "invoice.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") } }, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()).file_id;
}
async function configure(admin: BrowserContext, change: Record<string, unknown>) {
  const preview = await write(admin, `${auth}preview`, change);
  return write(admin, `${auth}save`, { ...change, preview_token: preview.preview_token });
}
async function grant(admin: BrowserContext, actor: string, codes: string[], suffix: string) {
  const permission_codes = codes.map(code => `annotation.${code}`);
  const role = await configure(admin, { kind: "role", name: `报价修改隔离-${actor}-${suffix}`, permission_codes, is_active: true, reason: "隔离浏览器场景明确授权" });
  const change = { kind: "binding", role_id: role.id, target_type: "person", person_id: identities[actor].person_id, is_active: true, scopes: permission_codes.map(permission_code => ({ permission_code, scope: "all" })), reason: "隔离浏览器场景逐项范围" };
  const binding = await configure(admin, change);
  const saved = { ...change, id: binding.id };
  testBindings.set(admin, [...(testBindings.get(admin) ?? []), saved]);
  return saved;
}
async function releaseGrants(admin: BrowserContext) {
  const failures: unknown[] = [];
  for (const binding of testBindings.get(admin) ?? []) {
    try {
      await configure(admin, { ...binding, is_active: false, reason: "结束合成场景，撤回本用例临时授权" });
    } catch (error) { failures.push(error); }
  }
  testBindings.delete(admin);
  if (failures.length) throw new AggregateError(failures, "临时授权清理失败");
}
async function approvedProject(admin: BrowserContext, pmo: BrowserContext, pm: BrowserContext, title: string, customerId?: number) {
  const customer = customerId ? { customer_id: customerId } : await write(admin, `${base}customers`, { customer_name: `${title}客户`, customer_full_name: `${title}客户有限公司`, taxpayer_id: "SYNTHETIC-QUOTE-AMENDMENT" });
  const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
  const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
  const draft = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `claim-${title}` });
  const prepared = await write(pm, `${base}applications/${draft.id}`, { version: draft.version, project_name: title, task_type: "文本", start_date: "2026-10-01" }, 200, "PATCH");
  const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: prepared.version });
  const approved = await write(pmo, `${base}applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
  const trials = await read(pm, `${base}trials?limit=100`);
  const trial = trials.items.find((row: { project_id: number }) => row.project_id === approved.project_id);
  await write(pm, `${base}trials/${trial.trial_id}/result`, { version: trial.version, result: "SUCCESS" });
  const quote = await write(pm, `${base}quotations`, { project_id: approved.project_id, pricing_method: "计件", unit_price: "1.123456", submit: true, idempotency_key: `quote-${title}` });
  await write(pmo, `${base}quotations/${quote.quote_id}/review`, { version: quote.version, decision: "APPROVE" });
  return { id: approved.project_id as number, customerId: customer.customer_id as number };
}
async function acceptedBatch(pm: BrowserContext, pmo: BrowserContext, id: number) {
  const csrf = (await pm.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const upload = await pm.request.post("/api/v1/integrations/files", { multipart: { project_id: String(id), purpose: "EVIDENCE", file: { name: "evidence.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") } }, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(upload.status(), await upload.text()).toBe(200);
  const file = await upload.json();
  const draft = await write(pm, `${base}acceptances`, { project_id: id, title: "原始百元批次", amount: "100.00", period_start: "2026-10-01", period_end: "2026-10-02", quantity_description: "100", evidence_file_id: file.file_id, idempotency_key: `acceptance-original-${id}` });
  const submitted = await write(pm, `${base}acceptances/${draft.acceptance_id}/submit`, { version: draft.version });
  return write(pmo, `${base}acceptances/${draft.acceptance_id}/review`, { version: submitted.version, approve: true });
}
async function choose(page: Page, label: string, text: string) {
  await page.getByLabel(label, { exact: true }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: text }).click();
}
async function screenshot(page: Page, name: string, mobile = false) {
  await page.setViewportSize(mobile ? { width: 390, height: 844 } : { width: 1440, height: 1000 });
  await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); window.scrollTo(0, 0); });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  mkdirSync(captures, { recursive: true });
  await page.screenshot({ path: resolve(captures, `${name}.png`), fullPage: true, animations: "disabled" });
}
async function preview(page: Page) {
  const response = page.waitForResponse(r => r.url().endsWith("/quotation-amendments/preview") && r.request().method() === "POST");
  await page.getByRole("button", { name: "预览修改影响", exact: true }).click();
  expect((await response).status()).toBe(200);
  await expect(page.getByRole("heading", { name: "修改影响预览", exact: true })).toBeVisible();
}
async function amendment(page: Page, direct: boolean) {
  const response = page.waitForResponse(r => /\/projects\/\d+\/quotation-amendments$/.test(new URL(r.url()).pathname) && r.request().method() === "POST");
  await page.getByRole("button", { name: direct ? "保存并生效" : "提交修改审核", exact: true }).click();
  const result = await response; expect(result.status(), await result.text()).toBe(200); return result.json();
}
async function recordResolution(page: Page, method: string, reference: string, amount?: string, receipt?: string, project?: string) {
  await page.getByRole("button", { name: "登记差额处理", exact: true }).click();
  await choose(page, "处理方式", method);
  if (amount) { await choose(page, "原收款流水", receipt!); await page.getByLabel("处理金额（CNY）", { exact: true }).fill(amount); }
  if (project) await choose(page, "同客户目标项目", project);
  await page.getByLabel("凭证链接", { exact: true }).fill("https://example.com/financial-evidence");
  await page.getByLabel("处理凭证编号", { exact: true }).fill(reference);
  await page.getByLabel("处理说明", { exact: true }).fill("合成银行凭证已核对");
  if (method === "实际退款") { await screenshot(page, "resolution-refund-desktop"); await screenshot(page, "resolution-refund-mobile", true); }
  const saved = page.waitForResponse(r => /\/quotation-adjustments\/\d+\/resolve$/.test(new URL(r.url()).pathname) && r.request().method() === "POST");
  await page.getByRole("button", { name: "保存处理凭证", exact: true }).click();
  const response = await saved; expect(response.status(), await response.text()).toBe(200);
  await expect(page.getByRole("button", { name: "保存处理凭证", exact: true })).toHaveCount(0);
}

test("historical explicitly authorized PM amendments preserve original facts through independent review and direct apply", async ({ browser }) => {
  test.setTimeout(240_000);
  const admin = await session(browser, "permission_admin"); const pm = await session(browser, "pm1"); const pmo = await session(browser, "pmo");
  const suffix = `${Date.now()}`;
  try {
    const defaultPm = await session(browser, "default_pm");
    try {
      const defaults = await read(defaultPm, `${base}capabilities`);
      expect(defaults.operations["annotation.change_quotation"]).toBe(false);
      expect(defaults.operations["annotation.request_quotation_amendment"]).toBe(false);
      expect(defaults.operations["annotation.create_subproject"]).toBe(false);
    } finally { await defaultPm.close(); }
    await grant(admin, "pm1", ["request_quotation_amendment", "review_quotation_amendment", "adjust_quotation_history"], suffix);
    await grant(admin, "pmo", ["review_quotation_amendment", "apply_quotation_amendment", "adjust_quotation_history", "resolve_quotation_adjustment", "view_settlement_invoice", "create_settlement_invoice", "reverse_settlement_invoice", "view_settlement_receipt", "create_settlement_receipt", "allocate_settlement_receipt", "reverse_settlement_allocation"], suffix);
    const source = await approvedProject(admin, pmo, pm, `报价变更合成-${suffix}-跨期交付长名称项目`);
    const destination = await approvedProject(admin, pmo, pm, `同客户预收目标-${suffix}`, source.customerId);
    const id = source.id;
    const batch = await acceptedBatch(pm, pmo, id);
    expect(batch.status).toBe("ACCEPTED");
    const firstFile = await invoiceFile(pmo, id);
    const invoice = await write(pmo, `${base}settlement/invoices`, { project_id: id, invoice_no: `INV-${suffix}`, issued_on: "2026-10-15", amount: "100.00", invoice_file_id: firstFile, idempotency_key: `invoice-${suffix}`, allocations: [{ batch_id: batch.acceptance_id, amount: "100.00" }] });
    const receipt = await write(pmo, `${base}settlement/receipts`, { project_id: id, reference: `BANK-${suffix}`, received_on: "2026-10-15", amount: "100.00", evidence_url: "https://example.com/bank", idempotency_key: `receipt-${suffix}`, allocations: [{ receivable_id: invoice.allocations[0].receivable_id, amount: "100.00" }] });
    const page = await pm.newPage();
    await page.goto(`/projects/${id}/signing`);
    await page.getByRole("button", { name: "修改报价", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/quotations/${id}/amend$`));
    await page.getByLabel("拟修改单价", { exact: true }).fill("3.123456");
    await page.getByLabel("修改原因", { exact: true }).fill("客户确认单价与历史目标");
    await page.getByLabel(`调整${batch.title}`, { exact: true }).check();
    await page.getByLabel(`${batch.title}目标金额`, { exact: true }).fill("70.00");
    await preview(page);
    await screenshot(page, "amendment-preview-desktop"); await screenshot(page, "amendment-preview-mobile", true);
    const proposal = await amendment(page, false);
    expect(proposal.status).toBe("SUBMITTED");
    expect((await read(pm, `${base}projects/${id}/quotation-amendment-context`)).quotation.unit_price).toBe("1.123456");
    await expect(page.getByRole("button", { name: "通过修改并生效", exact: true })).toHaveCount(0);
    await write(pm, `${base}quotation-amendments/${proposal.id}/review`, { version: proposal.version, decision: "APPROVE" }, 403);
    const tasks = await read(pmo, "/api/v1/approvals/todos?tab=PENDING&limit=100");
    const task = tasks.items.find((r: { amendment_id: number }) => r.amendment_id === proposal.id); expect(task.type).toBe("PROJECT_QUOTATION_AMENDMENT");
    const review = await pmo.newPage(); await review.goto(`/todos/${task.id}`);
    await expect(review.getByRole("button", { name: "通过修改并生效", exact: true })).toBeVisible();
    await expect(review.getByLabel("确认结果", { exact: true })).toHaveCount(0);
    await screenshot(review, "amendment-review-desktop"); await screenshot(review, "amendment-review-mobile", true);
    const approved = review.waitForResponse(r => r.url().endsWith(`/todos/${task.id}/review`) && r.request().method() === "POST");
    await review.getByRole("button", { name: "通过修改并生效", exact: true }).click(); expect((await approved).status()).toBe(200);
    expect((await read(pm, `${base}projects/${id}/quotation-amendment-context`)).quotation.unit_price).toBe("3.123456");
    const billing = await read(pmo, `${base}billing-requests?project_id=${id}`);
    expect(billing.items[0].amount).toBe("100.00"); expect(billing.items[0].current_target_amount).toBe("70.00"); expect(billing.items[0].invoice_status).toBe("ADJUSTMENT_PENDING");
    await review.goto(`/quotations/${id}`); await review.getByRole("button", { name: "修改报价", exact: true }).click();
    await review.getByLabel("拟修改单价", { exact: true }).fill("4.123456"); await review.getByLabel("修改原因", { exact: true }).fill("明确授权直接生效");
    await preview(review); const applied = await amendment(review, true); expect(applied.status).toBe("APPLIED");
    expect((await read(pm, `${base}projects/${id}/quotation-amendment-context`)).quotation.unit_price).toBe("4.123456");
    const reverse = { version: 1, reason: "原票款保持事实，释放原分配", evidence_url: "https://example.com/reversal" };
    await write(pmo, `${base}settlement/allocations/${receipt.allocations[0].id}/reverse`, { ...reverse, version: receipt.allocations[0].version });
    await write(pmo, `${base}settlement/invoices/${invoice.id}/reverse`, { ...reverse, version: invoice.version });
    const replacementFile = await invoiceFile(pmo, id);
    const replacement = await write(pmo, `${base}settlement/invoices`, { project_id: id, invoice_no: `REISSUE-${suffix}`, issued_on: "2026-10-15", amount: "70.00", invoice_file_id: replacementFile, idempotency_key: `reissue-${suffix}`, allocations: [{ batch_id: batch.acceptance_id, amount: "70.00" }] });
    const currentReceipt = (await read(pmo, `${base}settlement/receipts?project_id=${id}`)).items.find((r: { id: number }) => r.id === receipt.id);
    await write(pmo, `${base}settlement/receipts/${receipt.id}/allocate`, { version: currentReceipt.version, allocations: [{ receivable_id: replacement.allocations[0].receivable_id, amount: "70.00" }] });
    await review.goto(`/projects/${id}/finance`); await review.getByRole("tab", { name: "报价财务差额", exact: true }).click();
    await expect(review.getByRole("button", { name: "登记差额处理", exact: true })).toBeVisible();
    await screenshot(review, "adjustment-desktop"); await screenshot(review, "adjustment-mobile", true);
    await recordResolution(review, "实际退款", `REFUND-${suffix}`, "10.00", `BANK-${suffix}`);
    await recordResolution(review, "转其他项目预收", `TRANSFER-${suffix}`, "20.00", `BANK-${suffix}`, `同客户预收目标-${suffix}`);
    await recordResolution(review, "核实票款已匹配", `RECONCILE-${suffix}`);
    await expect(review.getByText("已核实完成", { exact: true })).toBeVisible();
    const originalReceipt = (await read(pmo, `${base}settlement/receipts?project_id=${id}`)).items.find((r: { id: number }) => r.id === receipt.id);
    expect(originalReceipt.amount).toBe("100.00"); expect(originalReceipt.unallocated_amount).toBe("0.00");
    const originalInvoice = (await read(pmo, `${base}settlement/invoices?project_id=${id}`)).items.find((r: { id: number }) => r.id === invoice.id);
    expect(originalInvoice.amount).toBe("100.00"); expect(originalInvoice.status).toBe("REVERSED");
    await review.goto(`/projects/${destination.id}/finance`); await review.getByRole("tab", { name: "收款台账", exact: true }).click();
    await expect(review.getByText("内部转预收", { exact: true })).toBeVisible();
    await review.getByText("内部转预收", { exact: true }).scrollIntoViewIfNeeded();
    await screenshot(review, "internal-transfer-mobile", true);
  } finally {
    try { await releaseGrants(admin); }
    finally { await Promise.allSettled([admin, pm, pmo].map(context => context.close())); }
  }
});

test("historical explicitly authorized PM conflicts preserve draft, late previews stay invalid and revoked grants discard inputs", async ({ browser }) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin"); const pm = await session(browser, "pm2"); const pmo = await session(browser, "pmo");
  const suffix = `${Date.now()}`;
  let release: (() => void) | undefined;
  try {
    const binding = await grant(admin, "pm2", ["request_quotation_amendment", "adjust_quotation_history"], suffix);
    await grant(admin, "pmo", ["review_quotation_amendment", "apply_quotation_amendment", "adjust_quotation_history"], suffix);
    const { id } = await approvedProject(admin, pmo, pm, `并发报价合成-${suffix}`);
    const batch = await write(pm, `${base}acceptances`, { project_id: id, title: "草稿批次", amount: "100.00", idempotency_key: `acceptance-draft-${id}` });
    const page = await pm.newPage(); await page.goto(`/quotations/${id}/amend`);
    await page.getByLabel("拟修改单价", { exact: true }).fill("7.123456"); await page.getByLabel("修改原因", { exact: true }).fill("并发后保留此原因");
    await page.getByLabel("调整草稿批次", { exact: true }).check(); await page.getByLabel("草稿批次目标金额", { exact: true }).fill("55.00");
    await preview(page);
    const targetBeforeConflict = await page.getByLabel("草稿批次目标金额", { exact: true }).inputValue();
    const current = await read(pmo, `${base}projects/${id}/quotation-amendment-context`);
    const plan = { version: current.quotation.version, pricing_method: "计件", unit_price: "2.123456", project_plan: "", theoretical_output: "", profit_url: "", reason: "并发先行修改", history: [] };
    const impact = await write(pmo, `${base}projects/${id}/quotation-amendments/preview`, plan);
    await write(pmo, `${base}projects/${id}/quotation-amendments`, { ...plan, preview_fingerprint: impact.fingerprint, idempotency_key: `concurrent-${suffix}`, direct: true });
    const conflict = page.waitForResponse(r => r.url().endsWith(`/projects/${id}/quotation-amendments`) && r.request().method() === "POST");
    await page.getByRole("button", { name: "提交修改审核", exact: true }).click(); expect((await conflict).status()).toBe(409);
    await expect(page.getByText("已刷新当前基准，已填写内容保留，请重新预览后提交。", { exact: true })).toBeVisible();
    await expect(page.getByLabel("拟修改单价", { exact: true })).toHaveValue("7.123456");
    await expect(page.getByLabel("修改原因", { exact: true })).toHaveValue("并发后保留此原因");
    await expect(page.getByLabel("草稿批次目标金额", { exact: true })).toHaveValue(targetBeforeConflict);
    await expect(page.getByRole("button", { name: "提交修改审核", exact: true })).toBeDisabled();
    let fetched!: () => void; const serverFinished = new Promise<void>(resolve => { fetched = resolve; });
    let fulfilled!: () => void; const delivered = new Promise<void>(resolve => { fulfilled = resolve; });
    const held = new Promise<void>(resolve => { release = resolve; });
    const previewRoute = `${base}projects/${id}/quotation-amendments/preview`;
    await page.route(`**${previewRoute}`, async route => { const response = await route.fetch(); expect(response.status()).toBe(200); fetched(); await held; await route.fulfill({ response }); fulfilled(); });
    await page.getByRole("button", { name: "预览修改影响", exact: true }).click(); await serverFinished;
    await page.getByLabel("修改原因", { exact: true }).fill("迟到预览后新输入");
    release(); await delivered; await page.unroute(`**${previewRoute}`);
    await expect(page.getByRole("button", { name: "预览修改影响", exact: true })).toBeEnabled();
    await expect(page.getByRole("heading", { name: "修改影响预览", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "提交修改审核", exact: true })).toBeDisabled();
    await preview(page); const proposal = await amendment(page, false);
    await expect(page.getByRole("button", { name: "撤回修改申请", exact: true })).toBeVisible();
    await page.getByLabel("处理原因", { exact: true }).fill("重新协商，主动撤回");
    const withdrawn = page.waitForResponse(r => r.url().endsWith(`/quotation-amendments/${proposal.id}/withdraw`) && r.request().method() === "POST");
    await page.getByRole("button", { name: "撤回修改申请", exact: true }).click(); expect((await withdrawn).status()).toBe(200);
    expect((await read(pm, `${base}projects/${id}/quotation-amendment-context`)).quotation.unit_price).toBe("2.123456");
    expect((await read(pm, `${base}acceptances/${batch.acceptance_id}`)).amount).toBe("100.00");
    await page.goto(`/quotations/${id}/amend`); await page.getByLabel("修改原因", { exact: true }).fill("将被退回的申请"); await preview(page); const returnedProposal = await amendment(page, false);
    const reviewer = await pmo.newPage(); await reviewer.goto(`/quotations/${id}/amendments/${returnedProposal.id}`);
    await reviewer.getByRole("button", { name: "退回修改", exact: true }).click(); await expect(reviewer.getByText("请填写处理原因", { exact: true })).toBeVisible();
    await reviewer.getByLabel("处理原因", { exact: true }).fill("请补充客户确认");
    const returned = reviewer.waitForResponse(r => r.url().endsWith(`/quotation-amendments/${returnedProposal.id}/review`) && r.request().method() === "POST");
    await reviewer.getByRole("button", { name: "退回修改", exact: true }).click(); expect((await returned).status()).toBe(200);
    expect((await read(pm, `${base}projects/${id}/quotation-amendment-context`)).quotation.unit_price).toBe("2.123456");
    await page.goto(`/quotations/${id}/amend`); await page.getByLabel("修改原因", { exact: true }).fill("权限撤回前的敏感草稿");
    await configure(admin, { ...binding, is_active: false, reason: "隔离场景撤回报价修改权限" });
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed")));
    await expect(page.getByLabel("修改原因", { exact: true })).toHaveCount(0);
    await configure(admin, { ...binding, is_active: true, reason: "隔离场景重新授权" });
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed")));
    await expect(page.getByLabel("修改原因", { exact: true })).toHaveValue("");
    await expect(page.getByLabel("拟修改单价", { exact: true })).toHaveValue("2.123456");
    const project = await read(admin, `${base}projects/${id}`);
    await write(admin, `${base}projects/${id}/reassign`, { version: project.version, pm_id: identities.default_pm.person_id, reason: "隔离场景收回项目范围" });
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed")));
    await expect(page.getByText(/已清除页面资料/)).toBeVisible();
    await expect(page.getByLabel("拟修改单价", { exact: true })).toHaveCount(0);
  } finally {
    release?.();
    try { await releaseGrants(admin); }
    finally { await Promise.allSettled([admin, pm, pmo].map(context => context.close())); }
  }
});
