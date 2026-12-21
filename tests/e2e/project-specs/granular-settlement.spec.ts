import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const auth = "/api/v1/iam/authorization/";
test.use({ actionTimeout: 15_000 });
const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown, expected = 200, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
  expect(response.status(), await response.text()).toBe(expected);
  return response.json();
}
async function uploadFile(context: BrowserContext, projectId: number, purpose = "INVOICE") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post("/api/v1/integrations/files", { multipart: { project_id: String(projectId), purpose, file: { name: `${purpose.toLowerCase()}.png`, mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") } }, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()).file_id;
}
async function choose(page: Page, label: string, name: string) {
  await page.getByLabel(label, { exact: true }).click();
  if (label.endsWith("数据范围") && name === "全部") {
    // Both enabled scopes are self/all; keyboard selection avoids a portal
    // moving outside the scrollable permission editor during layout changes.
    await page.getByLabel(label, { exact: true }).press("ArrowUp");
    await page.getByLabel(label, { exact: true }).press("Enter");
    await expect(page.getByLabel(label, { exact: true }).locator("..")).toContainText("全部");
    return;
  }
  if (label === "授权人员") await page.getByLabel(label, { exact: true }).fill(name);
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: name }).click();
}
async function save(page: Page, reason: string) {
  await page.getByLabel("变更原因", { exact: true }).fill(reason);
  await page.getByRole("button", { name: "预览影响", exact: true }).click();
  await expect(page.getByRole("button", { name: "确认保存配置", exact: true })).toBeEnabled();
  const saved = page.waitForResponse(response => response.url().endsWith(`${auth}save`) && response.request().method() === "POST");
  const loaded = page.waitForResponse(response => new URL(response.url()).pathname === `${auth}state` && response.request().method() === "GET");
  await page.getByRole("button", { name: "确认保存配置", exact: true }).click();
  expect((await saved).status()).toBe(200); expect((await loaded).status()).toBe(200);
  await expect(page.getByRole("dialog")).toHaveCount(0);
}
async function ensureBankAccount(admin: BrowserContext) {
  const existing = await (await admin.request.get(`${base}bank-accounts`)).json();
  const ready = existing.items.find((row: { status: string; opening_date: string | null }) => row.status === "ACTIVE" && row.opening_date);
  if (ready) return ready.id as number;
  const tag = randomUUID().replace(/-/g, "").slice(0, 8);
  const companyId = existing.company_options?.[0]?.id;
  const bank = await write(admin, `${base}banks`, { name: `合成细权银行-${tag}`, is_active: true });
  const account = await write(admin, `${base}bank-accounts`, { ...(companyId ? { company_id: companyId } : {}), bank_id: bank.id, name: `合成细权基本户-${tag}`, holder_name: "合成户名", account_number: `6223${tag}`, currency: "CNY" });
  await write(admin, `${base}bank-accounts/${account.id}/opening`, { opening_date: "2026-01-01", opening_amount: "0.00", reason: "合成细权期初", evidence_reference: `GOPEN-${tag}`, version: account.version, idempotency_key: `gopen-${tag}` });
  return account.id as number;
}
async function ensureCustomerCompany(admin: BrowserContext, customerId: number) {
  const existing = await (await admin.request.get(`${base}customer-companies?customer_id=${customerId}`)).json();
  const ready = existing.items.find((row: { status: string }) => row.status === "ACTIVE");
  if (ready) return ready.company_id as number;
  const tag = randomUUID().replace(/-/g, "").slice(0, 8).toUpperCase();
  const created = await write(admin, `${base}customer-companies`, { customer_id: customerId, short_name: `合成细权主体-${tag}`, full_name: `合成细权主体-${tag}有限公司`, taxpayer_id: `GSYN${tag}` });
  return created.company_id as number;
}
async function issueInvoice(admin: BrowserContext, batchRow: { acceptance_id: number; version: number }, companyId: number, fileId: number, invoiceNo: string, issuedOn: string, key: string) {
  const app = await write(admin, `${base}billing-applications`, { items: [{ acceptance_id: batchRow.acceptance_id, version: batchRow.version }], idempotency_key: `app-${key}`, reason: "合成细权开票申请" });
  const confirmed = await write(admin, `${base}finance/billing-applications/${app.id}/confirm-company`, { company_id: companyId, version: app.version, idempotency_key: `confirm-${key}` });
  return write(admin, `${base}settlement/invoices/from-billing-application`, { application_id: confirmed.id, version: confirmed.version, invoice_no: invoiceNo, issued_on: issuedOn, invoice_file_id: fileId, idempotency_key: key });
}
async function financeCodes(admin: BrowserContext, resources: string[]) {
  const state = await (await admin.request.get(`${auth}state`)).json();
  const prefixes = resources.map(r => `iam.fin_${r}_`);
  return [
    "iam.access_finance",
    ...state.catalog
      .map((row: { code: string }) => row.code)
      .filter((code: string) =>
        prefixes.some(prefix => code.startsWith(prefix)) &&
        !(resources.includes("cash") && !resources.includes("cash_balance") && code.startsWith("iam.fin_cash_balance_")) &&
        !(resources.includes("cash") && !resources.includes("cash_overview") && code.startsWith("iam.fin_cash_overview_"))
      ),
  ];
}
async function createProject(admin: BrowserContext, _pm: BrowserContext, _pmo: BrowserContext, suffix: string) {
  const titles = ["ordinary finance operator", "real form validation", "return-only", "independent lifecycle"];
  const index = titles.findIndex(title => test.info().title.startsWith(title));
  expect(index).toBeGreaterThanOrEqual(0);
  const id = identities.legacy_granular_projects[index] as number;
  expect(id).toBeTruthy();
  const source = await project(admin, id);
  expect(source.commercial_workflow_version).toBe(1);
  await write(admin, `${base}projects/${id}`, { version: source.version, project_name: `细粒度结算项目-${suffix}` }, 200, "PATCH");
  return id;
}
async function configure(admin: BrowserContext, change: Record<string, unknown>) {
  const preview = await write(admin, `${auth}preview`, change);
  return write(admin, `${auth}save`, { ...change, preview_token: preview.preview_token });
}
async function grant(admin: BrowserContext, actor: string, codes: string[], suffix: string) {
  const fullCodes = codes.map(code => (code.includes(".") ? code : `annotation.${code}`));
  const role = await configure(admin, { kind: "role", name: `独立场景-${actor}-${suffix}`, permission_codes: fullCodes, is_active: true, reason: "隔离场景明确授权" });
  const change = { kind: "binding", role_id: role.id, target_type: "person", person_id: identities[actor].person_id, is_active: true, scopes: fullCodes.map(code => ({ permission_code: code, scope: "all" })), reason: "隔离场景逐项范围" };
  const binding = await configure(admin, change);
  return { ...change, id: binding.id };
}
async function project(admin: BrowserContext, id: number) {
  const response = await admin.request.get(`${base}projects/${id}`); expect(response.status()).toBe(200); return response.json();
}
async function batch(admin: BrowserContext, id: number, suffix: string, isFinal = false) {
  const evidenceFileId = await uploadFile(admin, id, "EVIDENCE");
  return write(admin, `${base}acceptances`, { project_id: id, idempotency_key: `granular-${suffix}`, amount: "100.00", tax_basis: "EXCLUSIVE", period_start: "2026-10-01", period_end: "2026-10-02", quantity_description: "100", evidence_file_id: evidenceFileId, remarks: `独立批次-${suffix}`, is_final: isFinal });
}
// Instrument only latency of the actual mounted @rc-component/form validator.
// Both fulfilled and rejected results are preserved; no rule or result is replaced.
async function holdRealFieldValidation(page: Page, label: string) {
  await page.getByLabel(label, { exact: true }).evaluate(element => {
    type Field = { props?: { name?: unknown }; validateRules: (options?: unknown) => Promise<unknown> };
    type Fiber = { return?: Fiber; stateNode?: Field };
    const key = Object.getOwnPropertyNames(element).find(name => name.startsWith("__reactFiber$"));
    if (!key) throw new Error("Expected mounted React input fiber for real validation latency");
    let fiber = (element as unknown as Record<string, Fiber>)[key];
    let field: Field | undefined;
    while (fiber) {
      const candidate = fiber.stateNode;
      if (candidate && typeof candidate.validateRules === "function" && JSON.stringify(candidate.props?.name) === '["amount"]') { field = candidate; break; }
      fiber = fiber.return!;
    }
    if (!field) throw new Error("Expected actual mounted amount Field.validateRules instance");
    let release!: () => void;
    const held = new Promise<void>(resolve => { release = resolve; });
    const original = field.validateRules;
    const state = { field, original, release, started: false, validated: false, completed: false };
    (window as unknown as Record<string, unknown>).__task7RealValidation = state;
    field.validateRules = async options => {
      state.started = true;
      try { const result = await original.call(field, options); state.validated = true; await held; return result; }
      catch (error) { state.validated = true; await held; throw error; }
      finally { state.completed = true; }
    };
  });
}

test("ordinary finance operator receives a UI role, records unallocated cash, then UI revoke removes entry and direct POST", async ({ browser }, info) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin");
  const recipient = await session(browser, "financial_operator");
  const pm = await session(browser, "pm1"); const pmo = await session(browser, "pmo");
  const suffix = `${Date.now()}`;
  try {
    await createProject(admin, pm, pmo, suffix);
    const bankAccountId = await ensureBankAccount(admin);
    const capabilities = await (await pmo.request.get(`${base}capabilities`)).json();
    expect(capabilities.can_record_receipt).toBe(false);
    expect(capabilities.operations["annotation.create_settlement_receipt"]).toBe(false);
    await grant(admin, "financial_operator", await financeCodes(admin, ["cash", "bank"]), `fields-${suffix}`);
    const page = await admin.newPage(); await page.goto("/permissions?tab=roles");
    await expect(page.getByRole("tab", { name: "角色管理", selected: true })).toBeVisible();
    const state = await (await admin.request.get(`${auth}state`)).json();
    const labels = Object.fromEntries(state.catalog.map((row: { code: string; name: string }) => [row.code, row.name]));
    const codes = ["view_cash_journal", "create_cash_entry"];
    const roleName = `独立收款角色-${suffix}`;
    await page.getByRole("button", { name: "新建角色", exact: true }).click();
    await page.getByLabel("角色名称", { exact: true }).fill(roleName);
    await page.getByLabel("变更原因", { exact: true }).fill("真实角色配置");
    await page.getByRole("button", { name: "下一步：配置权限", exact: true }).click();
    await page.getByRole("button", { name: "添加权限", exact: true }).click();
    const picker = page.getByRole("dialog", { name: "添加角色权限", exact: true });
    for (const code of codes) {
      await picker.getByLabel("搜索权限", { exact: true }).fill(`annotation.${code}`);
      await picker.getByRole("checkbox", { name: labels[`annotation.${code}`], exact: true }).check();
    }
    await picker.getByRole("button", { name: "加入待保存配置", exact: true }).click();
    await expect(picker).toHaveCount(0);
    await save(page, "真实角色配置");
    await page.getByRole("tab", { name: "授权管理", exact: true }).click();
    await page.getByRole("button", { name: "新增授权", exact: true }).click();
    await choose(page, "角色", roleName); await choose(page, "授权人员", "合成独立财务人员");
    const expand = page.getByRole("button", { name: /^展开全部分组/ });
    if (await expand.isVisible()) await expand.click();
    for (const code of codes) {
      await page.getByRole("checkbox", { name: labels[`annotation.${code}`], exact: true }).check();
    }
    await save(page, "独立财务明确授权");
    const employee = await recipient.newPage();
    const cashLoaded = employee.waitForResponse(response => new URL(response.url()).pathname === `${base}cash-journal` && response.request().method() === "GET");
    await employee.goto("/workbench/cash");
    expect((await cashLoaded).status()).toBe(200);
    await employee.getByRole("toolbar", { name: "日记账操作" }).getByRole("button", { name: "登记收入", exact: true }).click();
    const dialog = employee.getByRole("dialog", { name: "登记收入", exact: true });
    await dialog.getByLabel("银行账户", { exact: true }).click();
    await employee.locator(".ant-select-dropdown:visible .ant-select-item-option-content").first().click();
    await dialog.getByLabel(/实际收付日期$/).fill(today());
    await dialog.getByLabel(/摘要$/).fill(`BANK-${suffix}`);
    await dialog.getByLabel(/付款人$/).fill("合成客户");
    await dialog.getByLabel(/本次实际收入（元）$/).fill("10.00");
    await dialog.getByLabel(/收付依据$/).fill("https://example.com/test-proof");
    await expect(dialog.getByRole("combobox", { name: /关联业务$/ })).toHaveCount(0);
    const posted = employee.waitForResponse(response => response.url().endsWith(`${base}cash-journal`) && response.request().method() === "POST");
    await dialog.getByRole("button", { name: "保存日记账", exact: true }).click();
    expect((await posted).status()).toBe(200);
    await expect(dialog).toHaveCount(0);
    await expect(employee.getByRole("row", { name: new RegExp(`BANK-${suffix}`) })).toContainText("10.00");
    await page.getByRole("tab", { name: "角色管理", exact: true }).click();
    await page.getByRole("row").filter({ hasText: roleName }).getByRole("button", { name: /^编\s*辑$/ }).click();
    await page.getByRole("button", { name: "添加权限", exact: true }).click();
    const editPicker = page.getByRole("dialog", { name: "添加角色权限", exact: true });
    await editPicker.getByLabel("搜索权限", { exact: true }).fill("annotation.create_cash_entry");
    await editPicker.getByRole("checkbox", { name: labels["annotation.create_cash_entry"], exact: true }).uncheck();
    await editPicker.getByRole("button", { name: "加入待保存配置", exact: true }).click();
    await expect(editPicker).toHaveCount(0);
    await save(page, "撤回独立收款登记权");
    await employee.reload();
    await expect(employee.getByRole("row", { name: new RegExp(`BANK-${suffix}`) })).toBeVisible();
    await expect(employee.getByRole("button", { name: "登记收入", exact: true })).toHaveCount(0);
    await write(recipient, `${base}cash-journal`, { bank_account_id: bankAccountId, purpose: "OTHER_INCOME", business_date: today(), payer: "合成客户", summary: `revoked-${suffix}`, income: "10.00", evidence_reference: "https://example.com/test-proof", idempotency_key: `revoked-${suffix}`, allocations: [] }, 403);
    await employee.screenshot({ path: info.outputPath("finance-revoked.png"), fullPage: true });
  } finally { await Promise.allSettled([admin, recipient, pm, pmo].map(context => context.close())); }
});

