import { expect, test } from "@playwright/test";
import { fullFinanceAccess, withFinanceFields } from "../../../apps/web-admin/src/test/financeFixtures";
for (const width of [1440, 390]) test(`finance overview layout and independent balance filtering ${width}`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const balanceReads: string[] = [], cashReads: string[] = [], errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    expect(route.request().method()).toBe("GET");
    if (url.pathname.endsWith("cash-balance")) { balanceReads.push(url.search); return route.fulfill({ json: { current_balance: "1256850.50", period_opening: "1000000.00", period_income: "456850.50", period_expense: "200000.00", period_closing: "1256850.50", readiness: "READY", opening_version: 1, can_correct_opening: true, trend: [{ date: "2026-11-01", balance: "1000000.00" }, { date: "2026-11-05", balance: "1100000.00" }, { date: "2026-11-11", balance: "1256850.50" }], field_access: fullFinanceAccess("cash_balance") } }); }
    if (url.pathname.endsWith("cash-overview")) { cashReads.push(url.search); return route.fulfill({ json: withFinanceFields({ income: "456850.50", expense: "200000.00", net: "256850.50", count: 36, computed_at: "2026-11-11T07:00:00Z", source_note: "按有效实际收支统计", exclusions: [], trend: [{ period: "2026-11-01", income: "120000.00", expense: "50000.00", net: "70000.00" }, { period: "2026-11-05", income: "200000.00", expense: "70000.00", net: "130000.00" }], composition: [{ category: "工资", amount: "150000.00" }, { category: "项目支出", amount: "50000.00" }], payers: [{ payer: "客户甲", label: "客户甲", amount: "300000.00" }, { payer: "客户乙", label: "客户乙", amount: "156850.50" }], field_access: fullFinanceAccess("cash_overview") }, "cash_overview") }); }
    if (url.pathname.includes("cash-journal")) return route.fulfill({ json: { items: [], total: 0, field_access: fullFinanceAccess("cash") } });
    throw new Error(`Unmocked ${url.pathname}`);
  });
  await page.goto("/src/test/browser/cash-balance.html?dashboard");
  await expect(page.getByText("当前公司余额", { exact: true })).toBeVisible();
  for (const title of ["实际收支趋势", "公司余额趋势", "支出业务构成", "付款人收入排行"]) await expect(page.locator(".ant-card").filter({ has: page.locator(".ant-card-head-title").getByText(title, { exact: true }) }).locator(".operating-chart")).toBeVisible();
  await page.getByRole("button", { name: "余额管理" }).click();
  await expect(page.getByText("更正期初余额", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  const readsBefore = balanceReads.length;
  await page.getByLabel("筛选收付款人").fill("客户甲");
  await page.getByLabel("筛选收付款人").press("Enter");
  await expect.poll(() => cashReads.some(search => new URLSearchParams(search).get("payer") === "客户甲")).toBe(true);
  expect(balanceReads.length).toBe(readsBefore);
  expect(balanceReads.every(search => !search.includes("payer"))).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  expect(errors).toEqual([]);
  await page.screenshot({ path: info.outputPath(`finance-${width}.png`), fullPage: true, animations: "disabled" });
});
