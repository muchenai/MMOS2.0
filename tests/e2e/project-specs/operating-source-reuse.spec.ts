import { expect, test } from "@playwright/test";

test("reuses upstream sources without another form and remains usable on mobile", async ({ page }, info) => {
  const writes: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) return route.continue();
    if (route.request().method() !== "GET") writes.push(path);
    if (path.endsWith("/options")) return route.fulfill({ json: { projects: [{ id: 3, label: "合成项目" }], companies: [{ id: 1, label: "合成公司" }], person_types: ["兼职"], pricing_methods: ["计件"], normalized_quantity_fields: [], quantity_units: [], raw_quantity_fields: [], external_type_fields: [] } });
    if (path.endsWith("/operating-sources/3")) return route.fulfill({ json: { logical_source_id: "test-source", source_version: 1, present_columns: [], mapping: null, rates: [], monthly_days: [] } });
    throw new Error(`Unexpected request: ${path}`);
  });
  await page.goto("/test/browser/operating-sources.html");
  await page.getByRole("combobox", { name: "选择经营项目" }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("合成项目", { exact: true }).click();
  await expect(page.getByText("test-source", { exact: true })).toBeVisible();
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
  await page.getByRole("button", { name: "查看项目与维护产出来源" }).click();
  await expect(page.getByLabel("跳转目标")).toHaveText("/projects/3");
  expect(writes).toEqual([]);
  expect(errors).toEqual([]);
});
