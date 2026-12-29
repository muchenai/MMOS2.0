import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";
import { mutationAndRefresh } from "./refresh-evidence";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
test.use({ actionTimeout: 15_000 });
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown, expected = 200, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
  expect(response.status(), await response.text()).toBe(expected);
  return response.json();
}
async function uploadFile(context: BrowserContext, projectId: number, purpose: string, name: string) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post("/api/v1/integrations/files", { multipart: { project_id: String(projectId), purpose, file: { name, mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") } }, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()).file_id;
}
async function ensureBankAccount(admin: BrowserContext) {
  const existing = await (await admin.request.get(`${base}bank-accounts`)).json();
  const ready = existing.items.find((row: { status: string; opening_date: string | null }) => row.status === "ACTIVE" && row.opening_date);
  if (ready) return ready.id as number;
  const tag = randomUUID().replace(/-/g, "").slice(0, 8);
  const companyId = existing.company_options?.[0]?.id;
  const bank = await write(admin, `${base}banks`, { name: `合成结算银行-${tag}`, is_active: true });
  const account = await write(admin, `${base}bank-accounts`, { ...(companyId ? { company_id: companyId } : {}), bank_id: bank.id, name: `合成结算基本户-${tag}`, holder_name: "合成户名", account_number: `6222${tag}`, currency: "CNY" });
  await write(admin, `${base}bank-accounts/${account.id}/opening`, { opening_date: "2026-01-01", opening_amount: "0.00", reason: "合成端到端期初", evidence_reference: `OPEN-${tag}`, version: account.version, idempotency_key: `open-${tag}` });
  return account.id as number;
}
async function ensureCustomerCompany(admin: BrowserContext, customerId: number) {
  const existing = await (await admin.request.get(`${base}customer-companies?customer_id=${customerId}`)).json();
  const ready = existing.items.find((row: { status: string }) => row.status === "ACTIVE");
  if (ready) return ready.company_id as number;
  const tag = randomUUID().replace(/-/g, "").slice(0, 8).toUpperCase();
  const created = await write(admin, `${base}customer-companies`, { customer_id: customerId, short_name: `合成主体-${tag}`, full_name: `合成主体-${tag}有限公司`, taxpayer_id: `SYNTH${tag}` });
  return created.company_id as number;
}
async function issueInvoice(admin: BrowserContext, batch: { acceptance_id: number; version: number }, companyId: number, fileId: number, invoiceNo: string, issuedOn: string, key: string) {
  const app = await write(admin, `${base}billing-applications`, { items: [{ acceptance_id: batch.acceptance_id, version: batch.version }], idempotency_key: `app-${key}`, reason: "合成端到端开票申请" });
  const confirmed = await write(admin, `${base}finance/billing-applications/${app.id}/confirm-company`, { company_id: companyId, version: app.version, idempotency_key: `confirm-${key}` });
  return write(admin, `${base}settlement/invoices/from-billing-application`, { application_id: confirmed.id, version: confirmed.version, invoice_no: invoiceNo, issued_on: issuedOn, invoice_file_id: fileId, idempotency_key: key });
}

test("staged acceptance uses unified V2 flow on historical projects and closes automatically on final approval", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  const suffix = `${Date.now()}`;
  const title = identities.legacy_settlement_project.name as string;
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  try {
    const projectId = identities.legacy_settlement_project.id as number;
    const project = async () => (await (await admin.request.get(`${base}projects/${projectId}`)).json());
    const summary = async () => {
      const response = await admin.request.get(`${base}projects/${projectId}/settlement-summary`);
      expect(response.status()).toBe(200);
      return response.json();
    };
    const delivery = async (action: string, extra = {}, expected = 200) => write(admin, `${base}projects/${projectId}/delivery-action`, { version: (await project()).version, action, reason: "合成端到端凭证核验", ...extra }, expected);
    const pmPage = await pm.newPage();
    await pmPage.goto(`/projects/${projectId}`);
    await pmPage.getByRole("button", { name: "发起验收", exact: true }).click();
    const creator = pmPage.getByRole("dialog", { name: "发起验收", exact: true });
    await expect(creator.getByText(`${(await project()).project_code} · ${title}`, { exact: true })).toBeVisible();
    await expect(creator.getByRole("combobox", { name: "项目", exact: true })).toHaveCount(0);
    await creator.getByLabel("验收类型", { exact: true }).click();
    await pmPage.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: "阶段验收" }).click();
    await creator.getByPlaceholder("开始日期", { exact: true }).fill("2026-10-01");
    await creator.getByPlaceholder("开始日期", { exact: true }).press("Enter");
    await creator.getByPlaceholder("结束日期", { exact: true }).fill("2026-10-02");
    await creator.getByPlaceholder("结束日期", { exact: true }).press("Enter");
    await creator.getByLabel("验收金额", { exact: true }).fill("100.00");
    await creator.getByLabel("验收数据量", { exact: true }).fill("100");
    await creator.getByLabel("上传受控文件").first().setInputFiles({ name: "stage.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") });
    await expect(creator.getByRole("button", { name: "stage.png", exact: true })).toBeVisible();
    const createdResponse = pmPage.waitForResponse(response => new URL(response.url()).pathname === `${base}acceptances` && response.request().method() === "POST");
    await creator.getByRole("button", { name: "保存草稿", exact: true }).click();
    const response = await createdResponse;
    expect(response.status()).toBe(200);
    const first = await response.json();
    expect(first.project_id).toBe(projectId);
    expect(first.workflow_version).toBe(2);
    expect(first.status).toBe("DRAFT");
    await expect(creator).toHaveCount(0);
    await expect(pmPage).toHaveURL(new RegExp(`/projects/${projectId}$`));
    const finalEvidence = await uploadFile(pm, projectId, "EVIDENCE", "final.png");
    const last = await write(pm, `${base}acceptances`, { project_id: projectId, idempotency_key: `final-${suffix}`, amount: "100.00", tax_basis: "EXCLUSIVE", period_start: "2026-10-03", period_end: "2026-10-04", quantity_description: "100", evidence_file_id: finalEvidence, is_final: true });
    const bankAccountId = await ensureBankAccount(admin);
    const companyId = await ensureCustomerCompany(admin, (await project()).customer_id);
    const firstFile = await uploadFile(admin, projectId, "INVOICE", "first-invoice.png");
    const invoiceData = { project_id: projectId, invoice_no: `INV-${suffix}`, issued_on: today, amount: "100.00", invoice_file_id: firstFile, idempotency_key: `invoice-${suffix}`, allocations: [{ batch_id: first.acceptance_id, amount: "100.00" }] };
    await write(pm, `${base}settlement/invoices`, invoiceData, 403);
    await write(admin, `${base}settlement/invoices`, invoiceData, 409);
    expect((await summary()).accepted_amount).toBe("0.00");
    await write(admin, `${base}settlement/receipts`, { project_id: projectId, received_on: today, amount: "200.00", reference: `BANK-${suffix}`, evidence_url: "https://example.com/bank", idempotency_key: `receipt-${suffix}` }, 409);
    await write(pm, `${base}settlement/receipts`, { project_id: projectId, received_on: today, amount: "1.00", reference: `DENIED-${suffix}`, evidence_url: "https://example.com/bank", idempotency_key: `denied-${suffix}` }, 403);
    expect((await project()).status).toBe("OPERATING");
    expect((await summary()).outstanding_amount).toBe("0.00");
    // Retired V1 manual lifecycle actions are rejected at the API schema boundary.
    await delivery("FINAL_REVIEW", {}, 422);
    await delivery("SETTLE", {}, 422);
    await delivery("CLOSE", {}, 422);

    // Submit the stage batch through the real acceptance list and approve via PMO.
    const pmListRequest = pmPage.waitForRequest(request => new URL(request.url()).pathname === `${base}acceptances` && request.method() === "GET");
    await pmPage.goto("/acceptances");
    const pmListUrl = (await pmListRequest).url();
    const firstRow = pmPage.getByRole("row", { name: new RegExp(title) }).filter({ hasText: `第 ${first.sequence} 批` });
    const submitted = await mutationAndRefresh<
      { acceptance_id: number; status: string }, { items: { acceptance_id: number; status: string }[] }
    >(pmPage, "staged submit", `${base}acceptances/${first.acceptance_id}/submit`, pmListUrl, () => firstRow.getByRole("button", { name: "提交验收", exact: true }).click());
    expect(submitted.post).toMatchObject({ acceptance_id: first.acceptance_id, status: "SUBMITTED" });
    expect(submitted.refreshed.items).toEqual(expect.arrayContaining([expect.objectContaining({ acceptance_id: first.acceptance_id, status: "SUBMITTED" })]));
    const approvedFirst = await write(pmo, `${base}acceptances/${first.acceptance_id}/review`, { version: submitted.post.status ? first.version + 1 : first.version, approve: true, tax_basis: "EXCLUSIVE" });
    expect(approvedFirst.status).toBe("ACCEPTED");
    const invoice = await issueInvoice(admin, approvedFirst, companyId, firstFile, `INV-${suffix}`, today, `invoice-${suffix}`);
    let cash = await write(admin, `${base}cash-journal`, { bank_account_id: bankAccountId, business_date: today, payer: "合成旧流程客户", summary: `BANK-${suffix}`, income: "200.00", idempotency_key: `cash-${suffix}`, allocations: [{ receivable_id: invoice.allocations[0].receivable_id, amount: "40.00" }] });
    expect(cash.unallocated_amount).toBe("160.00");
    expect((await project()).status).toBe("OPERATING");

    // Final V2 acceptance approval automatically closes the project.
    const finalBatch = await write(pm, `${base}acceptances/${last.acceptance_id}/submit`, { version: last.version });
    const finalApproved = await write(pmo, `${base}acceptances/${last.acceptance_id}/review`, { version: finalBatch.version, approve: true, tax_basis: "EXCLUSIVE" });
    expect(finalApproved.status).toBe("ACCEPTED");
    expect((await project()).status).toBe("CLOSED");
    const finalFile = await uploadFile(admin, projectId, "INVOICE", "final-invoice.png");
    const finalInvoice = await issueInvoice(admin, finalApproved, companyId, finalFile, `INV-FINAL-${suffix}`, today, `invoice-final-${suffix}`);
    const adminPage = await admin.newPage();
    const requests: string[] = [];
    adminPage.on("request", request => { if (request.url().includes(base)) requests.push(request.url()); });
    await adminPage.goto(`/projects/${projectId}`);
    await expect(adminPage.getByRole("heading", { name: title, exact: true })).toBeVisible();
    await expect(adminPage.getByRole("navigation", { name: "项目状态节点", exact: true })).toBeVisible();
    expect(requests.filter(url => /settlement-summary|settlement\/(invoices|receipts|receivables)/.test(url))).toEqual([]);
    await adminPage.getByRole("button", { name: /^验收：/ }).click();
    await expect(adminPage).toHaveURL(new RegExp(`/projects/${projectId}/acceptances$`));
    const batchRow = adminPage.getByRole("row", { name: new RegExp(`第 ${first.sequence} 批`) });
    await expect(batchRow).toBeVisible();
    await batchRow.getByRole("button", { name: "查看详情", exact: true }).click();
    const drawer = adminPage.getByRole("dialog");
    await expect(drawer.getByRole("columnheader", { name: "动作", exact: true })).toBeVisible();
    await adminPage.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
    await adminPage.getByRole("button", { name: "返回项目详情", exact: true }).click();
    await adminPage.getByRole("button", { name: /^开票与回款：/ }).click();
    await expect(adminPage).toHaveURL(new RegExp(`/projects/${projectId}/finance$`));
    await expect(adminPage.getByText("待收金额（元）", { exact: true })).toBeVisible();
    await expect(adminPage.getByText("160.00", { exact: true }).first()).toBeVisible();
    for (const [label, endpoint] of [["发票", "invoices"], ["应收明细", "receivables"], ["回款", "receipts"]]) {
      const loaded = adminPage.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${projectId}/settlement/${endpoint}` && response.request().method() === "GET");
      await adminPage.getByRole("tab", { name: label, exact: true }).click();
      const response = await loaded;
      expect(response.status()).toBe(200);
      await expect(adminPage.getByRole("combobox", { name: "项目", exact: true })).toHaveCount(0);
    }
    cash = await write(admin, `${base}cash-journal/${cash.id}/allocations`, { version: cash.version, idempotency_key: `alloc-${suffix}`, allocations: [{ receivable_id: invoice.allocations[0].receivable_id, amount: "60.00" }, { receivable_id: finalInvoice.allocations[0].receivable_id, amount: "100.00" }] });
    expect(cash.unallocated_amount).toBe("0.00");
    const finished = await summary();
    expect(finished.project_status).toBe("CLOSED");
    expect(finished.outstanding_amount).toBe("0.00");
    expect(finished.received_amount).toBe("200.00");
    const reloaded = adminPage.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${projectId}` && response.request().method() === "GET");
    await adminPage.reload();
    expect((await reloaded).status()).toBe(200);
    await expect(adminPage.getByText("项目结束", { exact: true }).first()).toBeVisible({ timeout: 15_000 });
  } finally {
    await Promise.all([admin, pmo, pm].map(context => context.close()));
  }
});

