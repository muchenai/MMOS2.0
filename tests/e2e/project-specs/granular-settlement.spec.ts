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
async function invoiceFile(context: BrowserContext, projectId: number) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post("/api/v1/integrations/files", { multipart: { project_id: String(projectId), purpose: "INVOICE", file: { name: "invoice.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") } }, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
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
  const loaded = page.waitForResponse(response => response.url().endsWith(`${auth}state`) && response.request().method() === "GET");
  await page.getByRole("button", { name: "确认保存配置", exact: true }).click();
  expect((await saved).status()).toBe(200); expect((await loaded).status()).toBe(200);
  await expect(page.getByRole("dialog")).toHaveCount(0);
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
  const role = await configure(admin, { kind: "role", name: `独立场景-${actor}-${suffix}`, permission_codes: codes.map(code => `annotation.${code}`), is_active: true, reason: "隔离场景明确授权" });
  const change = { kind: "binding", role_id: role.id, target_type: "person", person_id: identities[actor].person_id, is_active: true, scopes: codes.map(code => ({ permission_code: `annotation.${code}`, scope: "all" })), reason: "隔离场景逐项范围" };
  const binding = await configure(admin, change);
  return { ...change, id: binding.id };
}
async function project(admin: BrowserContext, id: number) {
  const response = await admin.request.get(`${base}projects/${id}`); expect(response.status()).toBe(200); return response.json();
}
async function delivery(admin: BrowserContext, id: number, action: string, extra = {}) {
  return write(admin, `${base}projects/${id}/delivery-action`, { version: (await project(admin, id)).version, action, reason: "隔离场景合法推进", ...extra });
}
async function start(admin: BrowserContext, id: number) {
  if ((await project(admin, id)).status === "OPERATING") return;
  await delivery(admin, id, "ESTABLISH", { internal_approval_url: "https://example.com/approved", customer_confirmation_url: "https://example.com/confirmed" });
  await delivery(admin, id, "START");
}
async function batch(admin: BrowserContext, id: number, suffix: string, isFinal = false) {
  return write(admin, `${base}acceptances`, { project_id: id, title: `独立批次-${suffix}`, delivery_scope: "合成交付范围", amount: "100.00", material_url: "https://example.com/material", is_final: isFinal });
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
    const projectId = await createProject(admin, pm, pmo, suffix);
    const capabilities = await (await pmo.request.get(`${base}capabilities`)).json();
    expect(capabilities.can_record_receipt).toBe(false);
    expect(capabilities.operations["annotation.create_settlement_receipt"]).toBe(false);
    const page = await admin.newPage(); await page.goto("/permissions");
    await expect(page.getByRole("heading", { name: "权限管理", exact: true })).toBeVisible();
    const state = await (await admin.request.get(`${auth}state`)).json();
    const labels = Object.fromEntries(state.catalog.map((row: { code: string; name: string }) => [row.code, row.name]));
    const codes = ["view_project", "view_settlement_receipt", "create_settlement_receipt"];
    const roleName = `独立收款角色-${suffix}`;
    await page.getByRole("button", { name: "新建角色", exact: true }).click();
    await page.getByLabel("角色名称", { exact: true }).fill(roleName);
    for (const code of codes) await page.getByRole("checkbox", { name: labels[`annotation.${code}`], exact: true }).check();
    await save(page, "真实角色配置");
    await page.getByRole("tab", { name: "授权管理", exact: true }).click();
    await page.getByRole("button", { name: "新增授权", exact: true }).click();
    await choose(page, "角色", roleName); await choose(page, "授权人员", "合成独立财务人员");
    for (const code of codes) {
      await page.getByRole("checkbox", { name: labels[`annotation.${code}`], exact: true }).check();
      await choose(page, `${labels[`annotation.${code}`]}数据范围`, "全部");
    }
    await save(page, "独立财务明确授权");
    const employee = await recipient.newPage();
    const financeLoaded = employee.waitForResponse(response => response.url().includes(`${base}settlement/receipts?`) && response.request().method() === "GET");
    await employee.goto(`/projects/${projectId}/finance`);
    expect((await financeLoaded).status()).toBe(200);
    await expect(employee.getByRole("heading", { name: `细粒度结算项目-${suffix}`, exact: true })).toBeVisible();
    await expect(employee.getByRole("tab", { name: "分批进度", exact: true })).toHaveCount(0);
    await employee.getByRole("button", { name: "登记收款", exact: true }).click();
    const dialog = employee.getByRole("dialog");
    await dialog.getByLabel("收款流水号", { exact: true }).fill(`BANK-${suffix}`);
    await dialog.getByLabel("收款日期", { exact: true }).fill(today());
    await dialog.getByLabel("收款金额（CNY）", { exact: true }).fill("10.00");
    await dialog.getByLabel("凭证链接", { exact: true }).fill("https://example.com/test-proof");
    await expect(dialog.getByRole("button", { name: "添加分配", exact: true })).toHaveCount(0);
    const posted = employee.waitForResponse(response => response.url().endsWith(`${base}settlement/receipts`) && response.request().method() === "POST");
    await dialog.getByRole("button", { name: /^保\s*存$/ }).click();
    expect((await posted).status()).toBe(200);
    await expect(dialog).toHaveCount(0);
    await expect(employee.getByRole("row", { name: new RegExp(`BANK-${suffix}`) })).toContainText("10.00");
    await page.getByRole("tab", { name: "角色管理", exact: true }).click();
    await page.getByRole("row").filter({ hasText: roleName }).getByRole("button", { name: /^编\s*辑$/ }).click();
    await page.getByRole("checkbox", { name: labels["annotation.create_settlement_receipt"], exact: true }).uncheck();
    await save(page, "撤回独立收款登记权");
    await employee.reload();
    await expect(employee.getByRole("heading", { name: `细粒度结算项目-${suffix}`, exact: true })).toBeVisible();
    await expect(employee.getByRole("row", { name: new RegExp(`BANK-${suffix}`) })).toBeVisible();
    await expect(employee.getByRole("button", { name: "登记收款", exact: true })).toHaveCount(0);
    await write(recipient, `${base}settlement/receipts`, { project_id: projectId, reference: `revoked-${suffix}`, amount: "10.00", received_on: today(), evidence_url: "https://example.com/test-proof", idempotency_key: `revoked-${suffix}`, allocations: [] }, 403);
    await employee.screenshot({ path: info.outputPath("finance-revoked.png"), fullPage: true });
  } finally { await Promise.allSettled([admin, recipient, pm, pmo].map(context => context.close())); }
});

