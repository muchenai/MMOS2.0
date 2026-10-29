import { expect, test } from "@playwright/test";

test("annual review requires acknowledgement, preserves manual provenance and fits mobile", async ({ page }, info) => {
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  const unexpected: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = `${year}-${month}-01`;
  const digest = "a".repeat(64);
  const source = `https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/${year}.json`;
  const automatic = { id: 2, company_id: 1, day: `${year}-${month}-02`, is_working_day: false, version: 1, source: "HOLIDAY_CN", category: "HOLIDAY", holiday_name: "国庆节", digest, source_url: source };
  const manual = { id: 1, company_id: 1, day, is_working_day: true, version: 3, source: "MANUAL", category: "MANUAL", holiday_name: "", digest: "", source_url: "" };
  let applied = false;
  await page.route("**/api/**", async (route) => {
    const request = route.request(); const url = new URL(request.url()); const path = url.pathname;
    if (!path.startsWith("/api/")) return route.continue();
    const respond = (data: unknown) => route.fulfill({ status: 200, json: data });
    if (request.method() !== "GET") writes.push({ path, body: request.postDataJSON() as Record<string, unknown> });
    if (path.endsWith("/annual/preview")) return respond({ company_id: 1, year, token: "browser-signed-preview", digest, source_url: source, papers: ["https://www.gov.cn/paper"], fetched_at: now.toISOString(), checked_at: now.toISOString(), expires_at: "2100-01-01T00:00:00Z", changed_count: 1, manual_count: 1, protected_count: 1, historical_effects: true, affected_months: [`${year}-${month}`], changes: [{ day: automatic.day, previous: null, previous_version: null, is_working_day: false, category: "HOLIDAY", holiday_name: "国庆节", protected: true, financial: true }] });
    if (path.endsWith("/annual/apply")) { applied = true; return respond({ changed_count: 1, pending_count: 0, affected_months: [`${year}-${month}`], digest }); }
    if (path.endsWith("/sync-policy")) return respond({ company_id: 1, enabled: false, version: 0, granted_by_id: null, scheduler_enabled: false, year_status: {} });
    if (path.endsWith("/calendar-days")) return respond({ items: applied ? [manual, automatic] : [manual], missing_days: [] });
    unexpected.push(`${request.method()} ${path}`);
    return route.fulfill({ status: 500, json: { detail: "Unmocked API blocked" } });
  });
  await page.goto("/test/browser/company-calendar.html");
  await page.getByRole("combobox", { name: "日历所属公司" }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("浏览器合成公司", { exact: true }).click();
  await expect(page.getByRole("checkbox", { name: `选择 ${day}` })).toBeVisible();
  expect(writes).toEqual([]);
  await page.getByRole("button", { name: "预览年度日历", exact: true }).click();
  await expect(page.getByText("第三方辅助来源：holiday-cn")).toBeVisible();
  const apply = page.getByRole("button", { name: "确认应用年度日历", exact: true });
  await expect(apply).toBeDisabled();
  await page.getByRole("checkbox", { name: /我确认历史日期及当前月份/ }).check();
  await expect(apply).toBeEnabled();
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath(`calendar-preview-${width}.png`), fullPage: true });
  }
  await apply.click();
  await expect(page.getByText("已应用 1 天，相关月份计算已标记更新")).toBeVisible();
  await expect(page.getByRole("link", { name: "自动 · aaaaaaaa" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: `选择 ${day}` })).toBeVisible();
  expect(writes[1]).toEqual({ path: "/api/v1/organization/calendar-days/annual/apply", body: { company_id: 1, token: "browser-signed-preview", confirm_history: true } });
  expect(unexpected).toEqual([]); expect(errors).toEqual([]);
});
