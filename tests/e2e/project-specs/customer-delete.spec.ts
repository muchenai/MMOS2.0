import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}
async function write(context: BrowserContext, path: string, data?: unknown, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  return context.request.fetch(`${base}${path}`, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
}

test("customer ledger opens editable details and retains full name, tax ID and payment terms", async ({ browser }, testInfo) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const pm = await session(browser, "pm1");
  try {
    const response = await write(admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "合成台账客户" });
    expect(response.status()).toBe(200);
    const customer = await response.json();
    const path = `/finance/customers/${customer.customer_id}`;
    expect((await pm.request.get(`${base}customers/${customer.customer_id}`)).status()).toBe(403);
    const page = await admin.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/finance/customers");
    await page.getByRole("link", { name: "合成台账客户", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`${path}(?:\\?|$)`));
    await expect(page.getByText("无需签单", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "编辑客户信息", exact: true }).click();
    await expect(page.getByLabel("客户全称", { exact: true })).toHaveCount(0);
    await expect(page.getByLabel("纳税人识别号", { exact: true })).toHaveCount(0);
    await expect(page.getByLabel("账期（天）", { exact: true })).toHaveCount(0);
    await page.getByLabel("是否需要签单", { exact: true }).check();
    const saved = page.waitForResponse(res => res.request().method() === "PATCH" && res.url().endsWith(`${base}customers/${customer.customer_id}`));
    await page.getByRole("button", { name: "保存客户信息", exact: true }).click();
    expect((await saved).status()).toBe(200);
    await expect(page.getByText("需要签单", { exact: true })).toBeVisible();
    await page.getByRole("tab", { name: "公司主体", exact: true }).click();
    await page.getByRole("button", { name: "新增公司主体", exact: true }).click();
    const createDialog = page.getByRole("dialog", { name: "新增公司主体", exact: true });
    await createDialog.getByLabel("主体简称", { exact: true }).fill("合成台账主体");
    await createDialog.getByLabel("公司全称", { exact: true }).fill("合成台账客户全称有限公司");
    await createDialog.getByLabel("纳税人识别号", { exact: true }).fill("SYNTHETIC-TAX-001");
    await createDialog.getByLabel("账期（天）", { exact: true }).fill("30");
    const companyCreated = page.waitForResponse(res => res.request().method() === "POST" && new URL(res.url()).pathname === `${base}customer-companies`);
    await createDialog.getByRole("button", { name: "保存主体", exact: true }).click();
    expect((await companyCreated).status()).toBe(200);
    await expect(createDialog).toHaveCount(0);
    await page.reload();
    await page.getByRole("tab", { name: "公司主体", exact: true }).click();
    const companyRow = page.getByRole("row", { name: /合成台账客户全称有限公司/ });
    await companyRow.getByRole("button", { name: "详情", exact: true }).click();
    const detailDialog = page.getByRole("dialog", { name: "公司主体详情", exact: true });
    await expect(detailDialog.getByText("合成台账客户全称有限公司", { exact: true })).toBeVisible();
    await expect(detailDialog.getByText("SYNTHETIC-TAX-001", { exact: true })).toBeVisible();
    await expect(detailDialog.getByText("30 天", { exact: true })).toBeVisible();
    await detailDialog.getByRole("button", { name: "关闭" }).click();
    await companyRow.getByRole("button", { name: "编辑", exact: true }).click();
    const editDialog = page.getByRole("dialog", { name: "编辑公司主体", exact: true });
    await editDialog.getByLabel("账期（天）", { exact: true }).fill("0");
    await editDialog.getByRole("button", { name: "保存主体", exact: true }).click();
    await expect(editDialog).toHaveCount(0);
    await companyRow.getByRole("button", { name: "详情", exact: true }).click();
    await expect(detailDialog.getByText("0 天", { exact: true })).toBeVisible();
    await detailDialog.getByRole("button", { name: "关闭" }).click();
    await companyRow.getByRole("button", { name: "编辑", exact: true }).click();
    await editDialog.getByLabel("账期（天）", { exact: true }).fill("");
    await editDialog.getByRole("button", { name: "保存主体", exact: true }).click();
    await expect(editDialog).toHaveCount(0);
    const actual = await (await admin.request.get(`${base}customers/${customer.customer_id}`)).json();
    expect(actual.customer_code).toBe(customer.customer_code);
    expect(actual.project_prefix).toBe(customer.project_prefix);
    expect(actual.customer_name).toBe("合成台账客户");
    expect(actual.requires_quotation_signing).toBe(true);
    const companies = await (await admin.request.get(`${base}customer-companies?customer_id=${customer.customer_id}`)).json();
    expect(companies.items).toEqual(expect.arrayContaining([expect.objectContaining({ full_name: "合成台账客户全称有限公司", taxpayer_id: "SYNTHETIC-TAX-001", payment_terms_days: null })]));
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("button", { name: "编辑客户信息", exact: true }).click();
    await expect(page.getByLabel("客户名称", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("customer-detail-mobile.png"), fullPage: true, animations: "disabled" });
    await page.getByRole("button", { name: "取消编辑", exact: true }).click();
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: testInfo.outputPath("customer-detail-desktop.png"), fullPage: true, animations: "disabled" });
    await page.locator(".erp-breadcrumbs").getByRole("link", { name: "客户管理", exact: true }).click();
    await expect(page).toHaveURL(/\/finance\/customers$/);
    await page.getByRole("searchbox", { name: "搜索客户", exact: true }).fill("合成台账客户");
    await page.getByRole("searchbox", { name: "搜索客户", exact: true }).press("Enter");
    await expect(page.getByRole("link", { name: "合成台账客户", exact: true })).toBeVisible();
    expect(errors).toEqual([]);
  } finally { await admin.close(); await pm.close(); }
});

