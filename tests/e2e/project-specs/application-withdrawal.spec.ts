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

async function write(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post(`${base}${path}`, { data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

test("claimed requirements link to current applications; withdrawals require confirmation and release the requirement", async ({ browser }) => {
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const customer = await write(admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "撤回流程合成客户" });
    const claim = async (owner: BrowserContext, name: string) => {
      const requirement = await write(pmo, "requirements", { name, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
      const available = await write(pmo, `requirements/${requirement.id}/submit`, { version: requirement.version });
      const application = await write(owner, `requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `withdraw-${requirement.id}` });
      return { requirement, application };
    };
    const own = await claim(admin, "本人撤回合成申请");
    const other = await claim(pm, "管理撤回合成申请");
    const page = await admin.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    for (const [record, label, reasonLabel, route] of [
      [own, "撤回申请", "撤回原因", "withdraw"],
      [other, "强制撤回申请", "强制撤回原因", "force-withdraw"],
    ] as const) {
      await page.goto(`/requirements/${record.requirement.id}`);
      const claimSummary = page.getByRole("region", { name: "承接信息", exact: true });
      await expect(claimSummary).toBeVisible();
      await expect(claimSummary.getByText("草稿", { exact: true })).toBeVisible();
      await page.getByRole("button", { name: "查看承接详情", exact: true }).click();
      await expect(page).toHaveURL(new RegExp(`/applications/${record.application.id}$`));
      await expect(page.getByRole("button", { name: "刷新申请", exact: true })).toHaveCount(0);
      await expect(page.getByRole("button", { name: label, exact: true })).toBeVisible();
      await expect(page.getByRole("button", { name: label === "撤回申请" ? "强制撤回申请" : "撤回申请", exact: true })).toHaveCount(0);
      await page.getByRole("button", { name: label, exact: true }).click();
      const dialog = page.getByRole("dialog", { name: label, exact: true });
      await expect(dialog.getByText(/取消待办/)).toBeVisible();
      const reasonInput = dialog.getByRole("textbox", { name: reasonLabel, exact: true });
      await expect(reasonInput).toHaveAttribute("maxlength", "1000");
      await expect(dialog.getByText("0 / 1000", { exact: true })).toBeVisible();
      await reasonInput.fill("撤".repeat(1001));
      await expect(reasonInput).toHaveValue("撤".repeat(1000));
      await expect(dialog.getByText("1000 / 1000", { exact: true })).toBeVisible();
      await reasonInput.fill("");
      await expect(dialog.getByRole("button", { name: "确认撤回", exact: true })).toBeDisabled();
      await dialog.getByRole("textbox", { name: reasonLabel, exact: true }).fill("   ");
      await expect(dialog.getByRole("button", { name: "确认撤回", exact: true })).toBeDisabled();
      await dialog.getByRole("textbox", { name: reasonLabel, exact: true }).fill("未提交原因");
      await dialog.getByRole("button", { name: "取消撤回", exact: true }).click();
      const unchanged = await (await admin.request.get(`${base}applications/${record.application.id}`)).json();
      expect(unchanged.status).toBe("EDITING");
      await page.getByRole("button", { name: label, exact: true }).click();
      await expect(dialog.getByRole("textbox", { name: reasonLabel, exact: true })).toHaveValue("");
      await dialog.getByRole("textbox", { name: reasonLabel, exact: true }).fill("  合成业务取消  ");
      const saved = page.waitForResponse(response => new URL(response.url()).pathname === `${base}applications/${record.application.id}/${route}` && response.request().method() === "POST");
      await dialog.getByRole("button", { name: "确认撤回", exact: true }).click();
      const response = await saved;
      expect(response.status()).toBe(200);
      expect(response.request().postDataJSON().reason).toBe("合成业务取消");
      await expect(dialog).toHaveCount(0);
      await expect(page.getByText("已撤回", { exact: true })).toBeVisible();
      const requirement = await (await admin.request.get(`${base}requirements/${record.requirement.id}`)).json();
      expect(requirement.status).toBe("AVAILABLE");
      expect(requirement.claim).toBeNull();
      await page.goto(`/requirements/${record.requirement.id}`);
      await expect(page.getByRole("heading", { name: record.requirement.name, exact: true })).toBeVisible();
      await expect(page.getByRole("region", { name: "承接信息", exact: true })).toHaveCount(0);
      await expect(page.getByRole("button", { name: "查看承接详情", exact: true })).toHaveCount(0);
    }
    expect(errors).toEqual([]);
  } finally {
    await Promise.all([admin.close(), pmo.close(), pm.close()]);
  }
});
