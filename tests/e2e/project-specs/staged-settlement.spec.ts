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
async function invoiceFile(context: BrowserContext, projectId: number, name: string) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post("/api/v1/integrations/files", { multipart: { project_id: String(projectId), purpose: "INVOICE", file: { name, mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") } }, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()).file_id;
}

test("staged acceptance keeps delivery independent from invoices and receipts until guarded close", async ({ browser }) => {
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
    await creator.getByLabel("批次名称", { exact: true }).fill(`第一期-${suffix}`);
    await creator.getByLabel("交付范围", { exact: true }).fill("首批交付");
    await creator.getByLabel("验收金额（CNY）", { exact: true }).fill("100.00");
    await creator.getByLabel("交付材料链接", { exact: true }).fill("https://example.com/batch1");
    const createdResponse = pmPage.waitForResponse(response => new URL(response.url()).pathname === `${base}acceptances` && response.request().method() === "POST");
    await creator.getByRole("button", { name: /^保\s*存$/ }).click();
    const response = await createdResponse;
    expect(response.status()).toBe(200);
    const first = await response.json();
    expect(first.project_id).toBe(projectId);
    expect(first.status).toBe("DRAFT");
    await expect(creator).toHaveCount(0);
    await expect(pmPage).toHaveURL(new RegExp(`/projects/${projectId}$`));
    await expect(pmPage.getByText("验收批次已创建", { exact: true })).toBeVisible();
    const last = await write(pm, `${base}acceptances`, { project_id: projectId, title: `最终期-${suffix}`, delivery_scope: "尾批交付", amount: "100.00", material_url: "https://example.com/batch2", is_final: true });
    const firstFile = await invoiceFile(admin, projectId, "first-invoice.png");
    const invoiceData = { project_id: projectId, invoice_no: `INV-${suffix}`, issued_on: today, amount: "100.00", invoice_file_id: firstFile, idempotency_key: `invoice-${suffix}`, allocations: [{ batch_id: first.acceptance_id, amount: "100.00" }] };
    await write(pm, `${base}settlement/invoices`, invoiceData, 403);
    await write(admin, `${base}settlement/invoices`, invoiceData, 409);
    expect((await summary()).accepted_amount).toBe("0.00");
    let receipt = await write(admin, `${base}settlement/receipts`, { project_id: projectId, received_on: today, amount: "200.00", reference: `BANK-${suffix}`, evidence_url: "https://example.com/bank", idempotency_key: `receipt-${suffix}` });
    expect(receipt.unallocated_amount).toBe("200.00");
    await write(pm, `${base}settlement/receipts`, { project_id: projectId, received_on: today, amount: "1.00", reference: `DENIED-${suffix}`, evidence_url: "https://example.com/bank", idempotency_key: `denied-${suffix}` }, 403);
    expect((await project()).status).toBe("OPERATING");
    expect((await summary()).outstanding_amount).toBe("0.00");
    await delivery("FINAL_REVIEW", { scope_complete: false }, 422);

    // Complete one batch through the real acceptance screens, using independent PM/PMO sessions.
    const pmListRequest = pmPage.waitForRequest(request => new URL(request.url()).pathname === `${base}acceptances` && request.method() === "GET");
    await pmPage.goto("/acceptances");
    const pmListUrl = (await pmListRequest).url();
    const firstRow = pmPage.getByRole("row", { name: new RegExp(`第一期-${suffix}`) });
    const submitted = await mutationAndRefresh<
      { acceptance_id: number; status: string }, { items: { acceptance_id: number; status: string }[] }
    >(pmPage, "staged submit", `${base}acceptances/${first.acceptance_id}/submit`, pmListUrl, () => firstRow.getByRole("button", { name: "提交验收", exact: true }).click());
    expect(submitted.post).toMatchObject({ acceptance_id: first.acceptance_id, status: "SUBMITTED" });
    expect(submitted.refreshed.items).toEqual(expect.arrayContaining([expect.objectContaining({ acceptance_id: first.acceptance_id, status: "SUBMITTED" })]));
    await expect(firstRow.getByText("待内部审核", { exact: true })).toBeVisible();
    const pmoPage = await pmo.newPage();
    const initialList = pmoPage.waitForRequest(request => new URL(request.url()).pathname === `${base}acceptances` && request.method() === "GET");
    await pmoPage.goto("/acceptances");
    const listRequest = await initialList;
    const listResponse = await listRequest.response();
    expect(listResponse!.status()).toBe(200);
    expect(await listResponse!.finished()).toBeNull();
    const initialItems = await listResponse!.json();
    expect(initialItems.items).toEqual(expect.arrayContaining([expect.objectContaining({ acceptance_id: first.acceptance_id, status: "SUBMITTED" })]));
    const reviewRow = pmoPage.getByRole("row", { name: new RegExp(`第一期-${suffix}`) });
    await reviewRow.getByRole("button", { name: "内部审核通过", exact: true }).click();
    const reviewConfirm = pmoPage.getByRole("dialog").getByRole("button", { name: /^确\s*认$/ });
    await expect(reviewConfirm).toBeEnabled();
    const reviewed = await mutationAndRefresh<
      { acceptance_id: number; status: string; project_id: number },
      { items: { acceptance_id: number; status: string; project_id: number }[] }
    >(pmoPage, "staged review", `${base}acceptances/${first.acceptance_id}/review`, listRequest.url(), () => reviewConfirm.click());
    expect(reviewed.post).toMatchObject({ acceptance_id: first.acceptance_id, status: "INTERNAL_APPROVED", project_id: projectId });
    expect(reviewed.refreshed.items).toEqual(expect.arrayContaining([expect.objectContaining({ acceptance_id: first.acceptance_id, status: "INTERNAL_APPROVED", project_id: projectId })]));
    await expect(reviewRow.getByText("待客户确认", { exact: true })).toBeVisible();
    await reviewRow.getByRole("button", { name: "登记客户确认", exact: true }).click();
    const dialog = pmoPage.getByRole("dialog");
    await dialog.getByLabel("客户确认凭证链接", { exact: true }).fill("https://example.com/customer-batch1");
    await dialog.getByLabel("客户确认日期", { exact: true }).fill(today);
    await dialog.getByLabel("客户确认日期", { exact: true }).press("Enter");
    const confirmed = await mutationAndRefresh<
      { acceptance_id: number; status: string }, { items: { acceptance_id: number; status: string }[] }
    >(pmoPage, "staged confirm", `${base}acceptances/${first.acceptance_id}/confirm`, listRequest.url(), () => dialog.getByRole("button", { name: /^确\s*认$/ }).click());
    expect(confirmed.post).toMatchObject({ acceptance_id: first.acceptance_id, status: "ACCEPTED" });
    expect(confirmed.refreshed.items).toEqual(expect.arrayContaining([expect.objectContaining({ acceptance_id: first.acceptance_id, status: "ACCEPTED" })]));
    await expect(reviewRow.getByText("客户已确认", { exact: true })).toBeVisible();
    const invoice = await write(admin, `${base}settlement/invoices`, invoiceData);
    receipt = await write(admin, `${base}settlement/receipts/${receipt.id}/allocate`, { version: receipt.version, allocations: [{ receivable_id: invoice.allocations[0].receivable_id, amount: "40.00" }] });
    expect((await project()).status).toBe("OPERATING");
    await delivery("FINAL_REVIEW", { scope_complete: true }, 409);
    let finalBatch = await write(pm, `${base}acceptances/${last.acceptance_id}/submit`, { version: last.version });
    await delivery("FINAL_REVIEW", { scope_complete: true });
    await delivery("SETTLE", {}, 409);
    finalBatch = await write(pmo, `${base}acceptances/${last.acceptance_id}/review`, { version: finalBatch.version, approve: true });
    await write(pmo, `${base}acceptances/${last.acceptance_id}/confirm`, { version: finalBatch.version, accepted: true, evidence_url: "https://example.com/customer-final", confirmed_on: today });
    const finalFile = await invoiceFile(admin, projectId, "final-invoice.png");
    const finalInvoice = await write(admin, `${base}settlement/invoices`, { project_id: projectId, invoice_no: `INV-FINAL-${suffix}`, issued_on: today, amount: "100.00", invoice_file_id: finalFile, idempotency_key: `invoice-final-${suffix}`, allocations: [{ batch_id: last.acceptance_id, amount: "100.00" }] });
    await delivery("SETTLE");
    await delivery("CLOSE", { archive_url: "https://example.com/archive" }, 409);
    const adminPage = await admin.newPage();
    const requests: string[] = [];
    adminPage.on("request", request => { if (request.url().includes(base)) requests.push(request.url()); });
    await adminPage.goto(`/projects/${projectId}`);
    await expect(adminPage.getByRole("heading", { name: title, exact: true })).toBeVisible();
    await expect(adminPage.getByRole("navigation", { name: "项目状态节点", exact: true })).toBeVisible();
    // Main's overview shows recent activity; finance remains lazy until selected.
    expect(requests.filter(url => /settlement-summary|settlement\/(invoices|receipts|receivables)/.test(url))).toEqual([]);
    await adminPage.getByRole("button", { name: /^验收：/ }).click();
    await expect(adminPage).toHaveURL(new RegExp(`/projects/${projectId}/acceptances$`));
    const batchRow = adminPage.getByRole("row", { name: new RegExp(`第一期-${suffix}`) });
    await expect(batchRow).toBeVisible();
    await expect(adminPage.getByText("首批交付", { exact: true })).toHaveCount(0);
    await batchRow.getByRole("button", { name: "查看详情", exact: true }).click();
    const drawer = adminPage.getByRole("dialog");
    await expect(drawer).toContainText("首批交付");
    const customerProof = drawer.locator(".ant-descriptions-row").filter({ hasText: "客户确认凭证" }).getByRole("link", { name: "打开资料", exact: true });
    await expect(customerProof).toBeVisible();
    await expect(customerProof).toHaveAttribute("href", "https://example.com/customer-batch1");
    await expect(drawer.getByRole("columnheader", { name: "动作", exact: true })).toBeVisible();
    await adminPage.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
    await adminPage.reload();
    await expect(adminPage.getByRole("row", { name: new RegExp(`第一期-${suffix}`) })).toBeVisible();
    await adminPage.getByRole("button", { name: "更多操作", exact: true }).click();
    await adminPage.getByRole("menuitem", { name: "状态记录", exact: true }).click();
    await expect(adminPage.getByText("操作记录", { exact: true })).toBeVisible();
    await expect(adminPage.getByText("以下资料保留创建时的原始内容，与当前项目资料独立。", { exact: true })).toHaveCount(0);
    await adminPage.getByRole("button", { name: "创建申请快照", exact: true }).click();
    await expect(adminPage.getByText("以下资料保留创建时的原始内容，与当前项目资料独立。", { exact: true })).toBeVisible();
    await adminPage.goBack();
    await expect(adminPage).toHaveURL(new RegExp(`/projects/${projectId}/acceptances$`));
    await adminPage.getByRole("button", { name: "返回项目详情", exact: true }).click();
    await adminPage.getByRole("button", { name: /^开票与回款：/ }).click();
    await expect(adminPage).toHaveURL(new RegExp(`/projects/${projectId}/finance$`));
    await expect(adminPage.getByText("待收金额（CNY）", { exact: true })).toBeVisible();
    await expect(adminPage.getByText("160.00", { exact: true }).first()).toBeVisible();
    for (const [label, endpoint] of [["开票台账", "invoices"], ["应收明细", "receivables"], ["收款台账", "receipts"]]) {
      const loaded = adminPage.waitForResponse(response => response.url().includes(`/settlement/${endpoint}?`) && response.request().method() === "GET");
      await adminPage.getByRole("tab", { name: label, exact: true }).click();
      const response = await loaded;
      expect(response.status()).toBe(200);
      expect(new URL(response.url()).searchParams.get("project_id")).toBe(String(projectId));
      await expect(adminPage.getByRole("combobox", { name: "项目", exact: true })).toHaveCount(0);
    }
    receipt = await write(admin, `${base}settlement/receipts/${receipt.id}/allocate`, { version: receipt.version, allocations: [{ receivable_id: invoice.allocations[0].receivable_id, amount: "60.00" }, { receivable_id: finalInvoice.allocations[0].receivable_id, amount: "100.00" }] });
    expect(receipt.unallocated_amount).toBe("0.00");
    const closed = await delivery("CLOSE", { archive_url: "https://example.com/archive" });
    expect(closed.project_id).toBe(projectId);
    expect(closed.project_status).toBe("CLOSED");
    if (process.env.PROJECT_E2E_MODE === "GRANULAR") {
      expect(Object.keys(closed).sort()).toEqual(["lifecycle_actions", "project_id", "project_status", "project_version"]);
    } else {
      expect(Object.keys(closed).sort()).toEqual(["acceptance_source", "acceptance_summary", "accepted_amount", "batches", "can_create_acceptance", "can_view_finance", "currency", "execution_plan", "invoice_status", "invoiced_amount", "lifecycle_actions", "outstanding_amount", "overdue_amount", "project_id", "project_status", "project_version", "quotation_adjustment_pending", "receipt_status", "received_amount", "unallocated_amount"]);
      expect(closed.quotation_adjustment_pending).toBe(false);
    }
    const finished = { ...closed, ...(await summary()) };
    expect(finished.project_status).toBe("CLOSED");
    expect(finished.outstanding_amount).toBe("0.00");
    expect(finished.received_amount).toBe("200.00");
    await adminPage.reload();
    await expect(adminPage.getByText("项目结束", { exact: true }).first()).toBeVisible();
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
    const customer = await write(admin, `${base}customers`, { customer_name: `旧财务来源客户-${suffix}`, customer_full_name: `旧财务来源客户-${suffix}有限公司`, taxpayer_id: "SYNTHETIC-LEGACY-SETTLEMENT" });
    const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
    const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
    const draft = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `source-claim-${suffix}` });
    const ready = await write(pm, `${base}applications/${draft.id}`, { version: draft.version, start_date: date }, 200, "PATCH");
    const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: ready.version });
    const approved = await write(pmo, `${base}applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
    const projectId = approved.project_id;
    const trials = await (await pm.request.get(`${base}trials?search=${encodeURIComponent(title)}`)).json();
    const trial = trials.items.find((row: { project_id: number }) => row.project_id === projectId);
    await write(pm, `${base}trials/${trial.trial_id}/result`, { version: trial.version, result: "SUCCESS" });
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
    const page = await finance.newPage();
    const projectLoaded = page.waitForResponse(response => response.url().endsWith(`${base}projects/${projectId}`) && response.request().method() === "GET");
    await page.goto(`/projects/${projectId}/finance`); expect((await projectLoaded).status()).toBe(200);
    await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
    const loaded = page.waitForResponse(response => response.url().includes(`${base}settlement/receipts?`) && response.request().method() === "GET");
    await page.getByRole("tab", { name: "收款台账", exact: true }).click(); expect((await loaded).status()).toBe(200);
    await page.getByRole("button", { name: "登记收款", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("收款流水号", { exact: true }).fill(`SOURCE-${suffix}`);
    await dialog.getByLabel("收款日期", { exact: true }).fill(date);
    await dialog.getByLabel("收款日期", { exact: true }).press("Enter");
    await dialog.getByLabel("收款金额（CNY）", { exact: true }).fill("10.00");
    await dialog.getByLabel("凭证链接", { exact: true }).fill("https://example.com/test-proof");
    const posted = page.waitForResponse(response => response.url().endsWith(`${base}settlement/receipts`) && response.request().method() === "POST");
    await dialog.getByRole("button", { name: /^保\s*存$/ }).click(); const receiptResponse = await posted; expect(receiptResponse.status(), await receiptResponse.text()).toBe(200);
    await expect(dialog).toHaveCount(0); await expect(page.getByRole("row", { name: new RegExp(`SOURCE-${suffix}`) })).toContainText("10.00");
  } finally { await Promise.allSettled([admin, pmo, pm, finance, reviewer].map(context => context.close())); }
});