test("customer management deletes only unused customers after confirmation", async ({ browser }) => {
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const marker = `合成客户删除-${Date.now()}`;
    const created = await write(admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `${marker}未使用` });
    expect(created.status()).toBe(200);
    const unused = await created.json();
    const linkedResponse = await write(admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `${marker}已引用` });
    expect(linkedResponse.status()).toBe(200);
    const linked = await linkedResponse.json();
    const requirement = await write(pmo, "requirements", { name: `${marker}需求`, customer_id: linked.customer_id, business_type: "文本" });
    expect(requirement.status()).toBe(200);
    expect((await write(pm, `customers/${unused.customer_id}`, { version: unused.version }, "DELETE")).status()).toBe(403);

    const page = await admin.newPage();
    await page.goto("/finance/customers");
    await page.getByRole("searchbox", { name: "搜索客户" }).fill(marker);
    await page.getByRole("searchbox", { name: "搜索客户" }).press("Enter");
    await page.getByRole("row").filter({ hasText: unused.customer_name }).getByRole("button", { name: "管理客户" }).click();
    const dialog = page.locator(".ant-modal").filter({ has: page.locator(".ant-modal-title").filter({ hasText: /^管理客户$/ }) });
    await dialog.getByRole("button", { name: "删除客户", exact: true }).click();
    await page.getByRole("button", { name: "取消删除", exact: true }).click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "删除客户", exact: true }).click();
    const deletion = page.waitForResponse(response => response.request().method() === "DELETE" && new URL(response.url()).pathname === `${base}customers/${unused.customer_id}`);
    await page.getByRole("button", { name: "确认删除", exact: true }).click();
    expect((await deletion).status()).toBe(200);
    await expect(dialog).toHaveCount(0);
    await expect(page.getByRole("cell", { name: unused.customer_name, exact: true })).toHaveCount(0);
    const replayed = await write(admin, `customers/${unused.customer_id}`, { version: unused.version }, "DELETE");
    expect(replayed.status()).toBe(200);
    expect(await replayed.json()).toMatchObject({ customer_id: unused.customer_id, deleted: true });
    expect((await admin.request.get(`${base}customers/${unused.customer_id}`)).status()).toBe(404);

    await page.getByRole("row").filter({ hasText: linked.customer_name }).getByRole("button", { name: "管理客户" }).click();
    await dialog.getByRole("button", { name: "删除客户", exact: true }).click();
    const blocked = page.waitForResponse(response => response.request().method() === "DELETE" && new URL(response.url()).pathname === `${base}customers/${linked.customer_id}`);
    await page.getByRole("button", { name: "确认删除", exact: true }).click();
    expect((await blocked).status()).toBe(409);
    await expect(dialog).toBeVisible();
    await expect(page.getByRole("dialog", { name: "确认删除客户", exact: true }).getByRole("alert").filter({ hasText: "不能删除" })).toBeVisible();
    expect((await admin.request.get(`${base}customers?search=${encodeURIComponent(marker)}`)).status()).toBe(200);
  } finally { await admin.close(); await pmo.close(); await pm.close(); }
});

