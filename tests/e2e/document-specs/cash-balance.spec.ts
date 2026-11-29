import { expect, test } from "@playwright/test";
import { fullFinanceAccess } from "../../../apps/web-admin/src/test/financeFixtures";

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
    await dialog.getByLabel("本次实际收入（元）", { exact: true }).fill("20");
    await dialog.getByLabel("收付依据", { exact: true }).fill("银行回单");
    await dialog.getByRole("button", { name: "保存日记账" }).click();
    await expect(dialog).toHaveCount(0);
    await page.getByRole("button", { name: "查看明细" }).click();
    const detail = page.getByRole("dialog", { name: "日记账 #8" });
    await detail.getByRole("button", { name: "登记退款" }).click();
    dialog = page.getByRole("dialog", { name: "登记退款", exact: true });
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
