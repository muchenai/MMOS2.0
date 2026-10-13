import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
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

for (const role of ["pm1", "pmo"]) test(`application entry selects a requirement and requires complete fields for ${role}`, async ({ browser }, testInfo) => {
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const actor = await session(browser, role);
  try {
    const customer = await write(admin, `${base}customers`, { customer_name: `入口验证客户-${role}` });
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
    const granular = process.env.PROJECT_E2E_MODE === "GRANULAR";
    if (granular) await page.getByRole("button", { name: "保存并继续", exact: true }).click();
    else await clickSubmit();
    await expect(page.getByText("请选择起始日期", { exact: true })).toBeVisible();
    let application = await (await actor.request.get(`${base}applications/${id}`)).json();
    expect(application.status).toBe("EDITING");
    expect(application.project_id).toBeNull();
    expect((await (await actor.request.get(`${base}requirements/${draft.id}`)).json()).status).toBe("CLAIMING");
    await page.getByLabel("起始日期", { exact: true }).fill("2026-10-13");
    if (granular) {
      await page.getByRole("button", { name: "保存并继续", exact: true }).click();
      await expect(page.getByRole("button", { name: role === "pm1" ? "提交审核" : "确认立项", exact: true })).toBeVisible();
    }
    const submitted = page.waitForResponse(response => response.request().method() === "POST" && response.url().endsWith(`/applications/${id}/${role === "pm1" ? "submit" : "direct-initiate"}`));
    await clickSubmit();
    expect((await submitted).status()).toBe(200);
    application = await (await actor.request.get(`${base}applications/${id}`)).json();
    expect(application.status).toBe(role === "pm1" ? "SUBMITTED" : "APPROVED");
    if (role === "pm1") expect(application.project_id).toBeNull();
    else expect(application.project_id).toBeGreaterThan(0);
  } finally {
    await admin.close(); await pmo.close(); await actor.close();
  }
});