test("real form validation finishing after authority unmount cannot post a revoked receipt", async ({ browser }) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin"); const pm = await session(browser, "pm1"); const pmo = await session(browser, "pmo"); const recipient = await session(browser, "validation_operator");
  let page: Page | undefined; let instrumented = false;
  const suffix = `${Date.now()}`;
  try {
    await createProject(admin, pm, pmo, suffix);
    const bankAccountId = await ensureBankAccount(admin);
    const fields = await financeCodes(admin, ["cash", "bank"]);
    const binding = await grant(admin, "validation_operator", [...fields, "view_cash_journal", "create_cash_entry"], suffix);
    page = await recipient.newPage(); let posts = 0;
    page.on("request", request => { if (new URL(request.url()).pathname === `${base}cash-journal` && request.method() === "POST") posts++; });
    const loaded = page.waitForResponse(response => new URL(response.url()).pathname === `${base}cash-journal` && response.request().method() === "GET");
    await page.goto("/workbench/cash"); expect((await loaded).status()).toBe(200);
    await page.getByRole("toolbar", { name: "日记账操作" }).getByRole("button", { name: "登记收入", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "登记收入", exact: true });
    await dialog.getByLabel("银行账户", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").first().click();
    await dialog.getByLabel(/实际收付日期$/).fill(today());
    await dialog.getByLabel(/摘要$/).fill(`LATE-${suffix}`);
    await dialog.getByLabel(/付款人$/).fill("合成客户");
    await dialog.getByLabel(/本次实际收入（元）$/).fill("10.00");
    await dialog.getByLabel(/收付依据$/).fill("https://example.com/late-validation");
    await holdRealFieldValidation(page, "本次实际收入（元）"); instrumented = true;
    await dialog.getByRole("button", { name: "保存日记账", exact: true }).click();
    await expect.poll(() => page!.evaluate(() => {
      const state = (window as unknown as Record<string, { started: boolean; validated: boolean; completed: boolean }>).__task7RealValidation;
      return state.started && state.validated && !state.completed;
    })).toBe(true);
    expect(posts).toBe(0);
    await configure(admin, { ...binding, scopes: binding.scopes.filter(scope => scope.permission_code !== "annotation.create_cash_entry"), reason: "真实校验待完成期间撤权" });
    const refreshed = page.waitForResponse(response => response.url().endsWith(`${base}capabilities`) && response.request().method() === "GET");
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed"))); expect((await refreshed).status()).toBe(200);
    await expect(dialog).toHaveCount(0); await expect(page.getByRole("button", { name: "登记收入", exact: true })).toHaveCount(0);
    await page.evaluate(() => (window as unknown as Record<string, { release: () => void }>).__task7RealValidation.release());
    await expect.poll(() => page!.evaluate(() => (window as unknown as Record<string, { completed: boolean }>).__task7RealValidation.completed)).toBe(true);
    // Wait for the real Form submit continuation, not just the field promise.
    await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    expect(posts).toBe(0);
    await write(recipient, `${base}cash-journal`, { bank_account_id: bankAccountId, purpose: "OTHER_INCOME", business_date: today(), payer: "合成客户", summary: `LATE-${suffix}`, income: "10.00", evidence_reference: "https://example.com/late-validation", idempotency_key: `late-${suffix}`, allocations: [] }, 403);
    console.log("Actual amount validator completed under controlled latency; mounted authority revoked/unmounted; late Form continuation made zero POST; independent CSRF POST403.");
  } finally {
    try {
      if (page && instrumented) await page.evaluate(() => {
        const state = (window as unknown as Record<string, { field: { validateRules: unknown }; original: unknown; release: () => void }>).__task7RealValidation;
        state.field.validateRules = state.original; state.release(); delete (window as unknown as Record<string, unknown>).__task7RealValidation;
      });
    } finally { await Promise.allSettled([admin, pm, pmo, recipient].map(context => context.close())); }
  }
});

