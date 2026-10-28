import { expect, test } from "@playwright/test";

test("reuses upstream sources without another form and remains usable on mobile", async ({ page }, info) => {
  const writes: string[] = [];
  const errors: string[] = [];
  const rate = { id: 2, project_id: 3, person_type: "兼职", pricing_method: "计件", effective_from: "2026-10-01", unit_rate: "1.25", version: 1 };
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) return route.continue();
    if (route.request().method() !== "GET") writes.push(path);
    if (path.endsWith("/operating-sources/3/rates")) {
      const body = route.request().postDataJSON();
      expect(body).toMatchObject({ version: 1, unit_rate: "1.50", person_type: "兼职", pricing_method: "计件", effective_from: "2026-10-01" });
      rate.unit_rate = body.unit_rate; rate.version = 2;
      return route.fulfill({ json: rate });
    }
    if (path.endsWith("/options")) return route.fulfill({ json: { projects: [{ id: 3, label: "合成项目" }], companies: [{ id: 1, label: "合成公司" }], person_types: ["兼职"], pricing_methods: ["计件"] } });
    if (path.endsWith("/operating-sources/3")) return route.fulfill({ json: { can_manage: true, approved_quote: { id: 4, pricing_method: "包月", unit_price: "3000.000000" }, person_types: ["兼职"], pricing_methods: ["计件", "包月"], logical_source_id: "test-source", source_version: 1, present_columns: [], rates: [rate], monthly_days: [] } });
    throw new Error(`Unexpected request: ${path}`);
  });
  await page.goto("/test/browser/operating-sources.html");
  await expect(page.getByText("3000.000000", { exact: true })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "选择经营项目" })).toHaveCount(0);
  await expect(page.locator(".ant-select-dropdown:visible")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "保存来源映射" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "复核历史口径" })).toHaveCount(0);
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => ({
      width: window.innerWidth, scroll: document.documentElement.scrollWidth,
      overflow: [...document.querySelectorAll("main > *, .ant-tabs, .ant-card")].filter(el => el.getBoundingClientRect().right > window.innerWidth).map(el => el.className),
    }))).toMatchObject({ width, scroll: width, overflow: [] });
    await page.screenshot({ path: info.outputPath(`sources-${width}.png`), fullPage: true });
  }
  await page.getByRole("button", { name: "查看报价" }).click();
  await expect(page.getByLabel("跳转目标")).toHaveText("/quotations/3");
  expect(writes).toEqual([]);
  await page.getByRole("button", { name: "修改费率" }).click();
  await page.getByLabel("外包单价").fill("1.50");
  await page.getByRole("button", { name: "保存费率" }).click();
  await expect(page.getByText("已保存，相关经营结果已进入重算队列")).toBeVisible();
  await expect(page.getByText("1.50", { exact: true })).toBeVisible();
  expect(writes).toEqual(["/api/v1/annotation-projects/operating-sources/3/rates"]);
  expect(errors).toEqual([]);
});
