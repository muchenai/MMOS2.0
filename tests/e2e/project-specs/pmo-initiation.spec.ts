import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
test.use({ actionTimeout: 15_000 });
async function write(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post(path, { data, headers: {
    "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`,
  } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}
async function choosePm(page: Page) {
  await page.getByRole("combobox", { name: "项目 PM", exact: true }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: "合成子项目PM" }).click();
}

for (const entry of ["applications", "requirements-list", "requirements-detail", "shared-claim"] as const) {
test(`PMO establishes projects without review from ${entry}`, async ({ browser }, info) => {
  test.setTimeout(180_000);
  const admin = await browser.newContext({ storageState: identities.permission_admin.storage });
  const actor = await browser.newContext({ storageState: identities.pmo.storage });
  for (const context of [admin, actor]) {
    await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
    expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  }
  const granted: Record<string, unknown>[] = [];
  try {
    for (const code of ["assign_application_pm", "create_subproject", "view_application", "edit_application", "claim_requirement", "bypass_quotation_review"]) {
      const change = { kind: "exception", person_id: identities.pmo.person_id, effect: "allow", reason: "合成PMO独立立项测试", scopes: [{ permission_code: `annotation.${code}`, scope: code === "claim_requirement" ? "self" : "all" }] };
      const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
      const saved = await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
      granted.push({ ...change, id: saved.id });
    }
    const capabilities = await (await actor.request.get(`${base}capabilities`)).json();
    expect(capabilities.operations["annotation.assign_application_pm"]).toBe(true);
    const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `合成PMO指定客户-${entry}` });
    const requirementName = `合成PMO指定需求-${entry}`;
    const requirement = await write(actor, `${base}requirements`, { name: requirementName, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件", resource_start_date: "2026-10-19" });
    const available = await write(actor, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
    expect(available.status).toBe("AVAILABLE");
    const page = await actor.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    if (entry === "shared-claim") {
      const draft = await write(actor, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `shared-${requirement.id}` });
      expect(draft.initiation_entry).toBe("PM");
      await page.goto(`/applications/${draft.id}`);
    } else {
    await page.goto(entry === "applications" ? "/applications" : entry === "requirements-list" ? "/requirements/available" : `/requirements/${requirement.id}`);
    if (entry === "requirements-list") {
      await page.getByRole("searchbox", { name: "搜索需求", exact: true }).fill(requirementName);
      await page.getByRole("searchbox", { name: "搜索需求", exact: true }).press("Enter");
      await page.getByRole("row", { name: new RegExp(requirementName) }).getByRole("button", { name: "发起立项申请", exact: true }).click();
    } else {
      await page.getByRole("button", { name: entry === "applications" ? "发起项目立项申请" : "发起立项申请", exact: true }).click();
    }
    if (entry === "applications") await page.getByRole("menuitem", { name: "主项目立项", exact: true }).click();
    await choosePm(page);
    const picker = page.getByRole("dialog", { name: "发起立项申请", exact: true });
    if (entry === "applications") {
      await picker.getByRole("searchbox", { name: "搜索 PMO 可用需求" }).fill(requirementName);
      await picker.getByRole("searchbox", { name: "搜索 PMO 可用需求" }).press("Enter");
      await picker.getByRole("radio", { name: /选择需求 合成PMO指定需求/ }).check();
    } else {
      await expect(picker.getByText(requirementName, { exact: true })).toBeVisible();
      await expect(picker.getByRole("searchbox")).toHaveCount(0);
    }
    await picker.getByRole("button", { name: "创建草稿并填写", exact: true }).click();
    }
    await expect(page).toHaveURL(/\/applications\/\d+$/);
    const id = new URL(page.url()).pathname.split("/").at(-1);
    await expect(page.getByRole("button", { name: "提交审核", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "确认立项", exact: true })).toBeVisible();
    await expect(page.getByLabel("主项目名称", { exact: true })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath("pmo-ordinary-draft.png"), fullPage: true, animations: "disabled" });
    await page.getByRole("button", { name: "确认立项", exact: true }).click();
    const directInitiated = page.waitForResponse(response => response.request().method() === "POST"
      && new URL(response.url()).pathname === `${base}applications/${id}/direct-initiate`);
    await page.getByRole("tooltip").getByRole("button", { name: "确认立项", exact: true }).click();
    expect((await directInitiated).status()).toBe(200);
    await expect.poll(async () => (await (await actor.request.get(`${base}applications/${id}`)).json()).status, { timeout: 15_000 }).toBe("APPROVED");
    const ordinary = await (await actor.request.get(`${base}applications/${id}`)).json();
    expect(ordinary.snapshot).not.toHaveProperty("main_project_name");
    expect(ordinary.parent_name).toBeNull();
    expect(ordinary.responsible_pm_id).toBe(entry === "shared-claim" ? identities.pmo.person_id : identities.subproject_pm.person_id);
    expect(ordinary.initiator_id).toBe(identities.pmo.user_id);
    expect(ordinary.initiation_method).toBe("DIRECT");
    expect(ordinary.todo_id).toBeNull();
    expect(ordinary.review_history).toEqual([]);

    if (entry !== "applications") {
      expect(errors).toEqual([]);
      return;
    }

    await page.goto("/applications/subprojects/new");
    const parent = identities.subproject_parents.other;
    const parentSelector = page.locator(".subproject-form").getByRole("combobox").first();
    await parentSelector.click();
    await parentSelector.fill(parent.code);
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: parent.code }).click();
    await page.getByLabel("子项目名称", { exact: true }).fill("合成PMO指定子项目");
    await choosePm(page);
    await page.getByLabel("计价方式", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("计件", { exact: true }).click();
    await page.getByRole("textbox", { name: "单价（CNY）", exact: true }).fill("1.234567");
    await expect(page.getByRole("button", { name: "保存草稿", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "保存并继续", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "提交立项及报价", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "提交审核", exact: true })).toHaveCount(0);
    await page.mouse.move(0, 0);
    await page.screenshot({ path: info.outputPath("pmo-child-ready.png"), fullPage: true, animations: "disabled" });
    const childResponse = page.waitForResponse(response => response.request().method() === "POST"
      && new RegExp(`^${base}subprojects/applications/\\d+/direct-initiate$`).test(new URL(response.url()).pathname));
    await page.getByRole("button", { name: "提交立项及报价", exact: true }).click();
    const childCompleted = await childResponse;
    expect(childCompleted.status()).toBe(200);
    const child = await childCompleted.json();
    expect(child.status).toBe("APPROVED");
    await expect(page).toHaveURL(new RegExp(`/projects/${child.project_id}$`));
    expect(child.responsible_pm_id).toBe(identities.subproject_pm.person_id);
    expect(child.initiation_method).toBe("DIRECT");
    expect(child.project_status).toBe("OPERATING");
    expect(child.confirmed_quote_id).toBeTruthy();
    expect(child.todo_id).toBeNull();
    expect(child.review_history).toEqual([]);
    await page.goto(`/applications/${child.id}`);
    await expect(page.getByLabel("子项目名称", { exact: true })).toBeDisabled();
    await page.mouse.move(0, 0);
    await page.screenshot({ path: info.outputPath("pmo-child-established.png"), fullPage: true, animations: "disabled" });

    await page.goto(`/projects/${parent.id}`);
    await page.getByRole("button", { name: "更多操作", exact: true }).click();
    await page.getByRole("menuitem", { name: "发起子项目立项", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/applications/subprojects/new/parent/${parent.id}$`));
    await expect(page.getByRole("textbox", { name: "固定主项目", exact: true })).toBeDisabled();
    await expect(page.getByRole("combobox", { name: "项目 PM", exact: true })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "子项目 PM", exact: true })).toHaveCount(0);
    await page.getByLabel("子项目名称", { exact: true }).fill("合成PMO详情入口子项目");
    await choosePm(page);
    await page.getByLabel("计价方式", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").getByText("计件", { exact: true }).click();
    await page.getByRole("textbox", { name: "单价（CNY）", exact: true }).fill("2.5");
    await expect(page.getByRole("button", { name: "保存草稿", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "提交审核", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "提交立项及报价", exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath("pmo-fixed-parent-child-ready.png"), fullPage: true, animations: "disabled" });
    const fixedChildResponse = page.waitForResponse(response => response.request().method() === "POST"
      && new RegExp(`^${base}subprojects/applications/\\d+/direct-initiate$`).test(new URL(response.url()).pathname));
    await page.getByRole("button", { name: "提交立项及报价", exact: true }).click();
    const fixedChildCompleted = await fixedChildResponse;
    expect(fixedChildCompleted.status()).toBe(200);
    const fixedChild = await fixedChildCompleted.json();
    expect(fixedChild.status).toBe("APPROVED");
    await expect(page).toHaveURL(new RegExp(`/projects/${fixedChild.project_id}$`));
    expect(fixedChild.responsible_pm_id).toBe(identities.subproject_pm.person_id);
    expect(fixedChild.parent_id).toBe(parent.id);
    expect(fixedChild.todo_id).toBeNull();
    expect(fixedChild.initiation_method).toBe("DIRECT");
    expect(errors).toEqual([]);
  } finally {
    try {
      for (const exception of granted) {
        const revoke = { ...exception, is_active: false, reason: "结束合成PMO独立立项测试，撤回临时例外" };
        const preview = await write(admin, "/api/v1/iam/authorization/preview", revoke);
        await write(admin, "/api/v1/iam/authorization/save", { ...revoke, preview_token: preview.preview_token });
      }
    } finally {
      await actor.close(); await admin.close();
    }
  }
});
}
