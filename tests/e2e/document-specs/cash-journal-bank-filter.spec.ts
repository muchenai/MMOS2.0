import { expect, test, type Locator } from "@playwright/test";
import { fullFinanceAccess } from "../../../apps/web-admin/src/test/financeFixtures";

const holder = "重庆合成人工智能科技有限公司";
const accounts = [
  ["招商银行", "6214830123451234", "ACTIVE"],
  ["招商银行", "6214830123455678", "CLOSED"],
  ["工商银行", "3100020119200012345", "ACTIVE"],
  ["重庆农村商业银行", "0503010120010000789", "DISABLED"],
] as const;

/** Ellipsis clips the painted text, not its range, so compare the text range with the clipping box. */
function fitsWithoutClipping(container: Locator, text: string) {
  return container.evaluate((element, label) => {
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node && node.textContent !== label) node = walker.nextNode();
    if (!node) return false;
    let clip = node.parentElement;
    while (clip && getComputedStyle(clip).overflowX === "visible") clip = clip.parentElement;
    const range = document.createRange();
    range.selectNodeContents(node);
    const painted = range.getBoundingClientRect();
    const box = (clip ?? document.documentElement).getBoundingClientRect();
    return painted.width > 0 && painted.left >= box.left - 0.5 && painted.right <= box.right + 0.5;
  }, text);
}

for (const width of [1440, 390]) {
  test(`journal bank filter shows every account without truncation or full numbers (${width})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    const access = fullFinanceAccess("bank");
    await page.route("**/api/v1/**", route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/bank-account-options")) return route.fulfill({ json: { count: accounts.length, field_access: access, items: accounts.map(([bank_name, account_number, status], index) => ({ id: index + 1, bank_id: index + 1, bank_name, name: holder, account_number, status, currency: "CNY", version: 1, opening_version: 0, field_access: access })) } });
      if (path.endsWith("/cash-journal")) return route.fulfill({ json: { items: [], total: 0, field_access: fullFinanceAccess("cash") } });
      return route.fulfill({ status: 404, json: { detail: `Unexpected synthetic request ${path}` } });
    });
    await page.goto("/src/test/browser/cash-balance.html?journal=1");
    const journal = page.getByRole("region", { name: "现金日记账", exact: true });
    await expect(journal.getByRole("toolbar", { name: "日记账操作" })).toBeVisible();
    await expect(journal.getByRole("heading", { name: "收支记录", exact: true })).toHaveCount(0);
    await expect(journal.getByRole("button", { name: "返回工作台", exact: true })).toHaveCount(0);

    const select = journal.getByRole("combobox", { name: "筛选银行账户" });
    await expect(select).toBeEnabled();
    await select.click();
    const popup = page.locator(".ant-select-dropdown:visible");
    const options = popup.getByRole("option");
    await expect(options).toHaveCount(accounts.length);
    await expect(popup).toHaveCSS("opacity", "1");
    for (const content of await popup.locator(".ant-select-item-option-content").all()) {
      expect(await content.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    }
    const popupBox = (await popup.boundingBox())!;
    const fieldBox = (await journal.locator(".cash-filter-bank").boundingBox())!;
    expect(popupBox.x).toBeGreaterThanOrEqual(0);
    expect(popupBox.x + popupBox.width).toBeLessThanOrEqual(width);
    expect(popupBox.width).toBeGreaterThanOrEqual(fieldBox.width - 1);
    if (width > 767) expect(popupBox.width).toBeGreaterThan(fieldBox.width);
    await expect(popup.getByTitle(`招商银行 · ${holder} · 6214…1234`, { exact: true })).toBeVisible();
    await expect(popup.getByTitle(`招商银行 · ${holder} · 6214…5678（已关闭）`, { exact: true })).toContainText("已关闭");
    for (const [, number] of accounts) await expect(page.locator("body")).not.toContainText(number);
    await page.screenshot({ path: testInfo.outputPath(`journal-bank-dropdown-${width}.png`), animations: "disabled" });

    // The longest bank name is the worst case for the compact selected value.
    await popup.getByTitle(`重庆农村商业银行 · ${holder} · 0503…0789（停用）`, { exact: true }).click();
    const selected = journal.locator(".cash-filter-bank .ant-select-content");
    await expect(selected).toHaveText("重庆农村商业银行 · 尾号0789");
    await expect(selected).toHaveAttribute("title", `重庆农村商业银行 · ${holder} · 0503…0789（停用）`);
    expect(await fitsWithoutClipping(selected, "重庆农村商业银行 · 尾号0789")).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`journal-bank-selected-${width}.png`), animations: "disabled" });
  });
}
