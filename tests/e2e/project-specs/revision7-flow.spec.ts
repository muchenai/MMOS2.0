import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64");
test.use({ actionTimeout: 15_000 });
test.setTimeout(150_000);
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function read(context: BrowserContext, path: string) {
  const response = await context.request.get(base + path);
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}
async function write(context: BrowserContext, path: string, data: unknown, expected = 200, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(path.startsWith("/") ? path : base + path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(expected);
  return response.json();
}
async function grant(admin: BrowserContext, role: string, codes: string[], scope = "all") {
  for (const code of codes) {
    const permission_code = code.includes(".") ? code : `annotation.${code}`;
    const change = { kind: "exception", person_id: identities[role].person_id, effect: "allow", reason: "revision7隔离验收明确授权", scopes: [{ permission_code, scope }] };
    const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
    await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
  }
}
async function financeCodes(admin: BrowserContext, resources: string[]) {
  const state = await (await admin.request.get("/api/v1/iam/authorization/state")).json();
  const prefixes = resources.map(r => `iam.fin_${r}_`);
  return [
    "iam.access_finance",
    ...state.catalog.map((row: { code: string }) => row.code).filter((code: string) => prefixes.some(prefix => code.startsWith(prefix))),
  ];
}
async function ensureCustomerCompany(admin: BrowserContext, customerId: number, fullName: string, taxpayerId: string) {
  const existing = await read(admin, `customer-companies?customer_id=${customerId}`);
  const ready = existing.items.find((row: { status: string; full_name: string }) => row.status === "ACTIVE" && row.full_name === fullName);
  if (ready) return ready;
  const tag = randomUUID().replace(/-/g, "").slice(0, 6).toUpperCase();
  return write(admin, "customer-companies", { customer_id: customerId, short_name: `合成主体-${tag}`, full_name: fullName, taxpayer_id: taxpayerId });
}
async function clickPost(page: Page, path: string, name: string) {
  const response = page.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname === base + path);
  await page.getByRole("button", { name, exact: true }).click();
  const result = await response;
  expect(result.status(), await result.text()).toBe(200);
  return result.json();
}
async function actors(browser: Browser) {
  const [admin, pmo, pm] = await Promise.all(["permission_admin", "pmo", "pm1"].map(role => session(browser, role)));
  await grant(admin, "pmo", ["assign_application_pm", "edit_application", "view_application"]);
  if (process.env.PROJECT_E2E_MODE === "GRANULAR") await grant(admin, "pm1", ["edit_project_basics"], "self");
  await grant(admin, "pm1", ["manage_project_output_configuration"], "self");
  return { admin, pmo, pm, close: () => Promise.all([admin, pmo, pm].map(context => context.close())) };
}
async function candidate(a: Awaited<ReturnType<typeof actors>>, title: string, signing = false, customerId?: number, reviewUi = false) {
  const customer = customerId ? { customer_id: customerId } : await write(a.admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `${title}客户`, requires_quotation_signing: signing });
  const requirement = await write(a.pmo, "requirements", { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
  expect(requirement.flow_revision).toBe(7);
  const available = await write(a.pmo, `requirements/${requirement.id}/submit`, { version: requirement.version });
  const draft = await write(a.pm, `requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: randomUUID() });
  const prepared = await write(a.pm, `applications/${draft.id}`, { version: draft.version, project_name: title, task_type: "文本", start_date: "2026-10-01" }, 200, "PATCH");
  const submitted = await write(a.pm, `applications/${draft.id}/submit`, { version: prepared.version });
  expect(submitted.status).toBe("SUBMITTED");
  let approved;
  if (reviewUi) {
    const page = await a.pmo.newPage();
    await page.goto(`/applications/${draft.id}`);
    await page.getByRole("button", { name: "前往待办处理", exact: true }).click();
    const reviewResponse = page.waitForResponse(r => r.request().method() === "POST" && /\/approvals\/todos\/\d+\/review$/.test(new URL(r.url()).pathname));
    await page.getByRole("button", { name: "通过并立项", exact: true }).click();
    const reviewed = await reviewResponse; expect(reviewed.status(), await reviewed.text()).toBe(200);
    approved = await read(a.pmo, `applications/${draft.id}`);
    await page.close();
  } else approved = await write(a.pmo, `applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
  const project = await read(a.pm, `projects/${approved.project_id}`);
  expect(project.flow_revision).toBe(7);
  expect(project.status).toBe("TRIAL");
  const trials = await read(a.pm, "trials?limit=100");
  const trial = trials.items.find((row: { project_id: number }) => row.project_id === project.project_id);
  expect(trial).toBeTruthy();
  return { id: project.project_id as number, customerId: customer.customer_id as number, trial };
}
async function passTrial(a: Awaited<ReturnType<typeof actors>>, id: number) {
  const trial = await read(a.pm, `projects/${id}/trial`);
  expect(trial.can_record_result).toBe(false);
  expect(trial.can_record_failure).toBe(false);
  await write(a.pm, `projects/${id}/output-config`, {
    version: 0, table_url: identities.output_collection_project.table_url,
  }, 200, "PUT");
  const path = `trials/${trial.trial_id}/result`;
  const body = { version: trial.version, result: "SUCCESS" };
  await write(a.pm, path, body, 403);
  await write(a.pmo, path, body);
}
async function priceApi(a: Awaited<ReturnType<typeof actors>>, id: number) {
  await passTrial(a, id);
  const quote = await write(a.pmo, "quotations", { project_id: id, pricing_method: "计件", unit_price: "2.500000", submit: true, idempotency_key: randomUUID() });
  expect(quote.status).toBe("SUCCEEDED");
  await expect.poll(async () => (await read(a.pm, `projects/${id}/startup`)).project_status).toBe("OPERATING");
  return quote;
}
async function linksApi(pm: BrowserContext, id: number) {
  const state = await read(pm, `projects/${id}/startup`);
  expect(state.missing_conditions).not.toContain("MANAGEMENT");
  await write(pm, `projects/${id}/startup/links`, { kind: "MANAGEMENT", url: "https://example.com/synthetic-management", version: state.project_version, idempotency_key: randomUUID() });
}
async function managementTodos(pm: BrowserContext, id: number) {
  const work = await read(pm, "project-work-items?pending_startup=true&limit=100");
  return work.items.filter((item: { project_id: number; kind: string }) =>
    item.project_id === id && item.kind === "STARTUP_MANAGEMENT");
}
async function upload(context: BrowserContext, id: number) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const result = await context.request.post("/api/v1/integrations/files", { multipart: { project_id: String(id), purpose: "EVIDENCE", file: { name: "synthetic-evidence.png", mimeType: "image/png", buffer: png } }, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(result.status(), await result.text()).toBe(200);
  return (await result.json()).file_id;
}

for (const signing of [false, true]) {
  test(`ordinary review and PMO quote, independent startup links, signing=${signing}`, async ({ browser }, info) => {
    const a = await actors(browser);
    try {
      await grant(a.admin, "pmo", ["bypass_quotation_review"]);
      const item = await candidate(a, `R7启动-${signing}-${Date.now()}`, signing, undefined, true);
      await passTrial(a, item.id);
      const quotePage = await a.pmo.newPage();
      await quotePage.goto(`/quotations/${item.id}/edit`);
      await quotePage.getByLabel("计价方式", { exact: true }).click();
      await quotePage.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("计件", { exact: true }).click();
      await quotePage.getByLabel("单价", { exact: true }).fill("2.500000");
      const quote = await clickPost(quotePage, "quotations", "提交项目报价");
      expect(quote.status).toBe("SUCCEEDED");
      expect(quote.signing_file_id).toBeNull();
      const startup = `projects/${item.id}/startup`;
      await expect.poll(async () => (await read(a.pm, startup)).project_status).toBe("OPERATING");
      const started = await read(a.pm, startup);
      expect(started.missing_conditions).toEqual([]);
      expect(started.first_started_at).toBeTruthy();
      const todos = await managementTodos(a.pm, item.id);
      expect(todos).toHaveLength(1);
      expect(todos[0].target_url).toBe(`/projects/${item.id}/startup/MANAGEMENT`);
      const page = await a.pm.newPage();
      await page.goto(todos[0].target_url);
      await page.getByLabel("项目管理文档链接", { exact: true }).fill("https://example.com/synthetic-management");
      const saved = await clickPost(page, `${startup}/documents`, "保存资料");
      expect(saved.project_status).toBe("OPERATING");
      expect(saved.first_started_at).toBe(started.first_started_at);
      expect(saved.management_document_url).toBe("https://example.com/synthetic-management");
      expect(saved.links.OUTPUT).toEqual(started.links.OUTPUT);
      expect(await managementTodos(a.pm, item.id)).toHaveLength(0);
      await page.goto(`/projects/${item.id}`);
      if (signing) {
        await grant(a.admin, "pmo", ["manage_project_signing"]);
        expect((await read(a.pm, `projects/${item.id}/signing`)).state).toBe("PENDING");
        const signingPage = await a.pmo.newPage();
        await signingPage.goto(`/projects/${item.id}/signing`);
        await signingPage.getByRole("button", { name: "填写签单", exact: true }).click();
        const region = signingPage.getByRole("dialog");
        const at = region.getByLabel("确认时间（北京时间）", { exact: true });
        await at.fill("2026-10-20 10:30"); await at.press("Enter"); await at.press("Tab");
        await region.getByLabel("上传受控文件").setInputFiles({ name: "synthetic-signing.png", mimeType: "image/png", buffer: png });
        await expect(region.getByRole("button", { name: "synthetic-signing.png" })).toBeVisible();
        const savedSigning = signingPage.waitForResponse(response => response.request().method() === "PUT" && new URL(response.url()).pathname === `${base}projects/${item.id}/signing`);
        await region.getByRole("button", { name: "保存签单", exact: true }).click();
        expect((await savedSigning).status()).toBe(200);
        expect((await read(a.pm, `projects/${item.id}/signing`)).state).toBe("CONFIRMED");
      }
      expect((await read(a.pm, `projects/${item.id}`)).status).toBe("OPERATING");
      await page.reload(); await expect(page.getByRole("heading", { name: new RegExp("R7启动") })).toBeVisible();
      await page.screenshot({ path: info.outputPath("startup-desktop.png"), fullPage: true, animations: "disabled" });
      await page.setViewportSize({ width: 390, height: 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: info.outputPath("startup-mobile.png"), fullPage: true, animations: "disabled" });
    } finally { await a.close(); }
  });
}

test("PM child has no quotation fields, PMO child may omit price and assign PM", async ({ browser }, info) => {
  const a = await actors(browser);
  const otherPm = await session(browser, "pm2");
  try {
    await grant(a.admin, "pm1", ["create_subproject"], "self");
    await grant(a.admin, "pmo", ["create_subproject", "assign_application_pm", "edit_application", "submit_application", "view_application"]);
    // Parent selection permits an active trial project; quotation/startup are separate flows.
    const parent = await candidate(a, `R7主项目-${Date.now()}`);
    await grant(a.admin, "pm2", ["create_subproject"], "self");
    const foreignPreview = await otherPm.request.get(`${base}subprojects/parents/${parent.id}/inheritance`);
    expect(foreignPreview.status()).toBe(403);
    const choices = await read(otherPm, `subprojects/parent-options?search=${encodeURIComponent("R7主项目")}&offset=0&limit=100`);
    expect(choices.items.some((row: { id: number }) => row.id === parent.id)).toBe(false);
    const ownPreview = await read(a.pm, `subprojects/parents/${parent.id}/inheritance`);
    await write(otherPm, "subprojects/applications", { parent_id: parent.id, parent_version: ownPreview.parent_version, inheritance_token: ownPreview.inheritance_token, entry_source: "CREATE", entry_parent_id: null, initiation_entry: "PM", project_name: "不得创建的越权子项目", project_fields: {}, quotation: null, idempotency_key: randomUUID() }, 403);
    const pmPage = await a.pm.newPage(); await pmPage.goto(`/applications/subprojects/new/parent/${parent.id}`);
    await expect(pmPage.getByRole("button", { name: "发起立项申请", exact: true })).toBeVisible();
    await expect(pmPage.getByLabel("单价（CNY）", { exact: true })).toHaveCount(0);
    await pmPage.getByLabel("子项目名称", { exact: true }).fill("R7普通PM子项目");
    const submittedResponse = pmPage.waitForResponse(r => r.request().method() === "POST" && /\/subprojects\/applications\/\d+\/submit$/.test(new URL(r.url()).pathname));
    await pmPage.getByRole("button", { name: "发起立项申请", exact: true }).click();
    const response = await submittedResponse; expect(response.status(), await response.text()).toBe(200); const submitted = await response.json();
    const customer = await read(a.admin, `customers/${parent.customerId}`);
    await write(a.admin, `customers/${parent.customerId}`, { customer_name: customer.customer_name, version: customer.version, status: "INACTIVE" }, 422, "PATCH");
    const company = await ensureCustomerCompany(a.admin, parent.customerId, "停用验证主体有限公司", `SYNTH-${randomUUID().replace(/-/g, "").slice(0, 12).toUpperCase()}`);
    await write(a.admin, `customer-companies/${company.company_id}`, { version: company.version, status: "INACTIVE" }, 200, "PATCH");
    const companyChoices = await read(a.pmo, `customer-company-options?customer_id=${parent.customerId}`);
    expect(companyChoices.items.some((row: { company_id: number }) => row.company_id === company.company_id)).toBe(false);
    const approved = await write(a.pmo, `subprojects/applications/${submitted.id}/review`, { version: submitted.version, decision: "APPROVE", idempotency_key: randomUUID() });
    const approvedProject = await read(a.pm, `projects/${approved.project_id}`);
    expect(approvedProject.status).toBe("WAITING_QUOTE");
    expect(approvedProject.customer_id).toBe(parent.customerId);
    expect((await read(a.admin, `customer-companies?customer_id=${parent.customerId}`)).items.find((row: { company_id: number }) => row.company_id === company.company_id)?.status).toBe("INACTIVE");
    // Later new applications use another active customer; deactivation is irreversible.
    const activeParent = await candidate(a, `R7启用客户主项目-${Date.now()}`);
    const inherited = await read(a.pmo, `subprojects/parents/${activeParent.id}/inheritance`);
    const draft = await write(a.pmo, "subprojects/applications", { parent_id: activeParent.id, parent_version: inherited.parent_version, inheritance_token: inherited.inheritance_token, entry_source: "PROJECT_DETAIL", entry_parent_id: activeParent.id, initiation_entry: "PMO", pm_id: identities.pm2.person_id, project_name: "R7PMO无报价子项目", project_fields: {}, quotation: null, idempotency_key: randomUUID() });
    expect(draft.can_direct_initiate).toBe(true);
    const direct = await write(a.pmo, `subprojects/applications/${draft.id}/direct-initiate`, { version: draft.version, idempotency_key: randomUUID() });
    const assigned = await read(a.pmo, `projects/${direct.project_id}`);
    expect(assigned.status).toBe("WAITING_QUOTE"); expect(assigned.pm_id).toBe(identities.pm2.person_id);
    const priced = await write(a.pmo, "subprojects/applications", { parent_id: activeParent.id, parent_version: inherited.parent_version, inheritance_token: inherited.inheritance_token, entry_source: "PROJECT_DETAIL", entry_parent_id: activeParent.id, initiation_entry: "PMO", pm_id: identities.pm1.person_id, project_name: "R7PMO有效报价子项目", project_fields: {}, quotation: { currency: "CNY", pricing_method: "计件", unit_price: "3.000000" }, quotation_customer_id: activeParent.customerId, idempotency_key: randomUUID() });
    const pricedDirect = await write(a.pmo, `subprojects/applications/${priced.id}/direct-initiate`, { version: priced.version, idempotency_key: randomUUID() });
    expect((await read(a.pm, `projects/${pricedDirect.project_id}`)).status).toBe("WAITING_START");
    const pmoPage = await a.pmo.newPage(); await pmoPage.goto(`/applications/subprojects/new/parent/${activeParent.id}`);
    await expect(pmoPage.getByRole("button", { name: "确认立项", exact: true })).toBeVisible();
    await expect(pmoPage.getByLabel("单价（CNY）", { exact: true })).toBeVisible();
    await pmoPage.screenshot({ path: info.outputPath("pmo-child-optional-quotation.png"), fullPage: true, animations: "disabled" });
  } finally { await otherPm.close(); await a.close(); }
});

for (const external of [true, false]) {
  test(external ? "external trial failure ends immediately" : "internal trial failure waits for the review link", async ({ browser }) => {
    const a = await actors(browser);
    try {
      const item = await candidate(a, `R7失败复盘-${Date.now()}`);
      await write(a.pm, `projects/${item.id}/output-config`, {
        version: 0,
        table_url: identities.output_collection_project.table_url,
      }, 200, "PUT");
      const pmPage = await a.pm.newPage();
      await pmPage.goto(`/trials/${item.id}`);
      await expect(pmPage.getByRole("region", { name: "试标概况" })).toBeVisible();
      await expect(pmPage.getByRole("button", { name: /试标失败|试标成功/ })).toHaveCount(0);
      const page = await a.pmo.newPage();
      await page.goto(`/trials/${item.id}`);
      await page.getByRole("button", { name: "试标失败", exact: true }).click();
      await page.getByRole("combobox", { name: "试标失败原因" }).click();
      await page.locator(".ant-select-dropdown:visible").getByText(
        external ? "客户取消需求" : "质量未达标", { exact: true },
      ).click();
      if (external) {
        await page.getByLabel("佐证说明").fill("客户书面通知");
        await page.getByLabel("佐证链接").fill("https://example.com/notice");
      }
      const failed = await clickPost(page, `trials/${item.trial.trial_id}/result`, "登记失败");
      if (external) {
        expect(failed.status).toBe("FAILED");
        expect(failed.project_status).toBe("ENDED");
        await expect(page.getByText("试标失败已结束", { exact: true })).toBeVisible();
        const details = page.getByRole("region", { name: "试标资料" });
        await expect(details.getByText("客户取消需求", { exact: true })).toBeVisible();
        await expect(details.getByText("客户侧", { exact: true })).toBeVisible();
        await expect(details.getByText("客户书面通知", { exact: true })).toBeVisible();
        await expect(details.getByRole("link", { name: "查看佐证" })).toHaveAttribute("href", "https://example.com/notice");
        await expect(page.getByRole("button", { name: /确认外因|补证重提|撤回登记|补交复盘/ })).toHaveCount(0);
      } else {
        expect(failed.status).toBe("RETROSPECTIVE");
        expect(failed.can_complete_retrospective).toBe(false);
        await pmPage.reload();
        await pmPage.getByRole("button", { name: "补交复盘", exact: true }).click();
        const dialog = pmPage.getByRole("dialog");
        await dialog.getByLabel("复盘资料链接").fill("https://example.com/bad link");
        await dialog.getByRole("button", { name: "补交复盘", exact: true }).click();
        await expect(dialog.getByText("请输入有效的 HTTP(S) 链接")).toBeVisible();
        expect((await read(a.pm, `projects/${item.id}`)).status).toBe("RETROSPECTIVE");
        await dialog.getByLabel("复盘资料链接").fill("https://example.com/synthetic-retrospective");
        const response = pmPage.waitForResponse(r => r.request().method() === "POST"
          && new URL(r.url()).pathname === `${base}trials/${item.trial.trial_id}/retrospective/complete`);
        await dialog.getByRole("button", { name: "补交复盘", exact: true }).click();
        expect((await response).status()).toBe(200);
      }
      const project = await read(a.pm, `projects/${item.id}`);
      expect(project.status).toBe("ENDED");
      expect(project.ended_on).toBeTruthy();
    } finally { await a.close(); }
  });
}

test("manual closure during trial permits a supplemental quote and batch acceptance without restarting", async ({ browser }) => {
  const a = await actors(browser);
  try {
    await grant(a.admin, "pmo", ["close_project_manually"]);
    const name = `R7补充验收-${Date.now()}`;
    const { id } = await candidate(a, name);
    const page = await a.pmo.newPage();
    await page.goto(`/projects/${id}`);
    await page.getByRole("button", { name: "更多操作" }).click();
    await page.getByRole("menuitem", { name: "项目结束" }).click();
    await page.getByLabel("结束原因", { exact: true }).fill("客户仅接受已交付样本");
    const closed = await clickPost(page, `projects/${id}/manual-close`, "确认结束");
    await expect(page.getByRole("button", { name: "补充报价" })).toBeVisible();
    const payload = { project_id: id, amount: "100.00", tax_basis: "EXCLUSIVE", is_final: true,
      period_start: "2026-10-01", period_end: "2026-10-08", quantity_description: "1200.5",
      idempotency_key: randomUUID() };
    await write(a.pm, "acceptances", payload, 409);
    const context = await read(a.pmo, `projects/${id}/quotation-context`);
    await write(a.pmo, "quotations", { project_id: id, manual_closure_id: context.source.manual_closure_id,
      pricing_method: "计件", unit_price: "2.50", submit: true, idempotency_key: randomUUID() });
    const draft = await write(a.pm, "acceptances", { ...payload, evidence_file_id: await upload(a.pm, id) });
    await write(a.pm, `acceptances/${draft.acceptance_id}/submit`, { version: draft.version });
    await page.goto("/acceptances");
    await page.getByRole("searchbox", { name: "搜索验收" }).fill(name);
    await page.getByRole("searchbox", { name: "搜索验收" }).press("Enter");
    await page.getByRole("row").filter({ hasText: name }).getByRole("checkbox").check();
    await page.getByRole("button", { name: "批量通过", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "批量通过验收" });
    await expect(dialog.getByText(/数据量 1200.5/)).toBeVisible();
    await expect(dialog.getByText(/将结束/)).toHaveCount(0);
    const result = await clickPost(page, "acceptances/batch-approve", "确认通过（1）");
    expect(result.success_count).toBe(1);
    expect(result.closed_projects).toEqual([]);
    const current = await read(a.pmo, `projects/${id}`);
    expect(current.status).toBe("CLOSED");
    expect(current.manual_closure).toEqual(closed.closure);
    expect((await read(a.pm, `projects/${id}/trial`)).result).toBeFalsy();
  } finally { await a.close(); }
});

test("PMO groups two projects; final closes immediately and finance posts one exact invoice", async ({ browser }, info) => {
  const a = await actors(browser); let finance: BrowserContext | undefined;
  try {
    await grant(a.admin, "pmo", ["manage_billing_applications"]);
    await grant(a.admin, "financial_operator", [
      "view_project", "view_customers", "view_settlement_invoice", "create_settlement_invoice", "view_settlement_receivable", "view_settlement_receipt",
      ...(await financeCodes(a.admin, ["invoice", "receipt", "receivable", "customer"])),
    ]);
    finance = await session(browser, "financial_operator");
    const one = await candidate(a, `R7合并甲-${Date.now()}`); await priceApi(a, one.id); await linksApi(a.pm, one.id);
    const two = await candidate(a, `R7合并乙-${Date.now()}`, false, one.customerId); await priceApi(a, two.id); await linksApi(a.pm, two.id);
    const company = await ensureCustomerCompany(a.admin, one.customerId, "合票确认测试有限公司", "SYNTH-MERGED-TAX");
    const pending = await write(a.pm, "acceptances", { project_id: two.id, title: "仍待补充的阶段", delivery_scope: "一期", amount: "1.00", tax_basis: "EXCLUSIVE", idempotency_key: randomUUID() });
    const rows = [];
    for (const [item, amount, final] of [[one, "100.25", false], [two, "50.10", true]] as const) {
      const evidence = await upload(a.pm, item.id);
      const draft = await write(a.pm, "acceptances", { project_id: item.id, title: "合成验收", delivery_scope: "合成样本", amount, tax_basis: "EXCLUSIVE", is_final: final, period_start: "2026-10-01", period_end: "2026-10-08", quantity_description: "100", evidence_file_id: evidence, idempotency_key: randomUUID() });
      const submitted = await write(a.pm, `acceptances/${draft.acceptance_id}/submit`, { version: draft.version });
      rows.push(await write(a.pmo, `acceptances/${draft.acceptance_id}/review`, { version: submitted.version, approve: true, tax_basis: "EXCLUSIVE" }));
    }
    const closed = await read(a.pm, `projects/${two.id}`); expect(closed.status).toBe("CLOSED"); expect(closed.ended_on).not.toBeNull();
    expect((await read(a.pm, `projects/${one.id}`)).status).toBe("OPERATING");
    expect((await read(a.pm, `acceptances/${pending.acceptance_id}`)).status).toBe("DRAFT");
    const page = await a.pmo.newPage(); await page.goto("/billing-applications");
    await page.getByRole("searchbox", { name: "搜索待安排开票" }).fill("R7合并");
    await page.getByRole("searchbox", { name: "搜索待安排开票" }).press("Enter");
    for (const row of rows) await page.getByRole("row").filter({ hasText: row.acceptance_no }).getByRole("checkbox").check();
    await page.getByRole("button", { name: "预览开票申请", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "确认 PMO 开票申请" });
    await expect(dialog.getByText("合计 150.35 元 · 2 个验收批次", { exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath("group-approval.png"), fullPage: true, animations: "disabled" });
    const app = await clickPost(page, "billing-applications", "确认提交申请");
    expect(app.total_amount).toBe("150.35"); expect(app.members).toHaveLength(2);
    const receiptsBefore = await read(a.admin, "settlement/receipts");
    const financePage = await finance.newPage(); await financePage.setViewportSize({ width: 1440, height: 1000 }); await financePage.goto(`/finance/billing-applications/${app.id}`);
    await expect(financePage.getByRole("heading", { name: `开票申请 #${app.id}`, exact: true })).toBeVisible();
    await financePage.getByLabel("公司主体", { exact: true }).click();
    await financePage.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: company.short_name }).click();
    await clickPost(financePage, `finance/billing-applications/${app.id}/confirm-company`, "确认主体");
    await financePage.getByRole("button", { name: "登记发票", exact: true }).click();
    const invoice = financePage.getByRole("dialog");
    await invoice.getByLabel("发票号码", { exact: true }).fill(`SYNTH-R7-${app.id}`);
    const issued = invoice.getByLabel("开票日期", { exact: true });
    await issued.fill("2026-10-20"); await issued.press("Enter"); await issued.press("Tab");
    await invoice.getByLabel("上传受控文件").setInputFiles({ name: "invoice.png", mimeType: "image/png", buffer: png });
    await expect(invoice.getByRole("button", { name: "invoice.png" })).toBeVisible();
    await invoice.getByLabel("发票号码", { exact: true }).click();
    await expect(financePage.locator(".ant-picker-dropdown:visible")).toHaveCount(0);
    await financePage.screenshot({ path: info.outputPath("group-invoice.png"), fullPage: true, animations: "disabled" });
    const saved = await clickPost(financePage, "settlement/invoices/from-billing-application", "确认登记");
    expect(saved.project_id).toBeNull(); expect(saved.amount).toBe("150.35");
    expect(saved.allocations.map((row: { amount: string }) => row.amount).sort()).toEqual(["100.25", "50.10"]);
    expect(saved.allocations.every((row: { customer_full_name: string; taxpayer_id: string }) => row.customer_full_name === "合票确认测试有限公司" && row.taxpayer_id === "SYNTH-MERGED-TAX")).toBe(true);
    expect((await read(a.admin, "settlement/receipts")).count).toBe(receiptsBefore.count);
    const todos = await read(finance, "project-work-items?limit=100");
    expect(todos.items.some((row: { target_url: string; status: string }) => row.target_url === `/finance/billing-applications/${app.id}` && row.status === "DONE")).toBe(true);
    expect((await read(a.pm, `projects/${two.id}`)).status).toBe("CLOSED");
    await expect(financePage.getByRole("dialog")).toHaveCount(0);
    await expect(financePage.getByText("已开票", { exact: true }).first()).toBeVisible();
  } finally { await finance?.close(); await a.close(); }
});

test("single revision7 acceptance is confirmed with a real invoice and no receipt", async ({ browser }, info) => {
  const a = await actors(browser); let finance: BrowserContext | undefined;
  try {
    await grant(a.admin, "pmo", ["manage_billing_applications"]);
    await grant(a.admin, "financial_operator", [
      "view_project", "view_customers", "view_settlement_invoice", "create_settlement_invoice", "view_settlement_receipt",
      ...(await financeCodes(a.admin, ["invoice", "receipt", "customer"])),
    ]);
    finance = await session(browser, "financial_operator");
    const item = await candidate(a, `R7单条开票-${Date.now()}`);
    await priceApi(a, item.id); await linksApi(a.pm, item.id);
    const company = await ensureCustomerCompany(a.admin, item.customerId, "单条开票确认有限公司", `SYNTH-${randomUUID().replace(/-/g, "").slice(0, 12).toUpperCase()}`);
    const evidence = await upload(a.pm, item.id);
    const draft = await write(a.pm, "acceptances", { project_id: item.id, title: "单条验收", delivery_scope: "合成样本", amount: "100.00", tax_basis: "EXCLUSIVE", is_final: false, period_start: "2026-10-01", period_end: "2026-10-08", quantity_description: "100", evidence_file_id: evidence, idempotency_key: randomUUID() });
    const submitted = await write(a.pm, `acceptances/${draft.acceptance_id}/submit`, { version: draft.version });
    const reviewed = await write(a.pmo, `acceptances/${draft.acceptance_id}/review`, { version: submitted.version, approve: true, tax_basis: "EXCLUSIVE" });
    const app = await write(a.pmo, "billing-applications", { items: [{ acceptance_id: reviewed.acceptance_id, version: reviewed.version }], idempotency_key: randomUUID(), reason: "单条开票申请" });
    const before = await read(a.admin, `projects/${item.id}/settlement/receipts`);
    const todoBefore = await read(finance, "project-work-items?limit=100");
    expect(todoBefore.items.some((row: { target_url: string; status: string }) => row.target_url === `/finance/billing-applications/${app.id}` && row.status === "OPEN")).toBe(true);
    const page = await finance.newPage(); await page.goto("/todos");
    await page.getByRole("tab", { name: "待开票", exact: true }).click();
    await page.getByRole("row", { name: new RegExp(submitted.acceptance_no) }).click();
    await expect(page).toHaveURL(new RegExp(`/finance/billing-applications/${app.id}`));
    await page.getByLabel("公司主体", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: company.short_name }).click();
    await clickPost(page, `finance/billing-applications/${app.id}/confirm-company`, "确认主体");
    await page.getByRole("button", { name: "登记发票", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("发票号码", { exact: true }).fill(`SINGLE-${app.id}`);
    const issued = dialog.getByLabel("开票日期", { exact: true });
    await issued.fill("2026-10-20"); await issued.press("Enter"); await issued.press("Tab");
    await dialog.getByLabel("上传受控文件").setInputFiles({ name: "single-invoice.png", mimeType: "image/png", buffer: png });
    await expect(dialog.getByRole("button", { name: "single-invoice.png" })).toBeVisible();
    const saved = await clickPost(page, "settlement/invoices/from-billing-application", "确认登记");
    expect(saved.invoice_file_id).toBeTruthy(); expect(saved.amount).toBe("100.00");
    expect((await read(a.admin, `projects/${item.id}/settlement/receipts`)).count).toBe(before.count);
    expect((await read(a.admin, `projects/${item.id}/settlement-summary`)).invoice_status).toBe("COMPLETED");
    const todoAfter = await read(finance, "project-work-items?limit=100");
    expect(todoAfter.items.some((row: { target_url: string; status: string }) => row.target_url === `/finance/billing-applications/${app.id}` && row.status === "DONE")).toBe(true);
    await page.goto(`/invoices?invoice_tab=invoices&invoice_search=SINGLE-${app.id}`);
    const invoiceRow = page.getByRole("row").filter({ has: page.getByRole("cell", { name: `SINGLE-${app.id}`, exact: true }) });
    await invoiceRow.getByRole("cell", { name: `SINGLE-${app.id}`, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/invoices/${saved.id}\\?`));
    await expect(page.getByRole("heading", { name: `发票详情 · SINGLE-${app.id}`, exact: true })).toBeVisible();
    for (const name of ["项目与验收", "开票信息", "回款信息", "责任人"]) await expect(page.getByRole("tab", { name, exact: true })).toBeVisible();
    await page.getByRole("tab", { name: "开票信息", exact: true }).click();
    await expect(page.getByRole("button", { name: "single-invoice.png", exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: `发票详情 · SINGLE-${app.id}`, exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath("invoice-detail-page.png"), fullPage: true });
    await page.getByRole("button", { name: "返回发票列表", exact: true }).click();
    await expect(page).toHaveURL(/\/invoices\?/);
    await expect(page.getByRole("searchbox", { name: "搜索台账", exact: true })).toHaveValue(`SINGLE-${app.id}`);
    await expect(page.getByRole("tab", { name: "发票", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("cell", { name: `SINGLE-${app.id}`, exact: true })).toBeVisible();
    expect((await read(a.admin, `projects/${item.id}/settlement/receipts`)).count).toBe(before.count);

  } finally { await finance?.close(); await a.close(); }
});



test("withdrawal releases requirement and permits a fresh claim", async ({ browser }) => {
  const a = await actors(browser);
  try {
    const title = `撤回释放-${Date.now()}`;
    const customer = await write(a.admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `${title}客户` });
    const requirement = await write(a.pmo, "requirements", { name: title, customer_id: customer.customer_id, business_type: "文本" });
    const available = await write(a.pmo, `requirements/${requirement.id}/submit`, { version: requirement.version });
    const draft = await write(a.pm, `requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: randomUUID() });
    expect(draft.flow_revision).toBe(7);
    await write(a.pm, `applications/${draft.id}/submit`, { version: draft.version });
    const page = await a.pm.newPage();
    await page.goto(`/applications/${draft.id}`);
    await page.getByRole("button", { name: "撤回申请", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "撤回申请", exact: true });
    await expect(dialog).toContainText("来源需求恢复为可承接");
    await dialog.getByRole("textbox", { name: "撤回原因", exact: true }).fill("取消此次承接");
    const withdrawn = await clickPost(page, `applications/${draft.id}/withdraw`, "确认撤回");
    expect(withdrawn.status).toBe("WITHDRAWN");
    expect(withdrawn.can_submit).toBe(false);
    const released = await read(a.pm, `requirements/${requirement.id}`);
    expect(released.status).toBe("AVAILABLE");
    expect(released.claim).toBeNull();
    await page.goto(`/requirements/${requirement.id}`);
    const reclaimed = await clickPost(page, `requirements/${requirement.id}/claim`, "发起立项申请");
    expect(reclaimed.id).not.toBe(draft.id);
    expect((await read(a.pm, `requirements/${requirement.id}`)).status).toBe("CLAIMING");
  } finally { await a.close(); }
});
