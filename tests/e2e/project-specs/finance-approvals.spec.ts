import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const api = "/api/v1/integrations/finance-approvals";
test.use({ actionTimeout: 15_000 });
test.skip(process.env.PROJECT_E2E_MODE !== "GRANULAR", "This acceptance exercises the explicit granular finance authorization path.");

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function post(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post(path, { data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}
async function grant(admin: BrowserContext, code: string) {
  const change = { kind: "exception", person_id: identities.financial_operator.person_id, effect: "allow", reason: "隔离审批验收的明确财务授权", scopes: [{ permission_code: code, scope: "all" }] };
  const preview = await post(admin, "/api/v1/iam/authorization/preview", change);
  await post(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
}

test("finance reads four source types, preserves previous facts on retry failure, and rejects PM", async ({ browser }, info) => {
  test.setTimeout(150_000);
  const admin = await session(browser, "permission_admin");
  const pm = await session(browser, "pm1");
  let finance: BrowserContext | undefined;
  try {
    expect((await pm.request.get(api)).status()).toBe(403);
    await grant(admin, "integration.view_finance_approval");
    await grant(admin, "integration.read_finance_approval");
    finance = await session(browser, "financial_operator");
    const records = await (await finance.request.get(`${api}?approval_type=EXPENSE_CLAIM`)).json();
    expect(records.count).toBe(1);
    const record = records.items[0];
    const page = await finance.newPage();
    await page.goto("/finance/approvals/expense-claim");
    await expect(page.getByRole("region", { name: "费用报销", exact: true })).toBeVisible();
    for (const name of ["项目付款", "费用报销", "对公付款", "借款"]) {
      await expect(page.getByRole("menuitem", { name, exact: true })).toBeVisible();
    }
    await expect(page.getByRole("table")).toContainText("128.50");
    await page.getByRole("button", { name: "查看详情", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/finance/approvals/expense-claim/records/${record.id}\\?`));
    expect(new URL(page.url()).searchParams.get("return_to")).toBe("/finance/approvals/expense-claim");
    await expect(page.getByText("本次读取失败，保留上次成功内容。", { exact: true })).toBeVisible();
    // Attachment Feishu references sit in the diagnostics panel, which this re-read-capable user can open.
    await page.getByText("读取记录与技术信息", { exact: true }).click();
    await expect(page.getByRole("region", { name: "附件引用" }).getByText("SYNTHETIC-INVOICE-REF", { exact: true })).toBeVisible();
    await expect(page.getByRole("link", { name: "SYNTHETIC-INVOICE-REF", exact: true })).toHaveCount(0);
    const before = await (await finance.request.get(`${api}/${record.id}`)).json();
    expect(before.approved_amount).toBe("128.50");
    const response = page.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname === `${api}/${record.id}/retry`);
    await page.getByRole("button", { name: "重新读取", exact: true }).click();
    const queued = await response;
    expect(queued.status(), await queued.text()).toBe(202);
    await expect(page.getByText("读取任务已提交，请刷新查看处理结果。", { exact: true })).toBeVisible();
    const after = await (await finance.request.get(`${api}/${record.id}`)).json();
    expect(after.approved_amount).toBe(before.approved_amount);
    expect(after.application).toEqual(before.application);
    expect(after.attachments).toEqual(before.attachments);
    expect(after.invoice_number).toBe(before.invoice_number);
    expect(after.invoice_confirmed).toBe(true);
    expect(after.paid_amount).toBeNull();
    expect(after.unpaid_amount).toBeNull();
    expect(after.jobs.length).toBeGreaterThan(0);
    await page.screenshot({ path: info.outputPath("finance-approval-preserved-facts.png"), fullPage: true });
    const other = await pm.newPage();
    await other.goto(`/finance/approvals/records/${record.id}`);
    await expect(other.getByText("SYNTHETIC-INVOICE-REF", { exact: true })).toHaveCount(0);
    expect((await pm.request.get(`${api}/${record.id}`)).status()).toBe(403);
    const projectRecords = await (await finance.request.get(`${api}?approval_type=PROJECT_PAYMENT`)).json();
    const projectRecord = projectRecords.items[0];
    const projectBefore = await (await finance.request.get(`${api}/${projectRecord.id}`)).json();
    await page.goto(`/finance/approvals/records/${projectRecord.id}`);
    await page.getByRole("button", { name: "下载附件", exact: true }).click();
    await expect(page.getByText(/飞书审批读取配置已停用或变更，暂不可下载/)).toBeVisible();
    await expect(page.getByText("合成审批申请事由", { exact: true }).first()).toBeVisible();
    expect((await pm.request.get(`${api}/${projectRecord.id}/attachments/0`)).status()).toBe(403);
    const projectAfter = await (await finance.request.get(`${api}/${projectRecord.id}`)).json();
    expect(projectAfter.application).toEqual(projectBefore.application);
    expect(projectAfter.attachments).toEqual(projectBefore.attachments);
    await page.goto("/finance/approvals/corporate-payment");
    await expect(page.getByText("128.50 USD", { exact: true })).toBeVisible();
    await page.goto("/finance/approvals/expense-claim?approval_search=SYNTHETIC&approval_page=1");
    await page.getByRole("row").filter({ has: page.getByRole("button", { name: "查看详情", exact: true }) }).click();
    await expect(page).toHaveURL(new RegExp(`/finance/approvals/expense-claim/records/${record.id}\\?`));
    await page.reload();
    await expect(page.getByRole("heading", { name: "审批详情", exact: true })).toBeVisible();
    await page.getByText("读取记录与技术信息", { exact: true }).click();
    await expect(page.getByRole("region", { name: "附件引用" }).getByText("SYNTHETIC-INVOICE-REF", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "返回审批列表", exact: true }).click();
    await expect(page).toHaveURL(/\/finance\/approvals\/expense-claim\?/);
    await expect(page.getByRole("searchbox", { name: "搜索审批记录", exact: true })).toHaveValue("SYNTHETIC");
    await expect(page.getByRole("menuitem", { name: "费用报销", exact: true })).toHaveClass(/ant-menu-item-selected/);


  } finally {
    await Promise.allSettled([admin, pm, finance].filter((context): context is BrowserContext => !!context).map(context => context.close()));
  }
});
