import { readFileSync } from "node:fs";
import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
test.use({ actionTimeout: 15_000 });

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  return context;
}

async function associate(page: Page, dialog: Locator, keyword: string, amount: string) {
  await dialog.getByRole("combobox", { name: /关联业务$/ }).click();
  await page.locator(".ant-select-dropdown:visible").getByText(new RegExp(keyword)).click();
  await dialog.getByLabel(/本次关联金额（CNY）$/).fill(amount);
}

test("cash income, append and invoice cumulative entry preserve one money fact", async ({ browser }, info) => {
  test.setTimeout(120_000);
  const finance = await session(browser, "permission_admin");
  try {
    const page = await finance.newPage();
    await page.goto("/workbench/cash");
    const journal = page.getByRole("region", { name: "现金日记账", exact: true });
    const toolbar = page.getByRole("toolbar", { name: "日记账操作" });
    await expect(toolbar).toBeVisible();
    await expect(journal.getByRole("heading", { name: "收支记录", exact: true })).toHaveCount(0);
    await expect(journal.getByRole("button", { name: "返回工作台", exact: true })).toHaveCount(0);
    await expect(toolbar.getByRole("button", { name: "登记收入", exact: true })).toHaveClass(/ant-btn-primary/);
    await expect(toolbar.getByRole("button", { name: "登记支出", exact: true })).toHaveClass(/ant-btn-primary/);
    await page.screenshot({ path: info.outputPath("journal-list-layout.png"), fullPage: true });
    await toolbar.getByRole("button", { name: "登记收入", exact: true }).click();
    const create = page.getByRole("dialog", { name: "登记收入", exact: true });
    await expect(page.locator(".ant-modal-wrap.ant-modal-centered").filter({ has: create })).toBeVisible();
    await create.getByLabel(/实际收付日期$/).fill("2026-10-30");
    await create.getByLabel(/摘要$/).fill("合成双入口收入");
    await create.getByLabel(/付款人$/).fill("合成客户");
    await create.getByLabel(/本次实际收入（CNY）$/).fill("10000.00");
    await associate(page, create, "SYNTH-CASH-INVOICE-1", "6000.00");
    await page.screenshot({ path: info.outputPath("income-centered-form.png"), fullPage: true });
    const saved = page.waitForResponse(response => response.url().endsWith(`${base}cash-journal`) && response.request().method() === "POST");
    await create.getByRole("button", { name: "保存日记账", exact: true }).click();
    const response = await saved;
    expect(response.status()).toBe(200);
    const cash = await response.json();
    expect(cash).toMatchObject({ income: "10000.00", allocated_amount: "6000.00", unallocated_amount: "4000.00", balance: null });
    await expect(create).not.toBeVisible();
    await page.getByRole("cell", { name: "合成双入口收入", exact: true }).click();
    const detail = page.getByRole("dialog", { name: `日记账 #${cash.id}`, exact: true });
    await expect(detail.getByText("期初待确认")).toBeVisible();
    await expect(page.locator(".ant-modal-wrap.ant-modal-centered").filter({ has: detail })).toBeVisible();
    await expect(detail.getByText("发票应收", { exact: true })).toBeVisible();
    const invoiceLink = detail.getByRole("link", { name: "SYNTH-CASH-INVOICE-1（新页打开）", exact: true });
    await expect(invoiceLink).toHaveAttribute("href", `/invoices/${identities.finance_cash.invoices[0].id}`);
    const [linkedInvoice] = await Promise.all([finance.waitForEvent("page"), invoiceLink.click()]);
    try {
      await expect(linkedInvoice.getByRole("heading", { name: "发票详情 · SYNTH-CASH-INVOICE-1", exact: true })).toBeVisible();
    } finally { await linkedInvoice.close(); }
    await expect(detail).toBeVisible();
    await expect(detail.getByText(/^receivable\//)).toHaveCount(0);
    await page.screenshot({ path: info.outputPath("journal-detail-centered.png"), fullPage: true, animations: "disabled" });
    await detail.getByRole("button", { name: "追加业务关联", exact: true }).click();
    const append = page.getByRole("dialog", { name: `追加业务关联 · 日记账 #${cash.id}`, exact: true });
    await expect(page.locator(".ant-modal-wrap.ant-modal-centered").filter({ has: append })).toBeVisible();
    await associate(page, append, "SYNTH-CASH-INVOICE-2", "3000.00");
    const appended = page.waitForResponse(row => row.url().endsWith(`${base}cash-journal/${cash.id}/allocations`) && row.request().method() === "POST");
    await append.getByRole("button", { name: "保存追加关联", exact: true }).click();
    const appendedResponse = await appended;
    expect(appendedResponse.status()).toBe(200);
    expect(await appendedResponse.json()).toMatchObject({ id: cash.id, income: "10000.00", allocated_amount: "9000.00", unallocated_amount: "1000.00", balance: null });
    const before = await (await finance.request.get(`${base}cash-journal`)).json();
    const second = identities.finance_cash.invoices[1];
    await page.goto(`/invoices/${second.id}`);
    await page.getByRole("tab", { name: "回款信息", exact: true }).click();
    await page.getByRole("button", { name: "登记回款", exact: true }).click();
    const receipt = page.getByRole("dialog", { name: /登记回款 · SYNTH-CASH-INVOICE-2/ });
    await expect(receipt.getByLabel(/整票累计回款（CNY）$/)).toHaveValue("3000.00");
    await receipt.getByLabel(/实际到账日期$/).fill("2026-10-30");
    await receipt.getByLabel(/付款人$/).fill("合成客户");
    const registered = page.waitForResponse(row => row.url().endsWith(`${base}settlement/invoices/${second.id}/receipts`) && row.request().method() === "POST");
    await receipt.getByRole("button", { name: "保存回款", exact: true }).click();
    expect((await registered).status()).toBe(200);
    await expect(receipt).not.toBeVisible();
    const after = await (await finance.request.get(`${base}cash-journal`)).json();
    expect(after.total).toBe(before.total);
    const remaining = await (await finance.request.get(`${base}cash-journal/${cash.id}`)).json();
    expect(remaining).toMatchObject({ income: "10000.00", unallocated_amount: "1000.00" });
    await page.screenshot({ path: info.outputPath("invoice-cumulative-no-duplicate.png"), fullPage: true });
  } finally { await Promise.allSettled([finance.close()]); }
});

test("a journal expense updates its own approval payment and PM access is denied", async ({ browser }, info) => {
  test.setTimeout(120_000);
  const finance = await session(browser, "permission_admin");
  const pm = await session(browser, "pm1");
  try {
    const page = await finance.newPage();
    await page.goto("/workbench/cash");
    await page.getByRole("toolbar", { name: "日记账操作" }).getByRole("button", { name: "登记支出", exact: true }).click();
    const create = page.getByRole("dialog", { name: "登记支出", exact: true });
    await expect(page.locator(".ant-modal-wrap.ant-modal-centered").filter({ has: create })).toBeVisible();
    await create.getByLabel(/实际收付日期$/).fill("2026-10-30");
    await create.getByLabel(/摘要$/).fill("合成审批实际付款");
    await create.getByLabel(/收款人$/).fill("合成收款人");
    await create.getByLabel(/本次实际支出（CNY）$/).fill("100.00");
    await associate(page, create, "SYNTHETIC-LOAN_REQUEST-1", "40.00");
    await page.screenshot({ path: info.outputPath("expense-centered-form.png"), fullPage: true });
    const saved = page.waitForResponse(response => response.url().endsWith(`${base}cash-journal`) && response.request().method() === "POST");
    await create.getByRole("button", { name: "保存日记账", exact: true }).click();
    const expenseResponse = await saved;
    expect(expenseResponse.status()).toBe(200);
    const expense = await expenseResponse.json();
    await expect(create).not.toBeVisible();
    const loanId = identities.finance_cash.loan_id;
    await page.getByRole("cell", { name: "合成审批实际付款", exact: true }).click();
    const expenseDetail = page.getByRole("dialog", { name: `日记账 #${expense.id}`, exact: true });
    await expect(expenseDetail.getByText("借款申请", { exact: true })).toBeVisible();
    const approvalLink = expenseDetail.getByRole("link", { name: "SYNTHETIC-LOAN_REQUEST-1（新页打开）", exact: true });
    await expect(approvalLink).toHaveAttribute("href", `/finance/approvals/records/${loanId}`);
    const [linkedApproval] = await Promise.all([finance.waitForEvent("page"), approvalLink.click()]);
    try {
      await expect(linkedApproval.getByText("40.00 CNY", { exact: true })).toBeVisible();
    } finally { await linkedApproval.close(); }
    await expect(expenseDetail).toBeVisible();
    await page.goto(`/finance/approvals/records/${loanId}`);
    await expect(page.getByText("40.00 CNY", { exact: true })).toBeVisible();
    await expect(page.getByText("88.50 CNY", { exact: true })).toBeVisible();
    await expect(page.getByText("128.50 CNY", { exact: true })).toBeVisible();
    await expect(page.getByText("部分付款", { exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath("approval-individual-payment.png"), fullPage: true });
    expect((await pm.request.get(`${base}cash-journal`)).status()).toBe(403);
    expect((await pm.request.get(`${base}cash-journal/targets?direction=income`)).status()).toBe(403);
    expect((await pm.request.get(`/api/v1/integrations/finance-approvals/${loanId}`)).status()).toBe(403);
  } finally { await Promise.allSettled([finance.close(), pm.close()]); }
});
