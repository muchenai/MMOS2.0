import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
test.use({ actionTimeout: 15_000 });
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post(path, { data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

test("customer selection can be cleared, validated and changed in requirement and application forms", async ({ browser }, testInfo) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const first = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "清除验证客户甲" });
    const second = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "清除验证客户乙" });
    const page = await pmo.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    const customerField = page.locator(".ant-form-item").filter({ has: page.getByLabel("客户", { exact: true }) });
    const choose = async (name: string) => {
      await page.getByLabel("客户", { exact: true }).click();
      await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: name }).click();
    };
    const clear = async () => {
      await customerField.hover();
      await customerField.locator(".ant-select-clear").click();
      await expect(customerField.locator(".ant-select-selection-item")).toHaveCount(0);
    };
    await page.goto("/requirements/new");
    await page.getByLabel("需求名称", { exact: true }).fill("客户清除回归需求");
    await page.getByLabel("业务类型", { exact: true }).fill("文本");
    await choose("清除验证客户甲");
    await clear();
    await page.getByRole("button", { name: "创建需求", exact: true }).click();
    await expect(page.locator(".ant-form-item-explain-error").filter({ hasText: "请选择客户" })).toBeVisible();
    await expect(page).toHaveURL(/\/requirements\/new$/);
    await choose("清除验证客户乙");
    const created = page.waitForResponse(response => response.request().method() === "POST" && response.url().endsWith(`${base}requirements`));
    await page.getByRole("button", { name: "创建需求", exact: true }).click();
    const createdResponse = await created;
    expect(createdResponse.status()).toBe(200);
    const requirement = await createdResponse.json();
    expect(requirement.customer_id).toBe(second.customer_id);
    const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
    const application = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `customer-clear-${requirement.id}` });
    await page.close();
    const applicationPage = await pm.newPage();
    applicationPage.on("pageerror", error => errors.push(error.message));
    await applicationPage.goto(`/applications/${application.id}`);
    const field = applicationPage.locator(".ant-form-item").filter({ has: applicationPage.getByLabel("客户", { exact: true }) });
    await expect(field).toContainText("清除验证客户乙");
    await field.hover();
    await field.locator(".ant-select-clear").click();
    await expect(field.locator(".ant-select-selection-item")).toHaveCount(0);
    await applicationPage.getByRole("button", { name: "提交审核", exact: true }).click();
    await expect(applicationPage.locator(".ant-form-item-explain-error").filter({ hasText: "请选择客户" })).toBeVisible();
    await applicationPage.getByLabel("客户", { exact: true }).click();
    await applicationPage.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: "清除验证客户甲" }).click();
    const saved = applicationPage.waitForResponse(response => response.request().method() === "PATCH" && response.url().endsWith(`${base}applications/${application.id}`));
    await applicationPage.getByRole("button", { name: "保存草稿", exact: true }).click();
    expect((await saved).status()).toBe(200);
    await applicationPage.reload();
    await expect(field).toContainText("清除验证客户甲");
    const updated = await (await pm.request.get(`${base}applications/${application.id}`)).json();
    expect(updated.status).toBe("EDITING");
    expect(updated.snapshot.customer_id).toBe(first.customer_id);
    expect((await (await pmo.request.get(`${base}requirements/${requirement.id}`)).json()).customer_id).toBe(second.customer_id);
    await applicationPage.screenshot({ path: testInfo.outputPath("customer-clear-reselected.png"), animations: "disabled" });
    expect(errors).toEqual([]);
  } finally {
    await admin.close(); await pmo.close(); await pm.close();
  }
});