test("return-only enforces V2 return scope, history withdrawal and revocation", async ({ browser }, info) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin"); const pm = await session(browser, "pm1"); const pm2 = await session(browser, "pm2"); const pmo = await session(browser, "pmo");
  const internal = await session(browser, "return_operator");
  const suffix = `${Date.now()}`;
  try {
    const id = await createProject(admin, pm, pmo, suffix);
    expect((await pm2.request.get(`${base}projects/${id}`)).status()).toBe(404);
    expect((await pmo.request.get(`${base}projects/${id}`)).status()).toBe(200);
    let binding = await grant(admin, "return_operator", ["view_project", "view_acceptance", "view_acceptance_history", "return_acceptance"], suffix);
    let current = await batch(admin, id, suffix, true);
    current = await write(admin, `${base}acceptances/${current.acceptance_id}/submit`, { version: current.version });
    const before = await project(admin, id);
    await write(internal, `${base}acceptances/${current.acceptance_id}/review`, { version: current.version, approve: true, tax_basis: "EXCLUSIVE" }, 403);
    expect((await project(admin, id)).version).toBe(before.version);
    const returned = await write(internal, `${base}acceptances/${current.acceptance_id}/review`, { version: current.version, approve: false, reason: "只允许退回的合法操作" });
    expect(returned.status).toBe("NEEDS_CHANGES");
    expect((await project(admin, id)).status).toBe("OPERATING");
    const page = await internal.newPage();
    await page.goto("/acceptances");
    const search = page.getByRole("searchbox", { name: "搜索验收" });
    await expect(search).toBeVisible();
    await search.fill(`细粒度结算项目-${suffix}`);
    await search.press("Enter");
    const row = page.getByRole("row", { name: new RegExp(`细粒度结算项目-${suffix}.*第 ${current.sequence} 批`) });
    await expect(row.getByText("已退回", { exact: true })).toBeVisible();
    await row.getByRole("button", { name: "查看详情", exact: true }).click();
    await expect(page.getByRole("dialog").getByRole("table", { name: "验收修订记录", exact: true })).toBeVisible();
    binding = { ...binding, scopes: binding.scopes.filter(scope => scope.permission_code !== "annotation.view_acceptance_history"), reason: "撤回独立历史查看" };
    await configure(admin, binding);
    const refreshed = page.waitForResponse(response => response.url().endsWith(`${base}capabilities`) && response.request().method() === "GET");
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed"))); expect((await refreshed).status()).toBe(200);
    await expect(page.getByRole("table", { name: "验收修订记录", exact: true })).toHaveCount(0);
    const afterHistory = await (await internal.request.get(`${base}acceptances?project_id=${id}`)).json();
    expect(afterHistory.items[0].revisions).toEqual([]);
    current = await write(admin, `${base}acceptances/${returned.acceptance_id}/submit`, { version: returned.version });
    await configure(admin, { ...binding, scopes: binding.scopes.filter(scope => scope.permission_code !== "annotation.return_acceptance"), reason: "撤回退回权" });
    await write(internal, `${base}acceptances/${current.acceptance_id}/review`, { version: current.version, approve: false, reason: "撤权后的尝试" }, 403);
    await page.screenshot({ path: info.outputPath("return-and-history-revoked.png"), fullPage: true });
  } finally { await Promise.allSettled([admin, pm, pm2, pmo, internal].map(context => context.close())); }
});

