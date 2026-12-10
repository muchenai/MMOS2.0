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

test("requirement sections show claiming until approval and retain completed and offline records", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  const other = await session(browser, "pm2");
  try {
    const customer = await write(admin, "customers", { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "需求分类合成客户" });
    const draft = await write(pmo, "requirements", {
      name: "需求分类审批项目", customer_id: customer.customer_id, business_type: "文本",
      pricing_method: "计件", resource_start_date: "2026-10-01", source_text: "只供需求管理员查看的原文",
    });
    await write(pmo, `requirements/${draft.id}/submit`, { version: draft.version });
    const page = await pm.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/requirements");
    await page.getByRole("tab", { name: "可承接", exact: true }).click();
    await expect(page.getByRole("tab", { name: "可承接", exact: true })).toHaveAttribute("aria-selected", "true");
    await page.getByRole("row", { name: /需求分类审批项目/ }).getByRole("button", { name: "发起立项申请", exact: true }).click();
    await expect(page).toHaveURL(/\/applications\/\d+$/);
    const applicationId = Number(new URL(page.url()).pathname.split("/").at(-1));
    await page.goto("/requirements/applying");
    await expect(page.getByRole("row", { name: /需求分类审批项目/ }).getByText("承接中", { exact: true })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "需求状态" })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "全部需求", exact: true })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "全部需求", exact: true })).toHaveCount(0);
    await expect(page.getByRole("menuitem", { name: "需求列表", exact: true })).toBeVisible();
    const otherList = await other.request.get(`${base}requirements?status=CLAIMING`);
    expect(otherList.status()).toBe(200);
    expect((await otherList.json()).items.some((item: { id: number }) => item.id === draft.id)).toBe(false);
    expect((await other.request.get(`${base}requirements/${draft.id}`)).status()).toBe(404);
    await page.getByRole("row", { name: /需求分类审批项目/ }).click();
    await expect(page).toHaveURL(new RegExp(`/requirements/${draft.id}(?:\\?|$)`));
    await expect(page.getByRole("main").getByText("承接中", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("只供需求管理员查看的原文", { exact: true })).toHaveCount(0);
    await page.getByRole("button", { name: "查看承接详情", exact: true }).click();
    await page.getByRole("button", { name: "提交审核", exact: true }).click();
    await expect(page.getByText("待审核", { exact: true }).first()).toBeVisible();
    expect((await (await pm.request.get(`${base}requirements/${draft.id}`)).json()).status).toBe("CLAIMING");

    const reviewer = await pmo.newPage();
    await reviewer.goto("/todos");
    await reviewer.getByRole("row", { name: /需求分类审批项目/ }).getByRole("button", { name: "处理", exact: true }).click();
    await reviewer.getByRole("button", { name: "通过并立项", exact: true }).click();
    await expect(reviewer.getByText("已通过", { exact: true }).first()).toBeVisible();
    const approved = await (await pm.request.get(`${base}applications/${applicationId}`)).json();
    expect(approved.project_id).toBeTruthy();
    await page.goto("/requirements/claimed");
    await expect(page.getByRole("row", { name: /需求分类审批项目/ }).getByText("已承接", { exact: true })).toBeVisible();
    await page.getByRole("tab", { name: "承接中", exact: true }).click();
    await expect(page.getByRole("tab", { name: "承接中", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("row", { name: /需求分类审批项目/ })).toHaveCount(0);

    const pending = await write(pmo, "requirements", { name: "需求分类未完善", customer_id: customer.customer_id, business_type: "文本" });
    const unpublished = await write(pmo, "requirements", { name: "需求分类已下架", customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
    const available = await write(pmo, `requirements/${unpublished.id}/submit`, { version: unpublished.version });
    await write(pmo, `requirements/${unpublished.id}/unpublish`, { version: available.version, reason: "分类验证" });
    await reviewer.goto("/requirements/offline");
    await expect(reviewer.getByRole("row", { name: /需求分类已下架/ })).toBeVisible();
    await reviewer.getByRole("tab", { name: "全部需求", exact: true }).click();
    await expect(reviewer.getByRole("row", { name: /需求分类未完善/ })).toBeVisible();
    const pendingDetail = await (await pmo.request.get(`${base}requirements/${pending.id}`)).json();
    expect(pendingDetail.status).toBe("AVAILABLE");
    expect(pendingDetail.can_submit).toBe(false);
    await reviewer.screenshot({ path: test.info().outputPath("requirements-tabs.png"), fullPage: true });
    expect(errors).toEqual([]);
  } finally {
    await admin.close(); await pmo.close(); await pm.close(); await other.close();
  }
});