// PMO uses the separate assigned-PM path covered by pmo-initiation.spec.ts.
for (const role of ["pm1"]) test(`application entry selects a requirement and requires complete fields for ${role}`, async ({ browser }, testInfo) => {
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const actor = await session(browser, role);
  try {
    const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `入口验证客户-${role}` });
    const draft = await write(pmo, `${base}requirements`, { name: `入口验证需求-${role}`, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
    const available = await write(pmo, `${base}requirements/${draft.id}/submit`, { version: draft.version });
    const page = await actor.newPage();
    await page.goto("/applications");
    await page.getByRole("button", { name: "发起项目立项申请", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "选择需求", exact: true });
    const next = dialog.getByRole("button", { name: "下一步，填写申请", exact: true });
    await expect(next).toBeDisabled();
    await dialog.getByRole("searchbox", { name: "搜索可申请需求" }).fill(available.requirement_code);
    await dialog.getByRole("searchbox", { name: "搜索可申请需求" }).press("Enter");
    await dialog.getByRole("radio", { name: `选择需求 ${draft.name}`, exact: true }).check();
    await expect(next).toBeEnabled();
    await page.screenshot({ path: testInfo.outputPath("requirement-picker-desktop.png"), animations: "disabled" });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(next).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("requirement-picker-mobile.png"), animations: "disabled" });
    await dialog.getByRole("button", { name: /取\s*消/ }).click();
    expect((await (await actor.request.get(`${base}requirements/${draft.id}`)).json()).status).toBe("AVAILABLE");
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole("button", { name: "发起项目立项申请", exact: true }).click();
    await dialog.getByRole("radio", { name: `选择需求 ${draft.name}`, exact: true }).check();
    await next.click();
    await expect(page).toHaveURL(/\/applications\/\d+$/);
    const id = new URL(page.url()).pathname.split("/").at(-1);
    const clickSubmit = async () => {
      if (role === "pm1") await page.getByRole("button", { name: "提交审核", exact: true }).click();
      else {
        await page.getByRole("button", { name: "确认立项", exact: true }).click();
        await page.getByRole("tooltip").getByRole("button", { name: "确认立项", exact: true }).click();
      }
    };
    await expect(page.getByLabel("项目名称", { exact: true })).toHaveValue(draft.name);
    await expect(page.getByLabel("主项目名称", { exact: true })).toHaveCount(0);
    const granular = process.env.PROJECT_E2E_MODE === "GRANULAR";
    const startDate = page.getByLabel("起始日期", { exact: true });
    const initial = await (await actor.request.get(`${base}applications/${id}`)).json();
    expect(initial.snapshot.start_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    await expect(startDate).toHaveValue(initial.snapshot.start_date);
    await page.locator(".application-start-date").hover();
    await page.locator(".application-start-date .ant-picker-clear").click();
    await expect(startDate).toHaveValue("");
    await clickSubmit();
    await expect(page.getByText("请选择起始日期", { exact: true })).toBeVisible();
    let application = await (await actor.request.get(`${base}applications/${id}`)).json();
    expect(application.status).toBe("EDITING");
    expect(application.project_id).toBeNull();
    expect((await (await actor.request.get(`${base}requirements/${draft.id}`)).json()).status).toBe("CLAIMING");
    await startDate.fill("2026-10-13");
    await startDate.press("Enter");
    await expect(startDate).toHaveValue("2026-10-13");
    // Click the field's left padding, not the calendar icon or text input.
    const picker = page.locator(".application-start-date");
    await picker.click({ position: { x: 4, y: 17 } });
    const calendar = page.locator(".ant-picker-dropdown:visible");
    await expect(calendar).toBeVisible();
    await expect(calendar.getByText("今天", { exact: true })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("application-start-date-desktop.png"), animations: "disabled" });
    await startDate.press("Escape");
    await expect(calendar).toHaveCount(0);
    await page.setViewportSize({ width: 375, height: 844 });
    await startDate.scrollIntoViewIfNeeded();
    await picker.click({ position: { x: 4, y: 17 } });
    await expect(calendar).toBeVisible();
    await expect.poll(async () => {
      const bounds = await calendar.boundingBox();
      return bounds ? Math.ceil(bounds.x + bounds.width) : Number.POSITIVE_INFINITY;
    }).toBeLessThanOrEqual(375);
    const popupBounds = await calendar.boundingBox();
    expect(popupBounds).not.toBeNull();
    expect(popupBounds!.x).toBeGreaterThanOrEqual(0);
    expect(popupBounds!.x + popupBounds!.width).toBeLessThanOrEqual(375);
    expect(popupBounds!.y).toBeGreaterThanOrEqual(0);
    expect(popupBounds!.y + popupBounds!.height).toBeLessThanOrEqual(844);
    await page.screenshot({ path: testInfo.outputPath("application-start-date-mobile.png"), animations: "disabled" });
    await calendar.locator('[title="2026-10-13"]').click();
    await expect(startDate).toHaveValue("2026-10-13");
    await page.setViewportSize({ width: 1440, height: 1000 });
    if (granular && await page.getByRole("button", { name: "保存并继续", exact: true }).count()) {
      await page.getByRole("button", { name: "保存并继续", exact: true }).click();
      await expect(page.getByRole("button", { name: role === "pm1" ? "提交审核" : "确认立项", exact: true })).toBeVisible();
    }
    const submitted = page.waitForResponse(response => response.request().method() === "POST" && response.url().endsWith(`/applications/${id}/${role === "pm1" ? "submit" : "direct-initiate"}`));
    await clickSubmit();
    expect((await submitted).status()).toBe(200);
    application = await (await actor.request.get(`${base}applications/${id}`)).json();
    expect(application.snapshot.start_date).toBe("2026-10-13");
    expect(application.status).toBe(role === "pm1" ? "SUBMITTED" : "APPROVED");
    if (role === "pm1") expect(application.project_id).toBeNull();
    else expect(application.project_id).toBeGreaterThan(0);
  } finally {
    await admin.close(); await pmo.close(); await actor.close();
  }
});