test("independent lifecycle and ledgers work without summary and minimum options exclude fully invoiced or paid sources", async ({ browser }, info) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin"); const pm = await session(browser, "pm1"); const pmo = await session(browser, "pmo");
  const lifecycle = await session(browser, "lifecycle_operator"); const ledger = await session(browser, "ledger_operator");
  const suffix = `${Date.now()}`;
  try {
    const id = await createProject(admin, pm, pmo, suffix);
    await grant(admin, "lifecycle_operator", ["view_project", "view_project_notifications", "pause_project_execution"], suffix);
    const page = await lifecycle.newPage(); const reads: string[] = [];
    page.on("request", request => reads.push(new URL(request.url()).pathname));
    const lifecycleLoaded = page.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${id}` && response.request().method() === "GET");
    await page.goto(`/projects/${id}`);
    const lifecycleResponse = await lifecycleLoaded; expect(lifecycleResponse.status()).toBe(200); await lifecycleResponse.finished();
    await expect(page.getByRole("heading", { name: `细粒度结算项目-${suffix}`, exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "维护基础资料", exact: true })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "开票与回款", exact: true })).toHaveCount(0);
    await page.getByRole("button", { name: "更多操作", exact: true }).click();
    await page.getByRole("menuitem", { name: "项目暂停", exact: true }).click();
    await page.getByRole("dialog").getByLabel("暂停原因", { exact: true }).fill("独立生命周期不需要汇总");
    const paused = page.waitForResponse(response => response.url().endsWith(`/projects/${id}/delivery-action`) && response.request().method() === "POST");
    await page.getByRole("dialog").getByRole("button", { name: /^确\s*定$/ }).click();
    expect((await paused).status()).toBe(200);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect((await project(admin, id)).status).toBe("PAUSED");
    expect(reads.some(path => path.endsWith("/settlement-summary"))).toBe(false);
    const bankAccountId = await ensureBankAccount(admin);
    const companyId = await ensureCustomerCompany(admin, (await project(admin, id)).customer_id);
    const ledgerFields = await financeCodes(admin, ["invoice", "receipt", "receivable"]);
    await grant(admin, "ledger_operator", [...ledgerFields, "view_project", "view_settlement_invoice", "create_settlement_invoice", "view_settlement_receipt", "create_settlement_receipt", "allocate_settlement_receipt"], suffix);
    const first = await batch(admin, id, `${suffix}-1`); const second = await batch(admin, id, `${suffix}-2`);
    const approvedBatches = [];
    for (const item of [first, second]) {
      const submitted = await write(admin, `${base}acceptances/${item.acceptance_id}/submit`, { version: item.version });
      approvedBatches.push(await write(pmo, `${base}acceptances/${item.acceptance_id}/review`, { version: submitted.version, approve: true, tax_basis: "EXCLUSIVE" }));
    }
    expect((await ledger.request.get(`${base}acceptances?project_id=${id}`)).status()).toBe(403);
    expect((await ledger.request.get(`${base}settlement/receivables?project_id=${id}`)).status()).toBe(403);
    expect((await ledger.request.get(`${base}projects/${id}/settlement-summary`)).status()).toBe(403);
    let options = await (await ledger.request.get(`${base}settlement/invoice-options?project_id=${id}&offset=0&limit=1`)).json();
    expect(options.count).toBe(2); expect(options.items).toHaveLength(1); expect(Object.keys(options.items[0]).filter(key => key !== "field_access").sort()).toEqual(["available_amount", "id", "sequence", "title"]);
    const fileId = await uploadFile(admin, id, "INVOICE");
    const invoice = await issueInvoice(admin, approvedBatches[0], companyId, fileId, `MIN-${suffix}`, today(), `min-${suffix}`);
    options = await (await ledger.request.get(`${base}settlement/invoice-options?project_id=${id}&offset=0&limit=1`)).json();
    expect(options.count).toBe(1); expect(options.items.map((row: { id: number }) => row.id)).toEqual([second.acceptance_id]);
    let allocationOptions = await (await ledger.request.get(`${base}settlement/allocation-options?project_id=${id}&offset=0&limit=1`)).json();
    expect(allocationOptions.count).toBe(1); expect(Object.keys(allocationOptions.items[0]).filter(key => key !== "field_access").sort()).toEqual(["id", "label", "outstanding_amount"]);
    const cash = await write(admin, `${base}cash-journal`, { bank_account_id: bankAccountId, business_date: today(), payer: "合成旧流程客户", summary: `PAID-${suffix}`, income: "100.00", idempotency_key: `paid-${suffix}`, allocations: [{ receivable_id: invoice.allocations[0].receivable_id, amount: "100.00" }] });
    expect(cash.unallocated_amount).toBe("0.00");
    allocationOptions = await (await ledger.request.get(`${base}settlement/allocation-options?project_id=${id}&offset=0&limit=1`)).json(); expect(allocationOptions).toMatchObject({ count: 0, items: [] });
    const finance = await ledger.newPage();
    const projectLoaded = finance.waitForResponse(response => response.url().endsWith(`${base}projects/${id}`) && response.request().method() === "GET");
    const ledgerLoaded = finance.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${id}/settlement/invoices` && response.request().method() === "GET");
    await finance.goto(`/projects/${id}/finance`); expect((await projectLoaded).status()).toBe(200); expect((await ledgerLoaded).status()).toBe(200);
    await expect(finance.getByRole("heading", { name: `细粒度结算项目-${suffix}`, exact: true })).toBeVisible();
    await expect(finance.getByRole("row", { name: new RegExp(`MIN-${suffix}`) })).toBeVisible();
    await expect(finance.getByRole("button", { name: "登记发票", exact: true })).toHaveCount(0);
    await expect(finance.getByRole("tab", { name: "分批进度", exact: true })).toHaveCount(0);
    await expect(finance.getByRole("tab", { name: "应收明细", exact: true })).toHaveCount(0);
    await finance.getByRole("tab", { name: "回款", exact: true }).click();
    await expect(finance.getByRole("row", { name: new RegExp(`CASH-${cash.id}-${id}`) })).toBeVisible();
    await finance.screenshot({ path: info.outputPath("ledger-without-summary.png"), fullPage: true });
  } finally { await Promise.allSettled([admin, pm, pmo, lifecycle, ledger].map(context => context.close())); }
});
