import { expect, test, type Page } from "@playwright/test";

/** Query strings the harness received for one resource, as plain objects. */
function harnessQueries(page: Page, resource: "receipt" | "receivable") {
  return page.evaluate(kind => (window as unknown as { receiptQueries: string[] }).receiptQueries
    .filter(entry => entry.startsWith(`${kind}:`))
    .map(entry => Object.fromEntries(new URLSearchParams(entry.slice(kind.length + 1)))), resource);
}

// The harness serves synthetic receipts from an in-page fetch stub; no server or database is used.
for (const width of [1440, 390]) {
  test(`receipt ledger keeps one icon search box and filters by status (${width})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/src/test/browser/receipt-search.html");
    const filters = page.getByRole("search", { name: "收款记录筛选" });
    const rows = page.locator(".erp-scroll-list-table tbody tr.ant-table-row");
    await expect(rows).toHaveCount(2);
    await expect(filters.getByRole("searchbox")).toHaveCount(1);
    await expect(page.getByLabel("搜索台账")).toHaveCount(0);
    const search = filters.getByRole("searchbox", { name: "搜索收款记录" });
    await expect(search).toHaveAttribute("placeholder", "项目名称、编号或流水号");
    const icon = filters.getByRole("button", { name: "search" });
    await expect(icon).toBeVisible();
    await expect(icon).not.toHaveText(/搜\s*索/);
    await page.screenshot({ path: testInfo.outputPath(`receipt-filters-${width}.png`), animations: "disabled" });

    await filters.getByRole("combobox", { name: "收款状态" }).click();
    await page.locator(".ant-select-dropdown:visible").getByTitle("已冲销", { exact: true }).click();
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("图像审核项目");
    await expect(rows.first()).toContainText("已冲销");
    expect(new URL(page.url()).searchParams.get("receipt_status")).toBe("REVERSED");
    await page.screenshot({ path: testInfo.outputPath(`receipt-status-reversed-${width}.png`), animations: "disabled" });

    await filters.locator(".ant-select-clear").click();
    await expect(rows).toHaveCount(2);
    await search.fill("BANK-1");
    await icon.click();
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("语音标注项目");
    const queries = await harnessQueries(page, "receipt");
    expect(queries.at(-1)).toMatchObject({ search: "BANK-1", offset: "0" });
    expect(queries.at(-1)).not.toHaveProperty("status");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(errors).toEqual([]);
  });

  test(`receivables keep one icon search box that also matches 发票号 (${width})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/src/test/browser/receipt-search.html");
    await page.getByRole("tab", { name: "应收与逾期", exact: true }).click();
    const filters = page.getByRole("search", { name: "应收与逾期筛选" });
    const rows = page.locator(".erp-scroll-list-table tbody tr.ant-table-row");
    await expect(rows).toHaveCount(2);
    await expect(filters.getByRole("searchbox")).toHaveCount(1);
    await expect(page.getByLabel("搜索台账")).toHaveCount(0);
    const search = filters.getByRole("searchbox", { name: "搜索应收记录" });
    await expect(search).toHaveAttribute("placeholder", "项目名称、编号或发票号");
    const icon = filters.getByRole("button", { name: "search" });
    await expect(icon).toBeVisible();
    await expect(icon).not.toHaveText(/搜\s*索/);
    await page.screenshot({ path: testInfo.outputPath(`receivable-filters-${width}.png`), animations: "disabled" });

    await search.fill("INV-2");
    await icon.click();
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("图像审核项目");
    expect(new URL(page.url()).searchParams.get("receivable_search")).toBe("INV-2");
    expect((await harnessQueries(page, "receivable")).at(-1)).toMatchObject({ search: "INV-2", offset: "0" });
    await search.fill("YY-001");
    await search.press("Enter");
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("语音标注项目");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(errors).toEqual([]);
  });
}
