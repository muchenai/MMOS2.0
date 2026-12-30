import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;

async function write(context: BrowserContext, path: string, data: unknown, patch = false) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const options = { data, headers: { "X-CSRFToken": csrf.value, Origin: origin } };
  const response = await (patch ? context.request.patch(`${base}${path}`, options) : context.request.post(`${base}${path}`, options));
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

test("optional deadline is recognized precisely; manual and deadline unpublish retain records", async ({ browser }) => {
  test.setTimeout(90_000);
  const admin = await browser.newContext({ storageState: identities.permission_admin.storage });
  await admin.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await admin.request.get("/api/v1/iam/session");
  try {
    const customer = await write(admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "下架验收合成客户" });
    const page = await admin.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/requirements/new");
    await page.getByLabel("需求原文", { exact: true }).fill("需求名称：小时截止合成需求\n客户：下架验收合成客户\n业务类型：文本\n计价方式：计件\n抢单截止时间：2027-01-02 18:10");
    await page.getByRole("button", { name: "识别填充", exact: true }).click();
    await expect(page.getByLabel("需求截止时间", { exact: true })).toHaveValue("2027-01-02 18:10");
    await expect(page.getByText(`${customer.customer_code} · 下架验收合成客户`, { exact: true })).toBeVisible();
    const createdResponse = page.waitForResponse(response => new URL(response.url()).pathname === `${base}requirements` && response.request().method() === "POST");
    await page.getByRole("button", { name: "创建需求", exact: true }).click();
    const response = await createdResponse;
    expect(response.status()).toBe(200);
    const created = await response.json();
    expect(new Date(created.expires_at).toISOString()).toBe("2027-01-02T10:10:00.000Z");
    await expect(page).toHaveURL(new RegExp(`/requirements/${created.id}$`));
    await expect(page.getByText("可承接", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "下架需求", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "下架需求", exact: true });
    await dialog.getByRole("button", { name: "确认下架", exact: true }).click();
    await expect(dialog.getByText("请填写下架原因", { exact: true })).toBeVisible();
    await dialog.getByLabel("下架原因", { exact: true }).fill("  客户停止招募  ");
    await dialog.getByRole("button", { name: "确认下架", exact: true }).click();
    await expect(page.getByText("已下架", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "发起立项申请", exact: true })).toHaveCount(0);
    const offline = await (await admin.request.get(`${base}requirements/${created.id}`)).json();
    expect(offline.unpublish_reason).toBe("客户停止招募");
    expect(offline.unpublish_source).toBe("MANUAL");

    const pending = await write(admin, "requirements", { name: "截止自动下架合成需求", customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
    const available = await write(admin, `requirements/${pending.id}/submit`, { version: pending.version });
    const readonly = new Set(["id", "status", "claim", "can_edit", "can_submit", "can_claim", "can_unpublish", "can_relist", "unpublished_at", "unpublish_source", "unpublish_reason", "flow_revision", "customer_name", "customer_code", "attachments", "attachment_count"]);
    const body = Object.fromEntries(Object.entries(available).filter(([key]) => !readonly.has(key)));
    await write(admin, `requirements/${pending.id}`, { ...body, expires_at: "2020-01-02T18:00:00+08:00" }, true);
    await page.goto(`/requirements/${pending.id}`);
    await expect(page.getByText("已下架", { exact: true })).toBeVisible();
    await expect(page.getByText(/^截止自动下架：/)).toBeVisible();
    await expect(page.getByRole("button", { name: "下架需求", exact: true })).toHaveCount(0);
    await page.goto("/requirements");
    await page.getByRole("combobox", { name: "需求状态" }).click();
    await page.getByTitle("已下架", { exact: true }).click();
    await expect(page.getByText("小时截止合成需求", { exact: true })).toBeVisible();
    await expect(page.getByText("截止自动下架合成需求", { exact: true })).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "需求截止时间", exact: true })).toBeVisible();
    await expect(page.getByRole("row", { name: /小时截止合成需求/ }).getByText("2027-01-02 18:10", { exact: true })).toBeVisible();
    expect(errors).toEqual([]);
  } finally {
    await admin.close();
  }
});