test("real form validation finishing after authority unmount cannot post a revoked receipt", async ({ browser }) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin"); const pm = await session(browser, "pm1"); const pmo = await session(browser, "pmo"); const recipient = await session(browser, "validation_operator");
  let page: Page | undefined; let instrumented = false;
  const suffix = `${Date.now()}`;
  try {
    const id = await createProject(admin, pm, pmo, suffix);
    const binding = await grant(admin, "validation_operator", ["view_project", "view_settlement_receipt", "create_settlement_receipt"], suffix);
    page = await recipient.newPage(); let posts = 0;
    page.on("request", request => { if (new URL(request.url()).pathname === `${base}settlement/receipts` && request.method() === "POST") posts++; });
    const loaded = page.waitForResponse(response => response.url().includes(`${base}settlement/receipts?`) && response.request().method() === "GET");
    await page.goto(`/projects/${id}/finance`); expect((await loaded).status()).toBe(200);
    await expect(page.getByRole("heading", { name: `细粒度结算项目-${suffix}`, exact: true })).toBeVisible();
    await page.getByRole("button", { name: "登记收款", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("收款流水号", { exact: true }).fill(`LATE-${suffix}`);
    await dialog.getByLabel("收款日期", { exact: true }).fill(today());
    await dialog.getByLabel("收款金额（CNY）", { exact: true }).fill("10.00");
    await dialog.getByLabel("凭证链接", { exact: true }).fill("https://example.com/late-validation");
    await holdRealFieldValidation(page, "收款金额（CNY）"); instrumented = true;
    await dialog.getByRole("button", { name: /^保\s*存$/ }).click();
    await expect.poll(() => page!.evaluate(() => {
      const state = (window as unknown as Record<string, { started: boolean; validated: boolean; completed: boolean }>).__task7RealValidation;
      return state.started && state.validated && !state.completed;
    })).toBe(true);
    expect(posts).toBe(0);
    await configure(admin, { ...binding, scopes: binding.scopes.filter(scope => scope.permission_code !== "annotation.create_settlement_receipt"), reason: "真实校验待完成期间撤权" });
    const refreshed = page.waitForResponse(response => response.url().endsWith(`${base}capabilities`) && response.request().method() === "GET");
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed"))); expect((await refreshed).status()).toBe(200);
    await expect(dialog).toHaveCount(0); await expect(page.getByRole("button", { name: "登记收款", exact: true })).toHaveCount(0);
    await page.evaluate(() => (window as unknown as Record<string, { release: () => void }>).__task7RealValidation.release());
    await expect.poll(() => page!.evaluate(() => (window as unknown as Record<string, { completed: boolean }>).__task7RealValidation.completed)).toBe(true);
    // Wait for the real Form submit continuation, not just the field promise.
    await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    expect(posts).toBe(0);
    await write(recipient, `${base}settlement/receipts`, { project_id: id, reference: `LATE-${suffix}`, received_on: today(), amount: "10.00", evidence_url: "https://example.com/late-validation", idempotency_key: `late-${suffix}`, allocations: [] }, 403);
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

test("return-only and customer-return-only preserve final batch side effects, history withdrawal and late real responses", async ({ browser }, info) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin"); const pm = await session(browser, "pm1"); const pm2 = await session(browser, "pm2"); const pmo = await session(browser, "pmo");
  const internal = await session(browser, "return_operator"); const customer = await session(browser, "customer_return_operator");
  const suffix = `${Date.now()}`;
  let releaseHeldResponse: (() => void) | undefined;
  try {
    const id = await createProject(admin, pm, pmo, suffix); await start(admin, id);
    expect((await pm2.request.get(`${base}projects/${id}`)).status()).toBe(404);
    expect((await pmo.request.get(`${base}projects/${id}`)).status()).toBe(200);
    let binding = await grant(admin, "return_operator", ["view_project", "view_acceptance", "view_acceptance_history", "return_acceptance"], suffix);
    await grant(admin, "customer_return_operator", ["view_project", "view_acceptance", "return_customer_acceptance"], suffix);
    let current = await batch(admin, id, suffix, true);
    current = await write(admin, `${base}acceptances/${current.acceptance_id}/submit`, { version: current.version });
    await delivery(admin, id, "FINAL_REVIEW", { scope_complete: true });
    const before = await project(admin, id);
    await write(internal, `${base}acceptances/${current.acceptance_id}/review`, { version: current.version, approve: true }, 403);
    expect((await project(admin, id)).version).toBe(before.version);
    const page = await internal.newPage();
    const acceptancesLoaded = page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === `${base}acceptances` && url.searchParams.get("offset") === "0" && url.searchParams.get("limit") === "20" && response.request().method() === "GET";
    });
    await page.goto("/acceptances");
    const acceptancesResponse = await acceptancesLoaded; expect(acceptancesResponse.status()).toBe(200); await acceptancesResponse.finished();
    await expect(page.getByRole("heading", { name: "验收管理", exact: true })).toBeVisible();
    const row = page.getByRole("row", { name: new RegExp(`独立批次-${suffix}`) });
    await expect(row.getByText("待内部审核", { exact: true })).toBeVisible();
    await expect(row.getByRole("button", { name: "内部审核通过", exact: true })).toHaveCount(0);
    await row.getByRole("button", { name: "内部审核退回", exact: true }).click();
    await page.getByRole("dialog").getByLabel("说明 / 退回原因", { exact: true }).fill("只允许退回的合法操作");
    const returned = page.waitForResponse(response => response.url().endsWith(`/acceptances/${current.acceptance_id}/review`) && response.request().method() === "POST");
    await page.getByRole("dialog").getByRole("button", { name: /^确\s*认$/ }).click(); expect((await returned).status()).toBe(200);
    await expect(row.getByText("已退回", { exact: true })).toBeVisible(); expect((await project(admin, id)).status).toBe("OPERATING");
    await row.getByRole("button", { name: "查看详情", exact: true }).click();
    await expect(page.getByRole("dialog").getByRole("table", { name: "验收修订记录", exact: true })).toBeVisible();
    binding = { ...binding, scopes: binding.scopes.filter(scope => scope.permission_code !== "annotation.view_acceptance_history"), reason: "撤回独立历史查看" };
    await configure(admin, binding);
    const refreshed = page.waitForResponse(response => response.url().endsWith(`${base}capabilities`) && response.request().method() === "GET");
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed"))); expect((await refreshed).status()).toBe(200);
    await expect(page.getByRole("table", { name: "验收修订记录", exact: true })).toHaveCount(0);
    const afterHistory = await (await internal.request.get(`${base}acceptances?project_id=${id}`)).json();
    expect(afterHistory.items[0].revisions).toEqual([]);
    current = (await (await admin.request.get(`${base}acceptances?project_id=${id}`)).json()).items[0];
    current = await write(admin, `${base}acceptances/${current.acceptance_id}`, { version: current.version, title: current.title, delivery_scope: current.delivery_scope, amount: current.amount, material_url: current.material_url, is_final: true }, 200, "PATCH");
    current = await write(admin, `${base}acceptances/${current.acceptance_id}/submit`, { version: current.version });
    current = await write(admin, `${base}acceptances/${current.acceptance_id}/review`, { version: current.version, approve: true });
    await delivery(admin, id, "FINAL_REVIEW", { scope_complete: true });
    await write(customer, `${base}acceptances/${current.acceptance_id}/confirm`, { version: current.version, accepted: true, confirmed_on: today(), evidence_url: "https://example.com/confirm" }, 403);
    const client = await customer.newPage(); await client.goto("/acceptances");
    await expect(client.getByRole("heading", { name: "验收管理", exact: true })).toBeVisible();
    const customerRow = client.getByRole("row", { name: new RegExp(`独立批次-${suffix}`) });
    await expect(customerRow.getByText("待客户确认", { exact: true })).toBeVisible();
    await expect(customerRow.getByRole("button", { name: "登记客户确认", exact: true })).toHaveCount(0);
    await customerRow.getByRole("button", { name: "登记客户退回", exact: true }).click();
    await client.getByRole("dialog").getByLabel("说明 / 退回原因", { exact: true }).fill("客户退回独立权限");
    const customerReturned = client.waitForResponse(response => response.url().endsWith(`/acceptances/${current.acceptance_id}/confirm`) && response.request().method() === "POST");
    await client.getByRole("dialog").getByRole("button", { name: /^确\s*认$/ }).click(); expect((await customerReturned).status()).toBe(200);
    await expect(customerRow.getByText("已退回", { exact: true })).toBeVisible(); expect((await project(admin, id)).status).toBe("OPERATING");
    current = (await (await admin.request.get(`${base}acceptances?project_id=${id}`)).json()).items[0];
    current = await write(admin, `${base}acceptances/${current.acceptance_id}`, { version: current.version, title: current.title, delivery_scope: current.delivery_scope, amount: current.amount, material_url: current.material_url, is_final: true }, 200, "PATCH");
    current = await write(admin, `${base}acceptances/${current.acceptance_id}/submit`, { version: current.version });
    const reloaded = page.waitForResponse(response => response.url().includes(`${base}acceptances?`) && response.request().method() === "GET");
    await page.reload(); expect((await reloaded).status()).toBe(200);
    await expect(row.getByText("待内部审核", { exact: true })).toBeVisible();
    await row.getByRole("button", { name: "内部审核退回", exact: true }).click();
    let release!: () => void; let fetched!: () => void; let delivered!: () => void;
    const held = new Promise<void>(resolve => { release = resolve; }); const received = new Promise<void>(resolve => { fetched = resolve; });
    releaseHeldResponse = release;
    const completed = new Promise<void>(resolve => { delivered = resolve; });
    let intercepted = false;
    await page.route(`**${base}acceptances?**`, async route => {
      if (intercepted) return route.continue(); intercepted = true;
      const response = await route.fetch(); expect(response.status()).toBe(200); fetched();
      await held; await route.fulfill({ response }); delivered();
    });
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed"))); await received;
    await configure(admin, { ...binding, scopes: binding.scopes.filter(scope => scope.permission_code !== "annotation.return_acceptance"), reason: "加载期间撤回确认权" });
    const newCapabilities = page.waitForResponse(response => response.url().endsWith(`${base}capabilities`) && response.request().method() === "GET");
    await page.evaluate(() => window.dispatchEvent(new Event("erp:permissions-changed"))); expect((await newCapabilities).status()).toBe(200);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    release(); await completed;
    await expect(row).toBeVisible(); await expect(row.getByRole("button", { name: "内部审核退回", exact: true })).toHaveCount(0);
    await write(internal, `${base}acceptances/${current.acceptance_id}/review`, { version: current.version, approve: false, reason: "撤权后的尝试" }, 403);
    await page.screenshot({ path: info.outputPath("return-and-history-revoked.png"), fullPage: true });
    console.log("Held real acceptance GET200; protected save200; capabilities GET200; confirmation removed before unchanged GET release; direct review POST403.");
  } finally { releaseHeldResponse?.(); await Promise.allSettled([admin, pm, pm2, pmo, internal, customer].map(context => context.close())); }
});

test("independent lifecycle and ledgers work without summary and minimum options exclude fully invoiced or paid sources", async ({ browser }, info) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin"); const pm = await session(browser, "pm1"); const pmo = await session(browser, "pmo");
  const lifecycle = await session(browser, "lifecycle_operator"); const ledger = await session(browser, "ledger_operator");
  const suffix = `${Date.now()}`;
  try {
    const id = await createProject(admin, pm, pmo, suffix);
    await grant(admin, "lifecycle_operator", ["view_project", "start_project_execution"], suffix);
    await delivery(admin, id, "ESTABLISH", { internal_approval_url: "https://example.com/approved", customer_confirmation_url: "https://example.com/confirmed" });
    const page = await lifecycle.newPage(); const reads: string[] = [];
    page.on("request", request => reads.push(new URL(request.url()).pathname));
    const lifecycleLoaded = page.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${id}` && response.request().method() === "GET");
    await page.goto(`/projects/${id}`);
    const lifecycleResponse = await lifecycleLoaded; expect(lifecycleResponse.status()).toBe(200); await lifecycleResponse.finished();
    await expect(page.getByRole("heading", { name: `细粒度结算项目-${suffix}`, exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "维护基础资料", exact: true })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "开票与回款", exact: true })).toHaveCount(0);
    await page.getByRole("tab", { name: "生命周期与风险", exact: true }).click();
    await page.getByRole("button", { name: "开始执行", exact: true }).click();
    await page.getByRole("dialog").getByLabel("操作说明", { exact: true }).fill("独立生命周期不需要汇总");
    const started = page.waitForResponse(response => response.url().endsWith(`/projects/${id}/delivery-action`) && response.request().method() === "POST");
    await page.getByRole("dialog").getByRole("button", { name: /^确\s*定$/ }).click(); expect((await started).status()).toBe(200);
    await expect(page.getByRole("dialog")).toHaveCount(0); expect((await project(admin, id)).status).toBe("OPERATING");
    expect(reads.some(path => path.endsWith("/settlement-summary"))).toBe(false);
    await grant(admin, "ledger_operator", ["view_project", "view_settlement_invoice", "create_settlement_invoice", "view_settlement_receipt", "create_settlement_receipt", "allocate_settlement_receipt"], suffix);
    const first = await batch(admin, id, `${suffix}-1`); const second = await batch(admin, id, `${suffix}-2`);
    for (const item of [first, second]) {
      const submitted = await write(admin, `${base}acceptances/${item.acceptance_id}/submit`, { version: item.version });
      const reviewed = await write(admin, `${base}acceptances/${item.acceptance_id}/review`, { version: submitted.version, approve: true });
      await write(admin, `${base}acceptances/${item.acceptance_id}/confirm`, { version: reviewed.version, accepted: true, confirmed_on: today(), evidence_url: "https://example.com/confirm" });
    }
    expect((await ledger.request.get(`${base}acceptances?project_id=${id}`)).status()).toBe(403);
    expect((await ledger.request.get(`${base}settlement/receivables?project_id=${id}`)).status()).toBe(403);
    expect((await ledger.request.get(`${base}projects/${id}/settlement-summary`)).status()).toBe(403);
    let options = await (await ledger.request.get(`${base}settlement/invoice-options?project_id=${id}&offset=0&limit=1`)).json();
    expect(options.count).toBe(2); expect(options.items).toHaveLength(1); expect(Object.keys(options.items[0]).sort()).toEqual(["available_amount", "id", "sequence", "title"]);
    const fileId = await invoiceFile(ledger, id);
    const invoice = await write(ledger, `${base}settlement/invoices`, { project_id: id, invoice_no: `MIN-${suffix}`, issued_on: today(), amount: "100.00", invoice_file_id: fileId, idempotency_key: `min-${suffix}`, allocations: [{ batch_id: first.acceptance_id, amount: "100.00" }] });
    options = await (await ledger.request.get(`${base}settlement/invoice-options?project_id=${id}&offset=0&limit=1`)).json();
    expect(options.count).toBe(1); expect(options.items.map((row: { id: number }) => row.id)).toEqual([second.acceptance_id]);
    let allocationOptions = await (await ledger.request.get(`${base}settlement/allocation-options?project_id=${id}&offset=0&limit=1`)).json();
    expect(allocationOptions.count).toBe(1); expect(Object.keys(allocationOptions.items[0]).sort()).toEqual(["id", "label", "outstanding_amount"]);
    const receipt = await write(ledger, `${base}settlement/receipts`, { project_id: id, reference: `PAID-${suffix}`, received_on: today(), amount: "100.00", evidence_url: "https://example.com/receipt", idempotency_key: `paid-${suffix}`, allocations: [{ receivable_id: invoice.allocations[0].receivable_id, amount: "100.00" }] });
    expect(receipt.unallocated_amount).toBe("0.00");
    allocationOptions = await (await ledger.request.get(`${base}settlement/allocation-options?project_id=${id}&offset=0&limit=1`)).json(); expect(allocationOptions).toEqual({ count: 0, items: [] });
    const finance = await ledger.newPage();
    const projectLoaded = finance.waitForResponse(response => response.url().endsWith(`${base}projects/${id}`) && response.request().method() === "GET");
    const ledgerLoaded = finance.waitForResponse(response => response.url().includes(`${base}settlement/invoices?`) && response.request().method() === "GET");
    await finance.goto(`/projects/${id}/finance`); expect((await projectLoaded).status()).toBe(200); expect((await ledgerLoaded).status()).toBe(200);
    await expect(finance.getByRole("heading", { name: `细粒度结算项目-${suffix}`, exact: true })).toBeVisible();
    await expect(finance.getByRole("row", { name: new RegExp(`MIN-${suffix}`) })).toBeVisible();
    await finance.getByRole("button", { name: "登记发票", exact: true }).click();
    const minimumLoaded = finance.waitForResponse(response => response.url().includes(`${base}settlement/invoice-options?`) && response.request().method() === "GET");
    await finance.getByRole("dialog").getByRole("button", { name: "添加分配", exact: true }).click();
    expect((await minimumLoaded).status()).toBe(200);
    await finance.getByRole("dialog").getByLabel("验收批次", { exact: true }).click();
    await expect(finance.locator(".ant-select-dropdown:visible")).toContainText(`独立批次-${suffix}-2`);
    await expect(finance.locator(".ant-select-dropdown:visible")).not.toContainText(`独立批次-${suffix}-1`);
    await finance.keyboard.press("Escape"); await finance.getByRole("dialog").getByRole("button", { name: /^取\s*消$/ }).click();
    await expect(finance.getByRole("tab", { name: "分批进度", exact: true })).toHaveCount(0);
    await expect(finance.getByRole("tab", { name: "应收明细", exact: true })).toHaveCount(0);
    await finance.getByRole("tab", { name: "收款台账", exact: true }).click();
    await expect(finance.getByRole("row", { name: new RegExp(`PAID-${suffix}`) })).toBeVisible();
    await finance.screenshot({ path: info.outputPath("ledger-without-summary.png"), fullPage: true });
  } finally { await Promise.allSettled([admin, pm, pmo, lifecycle, ledger].map(context => context.close())); }
});
