import { expect, test } from "@playwright/test";
import { fullFinanceAccess } from "../../../apps/web-admin/src/test/financeFixtures";

for (const width of [1440, 390]) {
  test(`cash opening preview, confirmation and balance-only view (${width})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    let confirmed = false;
    let proposal: Record<string, unknown> | undefined;
    const writes: Record<string, unknown>[] = [];
    const reads: string[] = [];
    const reconciliations: Record<string, unknown>[] = [];
    const access = fullFinanceAccess("cash_balance");
    await page.route("**/api/v1/**", async route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path.endsWith("/cash-balance/reconciliations")) {
        if (request.method() === "GET") return route.fulfill({ json: { items: reconciliations, total: reconciliations.length, field_access: access } });
        const body = request.postDataJSON();
        expect(body).toMatchObject({ as_of_date: "2026-11-09", actual_balance: "1150", evidence_reference: "余额核对凭证", idempotency_key: expect.any(String) });
        const record = { ...body, id: 1, system_balance: "1150.00", difference: "0.00", book_version: 1, current_book_version: 1, is_stale: false, actor_name: "财务测试", created_at: "2026-11-10T02:00:00Z", field_access: access };
        reconciliations.push(record); return route.fulfill({ json: record });
      }
      if (path.endsWith("/cash-balance/opening/preview")) {
        proposal = request.postDataJSON();
        expect(proposal).toMatchObject({ opening_date: "2026-11-01", opening_amount: "1000", evidence_reference: "核对汇总表", version: 0 });
        return route.fulfill({ json: { ...proposal, preview_token: "reviewed-token", source_count: 2, source_income: "200.00", source_expense: "50.00", pending_count: 0, field_access: access } });
      }
      if (path.endsWith("/cash-balance/opening/confirm")) {
        writes.push(request.postDataJSON());
        expect(writes[0]).toMatchObject({ preview_token: "reviewed-token", idempotency_key: expect.any(String) });
        confirmed = true;
      }
      if (path.endsWith("/cash-balance") || path.endsWith("/opening/confirm")) {
        reads.push(path);
        return route.fulfill({ json: { field_access: access, version: confirmed ? 1 : 0, opening_version: confirmed ? 1 : 0, opening_date: confirmed ? "2026-11-01" : null, opening_amount: confirmed ? "1000.00" : null, current_balance: confirmed ? "1150.00" : null, period_opening: confirmed ? "1000.00" : null, period_income: confirmed ? "200.00" : null, period_expense: confirmed ? "50.00" : null, period_closing: confirmed ? "1150.00" : null, readiness: confirmed ? "READY" : "OPENING_UNCONFIRMED", can_confirm_opening: !confirmed, can_correct_opening: confirmed, can_reconcile_balance: confirmed, can_view_reconciliations: true, pending_count: 0, currency: "CNY", date_from: "2026-11-01", date_to: "2026-11-10", trend: [], trend_truncated: false } });
      }
      throw new Error(`Unexpected request in balance-only view: ${path}`);
    });
    await page.goto("/src/test/browser/cash-balance.html");
    await expect(page.getByText("请先确认公司期初余额")).toBeVisible();
    await page.getByRole("button", { name: "确认期初余额", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "确认期初余额", exact: true });
    await dialog.getByLabel("开账日期", { exact: true }).fill("2026-11-01");
    await dialog.getByLabel("开账日期", { exact: true }).press("Enter");
    await dialog.getByLabel("期初余额（元）", { exact: true }).fill("1000");
    await dialog.getByLabel("核对依据", { exact: true }).fill("核对汇总表");
    await dialog.getByRole("button", { name: "预览余额影响", exact: true }).click();
    await expect(dialog.getByText("已记账流入", { exact: true })).toBeVisible();
    await expect(dialog).toHaveCSS("opacity", "1");
    await page.screenshot({ path: testInfo.outputPath(`cash-opening-${width}.png`), animations: "disabled" });
    await dialog.getByRole("button", { name: "确认并保存", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText("1,150.00", { exact: true })).toHaveCount(2);
    expect(writes).toHaveLength(1);
    expect(reads.length).toBeGreaterThan(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`cash-balance-${width}.png`), animations: "disabled", fullPage: true });
    await page.getByRole("button", { name: "核对余额", exact: true }).click();
    const reconciliation = page.getByRole("dialog", { name: "公司余额核对" });
    await reconciliation.getByLabel("核对日期", { exact: true }).fill("2026-11-09");
    await reconciliation.getByLabel("核对日期", { exact: true }).press("Enter");
    await reconciliation.getByLabel("实际汇总余额（元）", { exact: true }).fill("1150");
    await reconciliation.getByLabel("核对说明", { exact: true }).fill("核对日末实际资金");
    await reconciliation.getByLabel("核对依据", { exact: true }).fill("余额核对凭证");
    await reconciliation.getByRole("button", { name: "保存核对记录", exact: true }).click();
    await expect(reconciliation.getByText("核对差额 0.00 元；未生成资金调整")).toBeVisible();
    expect(reconciliations).toHaveLength(1);
    expect(writes).toHaveLength(1);
  });
}

for (const width of [1440, 390]) {
  test(`cash miscellaneous entry, actual refund and audited correction (${width})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    const access = fullFinanceAccess("cash");
    let created = false;
    let corrected = false;
    const writes: { path: string; body: Record<string, unknown> }[] = [];
    const entry = () => ({ id: 8, version: corrected ? 2 : 1, source_kind: "MANUAL", business_date: "2026-11-01", payer: "银行", summary: "利息到账", income: "20.00", expense: "0.00", purpose: "OTHER_INCOME", evidence_reference: "银行回单", inclusion_state: "POSTED", is_opening: false, remarks: "", status: corrected ? "VOIDED" : "ACTIVE", allocations: [], history: [], recorded_actor_name: "财务测试", allocated_amount: "0.00", unallocated_amount: "20.00", balance: null, balance_before: null, balance_status: "OPENING_UNCONFIRMED", can_refund: !corrected, can_correct: !corrected, can_repay: false, can_review_history: false, refundable_amount: "20.00", field_access: access });
    await page.route("**/api/v1/**", async route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (request.method() === "POST") {
        const body = request.postDataJSON(); writes.push({ path, body });
        if (path.endsWith("/cash-journal")) { expect(body).toMatchObject({ purpose: "OTHER_INCOME", income: "20", allocations: [], evidence_reference: "银行回单" }); created = true; }
        else if (path.endsWith("/8/refund")) expect(body).toMatchObject({ version: 1, kind: "REFUND", amount: "5", business_date: "2026-11-02", evidence_reference: "退款回单" });
        else if (path.endsWith("/8/correct")) { expect(body).toMatchObject({ version: 1, replacement: null, evidence_reference: "核对记录" }); corrected = true; }
        else throw new Error(`Unexpected write ${path}`);
        return route.fulfill({ json: entry() });
      }
      if (path.endsWith("/cash-journal")) return route.fulfill({ json: { items: created ? [entry()] : [], total: created ? 1 : 0, field_access: access } });
      if (path.endsWith("/cash-journal/8")) return route.fulfill({ json: entry() });
      throw new Error(`Unexpected request ${path}`);
    });
    await page.goto("/src/test/browser/cash-balance.html?journal=1");
    await page.getByRole("button", { name: "登记收入", exact: true }).click();
    let dialog = page.getByRole("dialog", { name: "登记收入", exact: true });
    await dialog.getByLabel("实际收付日期", { exact: true }).fill("2026-11-01");
    await dialog.getByLabel("实际收付日期", { exact: true }).press("Enter");
    await dialog.getByLabel("摘要", { exact: true }).fill("利息到账");
    await dialog.getByLabel("付款人", { exact: true }).fill("银行");
    await dialog.getByLabel("本次实际收入（CNY）", { exact: true }).fill("20");
    await dialog.getByLabel("收付依据", { exact: true }).fill("银行回单");
    await dialog.getByRole("button", { name: "保存日记账" }).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole("button", { name: "查看明细" }).click();
    const detail = page.getByRole("dialog", { name: "日记账 #8" });
    await detail.getByRole("button", { name: "登记实际退款" }).click();
    dialog = page.getByRole("dialog", { name: "登记实际退款", exact: true });
    await dialog.getByLabel("实际收付日期", { exact: true }).fill("2026-11-02");
    await dialog.getByLabel("实际收付日期", { exact: true }).press("Enter");
    await dialog.getByLabel("实际金额（元）", { exact: true }).fill("5");
    await dialog.getByLabel("摘要", { exact: true }).fill("实际退回");
    await dialog.getByLabel("处理原因", { exact: true }).fill("退回多收款");
    await dialog.getByLabel("收付依据", { exact: true }).fill("退款回单");
    await expect(dialog).toHaveCSS("opacity", "1");
    await page.screenshot({ path: testInfo.outputPath(`cash-refund-${width}.png`), animations: "disabled" });
    await dialog.getByRole("button", { name: "确认实际收付", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await detail.getByRole("button", { name: "更正流水", exact: true }).click();
    dialog = page.getByRole("dialog", { name: "更正流水", exact: true });
    await dialog.getByLabel("更正原因", { exact: true }).fill("误登记核对");
    await dialog.getByLabel("更正依据", { exact: true }).fill("核对记录");
    await dialog.getByRole("button", { name: "确认更正", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await expect(detail.getByText("已作废", { exact: true })).toBeVisible();
    expect(writes).toHaveLength(3);
    expect(new Set(writes.map(write => write.body.idempotency_key)).size).toBe(3);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}