test("ordinary explicit historical finance source retains real receipt entry while PMO has no automatic finance", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin"); const pmo = await session(browser, "pmo"); const pm = await session(browser, "pm1");
  const finance = await session(browser, process.env.PROJECT_E2E_MODE === "LEGACY" ? "financial_operator" : "legacy_financial_source");
  const reviewer = await session(browser, "quotation_reviewer");
  const suffix = `${Date.now()}`; const title = `普通财务来源项目-${suffix}`;
  const date = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  try {
    const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `旧财务来源客户-${suffix}` });
    const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
    const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
    const draft = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `source-claim-${suffix}` });
    const ready = await write(pm, `${base}applications/${draft.id}`, { version: draft.version, start_date: date }, 200, "PATCH");
    const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: ready.version });
    const approved = await write(pmo, `${base}applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
    const projectId = approved.project_id;
    const trials = await (await pm.request.get(`${base}trials?search=${encodeURIComponent(title)}`)).json();
    const trial = trials.items.find((row: { project_id: number }) => row.project_id === projectId);
    await write(pmo, `${base}trials/${trial.trial_id}/result`, { version: trial.version, result: "SUCCESS" });
    let quoted = await write(pmo, `${base}quotations`, { project_id: projectId, pricing_method: "计件", unit_price: "1.00", submit: true, idempotency_key: `source-quote-${suffix}` });
    if (process.env.PROJECT_E2E_MODE === "GRANULAR") {
      expect(quoted.status).toBe("SUBMITTED");
      quoted = await write(reviewer, `${base}quotations/${quoted.quote_id}/review`, { version: quoted.version, decision: "APPROVE" });
    }
    expect(quoted.status).toBe("SUCCEEDED");
    expect(quoted.project_status).toBe("OPERATING");
    const pmoCapabilities = await (await pmo.request.get(`${base}capabilities`)).json();
    expect(pmoCapabilities.can_record_receipt).toBe(false);
    const pmoReceipt = { project_id: projectId, reference: `PMO-DENIED-${suffix}`, amount: "10.00", received_on: date, evidence_url: "https://example.com/test-proof", idempotency_key: `pmo-source-denied-${suffix}`, allocations: [] };
    await write(pmo, `${base}settlement/receipts`, pmoReceipt, 403);
    const bankAccountId = await ensureBankAccount(admin);
    const companyId = await ensureCustomerCompany(admin, customer.customer_id);
    const evidenceFile = await uploadFile(pm, projectId, "EVIDENCE", "source-stage.png");
    const batch = await write(pm, `${base}acceptances`, { project_id: projectId, idempotency_key: `source-acc-${suffix}`, amount: "10.00", tax_basis: "EXCLUSIVE", period_start: "2026-10-01", period_end: "2026-10-02", quantity_description: "10", evidence_file_id: evidenceFile });
    const submittedBatch = await write(pm, `${base}acceptances/${batch.acceptance_id}/submit`, { version: batch.version });
    const approvedBatch = await write(pmo, `${base}acceptances/${batch.acceptance_id}/review`, { version: submittedBatch.version, approve: true, tax_basis: "EXCLUSIVE" });
    const invFile = await uploadFile(admin, projectId, "INVOICE", "source-inv.png");
    const invoice = await issueInvoice(admin, approvedBatch, companyId, invFile, `SRC-INV-${suffix}`, date, `src-inv-${suffix}`);
    const cash = await write(admin, `${base}cash-journal`, { bank_account_id: bankAccountId, business_date: date, payer: `旧财务来源客户-${suffix}`, summary: `SOURCE-${suffix}`, income: "10.00", idempotency_key: `src-cash-${suffix}`, allocations: [{ receivable_id: invoice.allocations[0].receivable_id, amount: "10.00" }] });
    let workspaceBinding: Record<string, unknown> | undefined;
    if (process.env.PROJECT_E2E_MODE === "GRANULAR") {
      const auth = "/api/v1/iam/authorization/";
      const state = await (await admin.request.get(`${auth}state`)).json();
      const codes = [
        "iam.access_finance",
        ...state.catalog
          .map((row: { code: string }) => row.code)
          .filter((code: string) => code.startsWith("iam.fin_receipt_")),
      ];
      const roleDraft = { kind: "role", name: `旧财务工作台补充-${suffix}`, permission_codes: codes, is_active: true, reason: "为旧财务转换对象开启财务入口与回款查看字段" };
      const rolePreview = await write(admin, `${auth}preview`, roleDraft);
      const role = await write(admin, `${auth}save`, { ...roleDraft, preview_token: rolePreview.preview_token });
      const bindingDraft = { kind: "binding", role_id: role.id, target_type: "person", person_id: identities.legacy_financial_source.person_id, is_active: true, scopes: codes.map(permission_code => ({ permission_code, scope: "all" })), reason: "开启财务入口验证既有转换回款权限" };
      const bindingPreview = await write(admin, `${auth}preview`, bindingDraft);
      const savedBinding = await write(admin, `${auth}save`, { ...bindingDraft, preview_token: bindingPreview.preview_token });
      workspaceBinding = { ...bindingDraft, id: savedBinding.id };
    }
    try {
    const financeCapabilities = await (await finance.request.get(`${base}capabilities`)).json();
    expect(financeCapabilities.operations["annotation.view_settlement_receipt"]).toBe(true);
    expect(financeCapabilities.operations["annotation.create_settlement_receipt"]).toBe(true);
    expect(financeCapabilities.operations["annotation.allocate_settlement_receipt"]).toBe(true);
    const page = await finance.newPage();
    const projectLoaded = page.waitForResponse(response => response.url().endsWith(`${base}projects/${projectId}`) && response.request().method() === "GET");
    await page.goto(`/projects/${projectId}/finance`); expect((await projectLoaded).status()).toBe(200);
    await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
    const loaded = page.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${projectId}/settlement/receipts` && response.request().method() === "GET");
    await page.getByRole("tab", { name: "回款", exact: true }).click(); expect((await loaded).status()).toBe(200);
    await expect(page.getByRole("button", { name: "登记收款", exact: true })).toHaveCount(0);
    await expect(page.getByRole("row", { name: new RegExp(`CASH-${cash.id}-${projectId}`) })).toContainText("10.00");
    await write(admin, `${base}settlement/receipts`, { project_id: projectId, reference: `RETIRED-${suffix}`, amount: "10.00", received_on: date, evidence_url: "https://example.com/test-proof", idempotency_key: `retired-${suffix}`, allocations: [] }, 409);
    } finally {
      if (workspaceBinding) {
        const auth = "/api/v1/iam/authorization/";
        const revokeDraft = { ...workspaceBinding, is_active: false, reason: "清理旧财务工作台临时授权" };
        const revokePreview = await write(admin, `${auth}preview`, revokeDraft);
        await write(admin, `${auth}save`, { ...revokeDraft, preview_token: revokePreview.preview_token });
      }
    }
  } finally { await Promise.allSettled([admin, pmo, pm, finance, reviewer].map(context => context.close())); }
});