test("contact visit cards show full details and refresh the latest visit after saving", async ({ browser }, testInfo) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  try {
    const created = await write(admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "合成拜访客户" });
    expect(created.status()).toBe(200);
    const customer = await created.json();
    const companyResponse = await write(admin, "customer-companies", { customer_id: customer.customer_id, short_name: "合成拜访主体", full_name: "合成拜访客户主体有限公司", taxpayer_id: `VISIT${randomUUID().replace(/-/g, "").slice(0, 8).toUpperCase()}` });
    expect(companyResponse.status()).toBe(200);
    const company = await companyResponse.json();
    const contactResponse = await write(admin, "customer-contacts", { company_id: company.company_id, name: "合成客户联系人", idempotency_key: `contact-${Date.now()}` });
    expect(contactResponse.status()).toBe(200);
    const contact = await contactResponse.json();
    const initial = await write(admin, `customer-contacts/${contact.id}/visits`, {
      visit_date: "2026-10-23", content: "沟通交付安排", next_visit_ddl: "下周三前", open_issues: "待补充验收材料", remarks: "首次沟通记录", idempotency_key: `visit-${Date.now()}`,
    });
    expect(initial.status()).toBe(200);
    const page = await admin.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`/finance/customers/${customer.customer_id}`);
    await page.getByRole("tab", { name: "客户联系人", exact: true }).click();
    await expect(page.getByRole("columnheader", { name: "承担的项目角色" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "2026-10-23", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "详情", exact: true }).click();
    await page.getByRole("tab", { name: "拜访记录", exact: true }).click();
    const card = page.locator(".customer-visit-card");
    await expect(card.getByText("下周三前", { exact: true })).toBeVisible();
    await expect(card.getByText("待补充验收材料", { exact: true })).toBeVisible();
    await expect(card.getByText("首次沟通记录", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "新增拜访", exact: true }).click();
    const editor = page.getByRole("dialog", { name: "新增拜访", exact: true });
    await editor.getByLabel("实际拜访日期", { exact: true }).fill("2026-10-30");
    await editor.getByLabel("拜访内容", { exact: true }).fill("回顾本周交付，记录质量关注点。\n后续持续跟进。");
    await editor.getByLabel("下次拜访计划", { exact: true }).fill("11月上旬再沟通");
    await editor.getByRole("button", { name: "保存拜访", exact: true }).click();
    await expect(editor).not.toBeVisible();
    await expect(page.getByText("最近拜访日期 2026-10-30", { exact: true })).toBeVisible();
    await expect(card).toHaveCount(2);
    await expect(card.first().getByText("2026-10-30", { exact: true })).toBeVisible();
    await card.first().getByRole("button", { name: "更正记录", exact: true }).click();
    const correction = page.getByRole("dialog", { name: "编辑拜访", exact: true });
    await correction.getByLabel("拜访备注", { exact: true }).fill("补充沟通结论");
    await correction.getByRole("button", { name: "保存拜访", exact: true }).click();
    await expect(correction).not.toBeVisible();
    await expect(card.first().getByText("补充沟通结论", { exact: true })).toBeVisible();
    await card.first().getByRole("button", { name: "修改历史", exact: true }).click();
    const history = page.getByRole("dialog", { name: "拜访修改历史", exact: true });
    await expect(history.getByText("补充沟通结论", { exact: true })).toBeVisible();
    await history.getByRole("button", { name: "关闭", exact: true }).click();
    await page.screenshot({ path: testInfo.outputPath("customer-visits-desktop.png"), fullPage: true, animations: "disabled" });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("customer-visits-mobile.png"), fullPage: true, animations: "disabled" });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole("dialog", { name: "合成客户联系人", exact: true }).getByRole("button", { name: "关闭", exact: true }).click();
    await expect(page.getByRole("cell", { name: "2026-10-30", exact: true })).toBeVisible();
    expect(errors).toEqual([]);
  } finally { await admin.close(); }
});
