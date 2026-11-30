import { expect, test } from "@playwright/test";

// The harness serves one synthetic project payment from an in-page fetch stub; no server or database is used.
for (const width of [1440, 390]) {
  test(`project payment approval materials keep key facts and fold technical details (${width})`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/src/test/browser/project-payment-detail.html?detail_tab=approval");
    const application = page.getByRole("region", { name: "申请信息" });
    await expect(application).toBeVisible();
    for (const text of ["项目付款申请：二期外包结算", "3000.00", "审批通过", "未撤销", "申请单付款日期", "2026-11-25", "二期标注外包费用"]) {
      await expect(application.getByText(text, { exact: true })).toBeVisible();
    }
    await expect(application.getByText("202611200001", { exact: true })).toHaveCount(0);
    await expect(page.getByLabel("付款摘要").getByText("202611200001", { exact: true })).toBeVisible();
    await expect(application.getByRole("button", { name: /重新读取/ })).toBeVisible();

    const lines = page.getByRole("region", { name: "付款明细" });
    await expect(lines.getByRole("heading", { name: "付款明细（2 行）" })).toBeVisible();
    await expect(lines.getByText("合成审核项目", { exact: true })).toBeVisible();
    // Amounts stay on one line; narrow screens scroll the table instead of wrapping digits.
    const amount = lines.getByRole("cell", { name: "2000.00", exact: true });
    await amount.scrollIntoViewIfNeeded();
    expect(await amount.evaluate(cell => { const range = document.createRange(); range.selectNodeContents(cell); return range.getClientRects().length; })).toBe(1);
    const project = page.getByRole("region", { name: "项目与成本" });
    for (const text of ["SYNTH-07", "未匹配", "归集失败", "成本归集暂未完成，系统会自动重试。"]) await expect(project.getByText(text, { exact: true })).toBeVisible();
    await expect(page.locator("body")).not.toContainText("part_time_cost_unavailable");

    const attachments = page.getByRole("region", { name: "附件" });
    await expect(attachments.getByText("1. 发佣明细.xlsx", { exact: true })).toBeVisible();
    await expect(attachments.getByText("widget-file-1", { exact: true })).toHaveCount(0);
    await expect(page.getByText("SYNTH-INSTANCE-7", { exact: true })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`approval-materials-${width}.png`), fullPage: true, animations: "disabled" });

    // Feishu attachment coordinates live in the diagnostics panel, not in an expandable attachment row.
    await expect(attachments.getByRole("button", { name: "展开行" })).toHaveCount(0);
    await page.getByText("读取记录与技术信息", { exact: true }).click();
    // Scroll only after the panel's open animation ends, otherwise the tab body scrolls to a still-growing panel.
    await page.waitForFunction(() => !document.querySelector(".ant-motion-collapse"));
    await expect(page.getByText("SYNTH-INSTANCE-7", { exact: true })).toBeVisible();
    const references = page.getByRole("region", { name: "附件引用" });
    await references.getByText("widget-file-1", { exact: true }).scrollIntoViewIfNeeded();
    await expect(references.getByText("widget-file-1", { exact: true })).toBeVisible();
    // The sticky header never scrolls the tab body, so bring the last read-job cell into view.
    const pushed = page.getByText("飞书审批推送", { exact: true });
    await pushed.scrollIntoViewIfNeeded();
    await expect(pushed).toBeInViewport();
    await expect(page.getByRole("columnheader", { name: "触发方式" })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`approval-materials-expanded-${width}.png`), animations: "disabled" });
    expect(errors).toEqual([]);
  });
}

test("a failed read explains that earlier content is kept", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/src/test/browser/project-payment-detail.html?detail_tab=approval&failed=1");
  await expect(page.getByText("本次读取失败，保留上次成功内容。", { exact: true })).toBeVisible();
  await expect(page.getByText("暂时无法读取飞书审批，请稍后重试。", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "申请信息" }).getByText("项目付款申请：二期外包结算", { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("approval-materials-failed.png"), animations: "disabled" });
});
