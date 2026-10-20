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

test("customer management deletes only unused customers after confirmation", async ({ browser }) => {
  const admin = await session(browser, "admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const marker = `合成客户删除-${Date.now()}`;
    const created = await write(admin, "customers", { customer_name: `${marker}未使用` });
    expect(created.status()).toBe(200);
    const unused = await created.json();
    const linkedResponse = await write(admin, "customers", { customer_name: `${marker}已引用` });
    expect(linkedResponse.status()).toBe(200);
    const linked = await linkedResponse.json();
    const requirement = await write(pmo, "requirements", { name: `${marker}需求`, customer_id: linked.customer_id, business_type: "文本" });
    expect(requirement.status()).toBe(200);
    expect((await write(pm, `customers/${unused.customer_id}`, undefined, "DELETE")).status()).toBe(403);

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
    expect((await write(admin, `customers/${unused.customer_id}`, undefined, "DELETE")).status()).toBe(404);

    await page.getByRole("row").filter({ hasText: linked.customer_name }).getByRole("button", { name: "管理客户" }).click();
    await dialog.getByRole("button", { name: "删除客户", exact: true }).click();
    const blocked = page.waitForResponse(response => response.request().method() === "DELETE" && new URL(response.url()).pathname === `${base}customers/${linked.customer_id}`);
    await page.getByRole("button", { name: "确认删除", exact: true }).click();
    expect((await blocked).status()).toBe(409);
    await expect(dialog).toBeVisible();
    await expect(page.getByRole("dialog", { name: "确认删除客户", exact: true }).getByRole("alert").filter({ hasText: "停用" })).toBeVisible();
    expect((await admin.request.get(`${base}customers?search=${encodeURIComponent(marker)}`)).status()).toBe(200);
  } finally { await admin.close(); await pmo.close(); await pm.close(); }
});
