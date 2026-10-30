import { expect, test } from "@playwright/test";

const issue = { code: "missing:attendance_hours", message: "缺少出勤工时" };
const metric = (key: string, label: string, subtotal: string, known_count: number, missing_count: number, unit: string) => ({ key, label, value: null, subtotal, complete: false, known_count, missing_count, unit, issues: [issue] });
const detail = {
  status: "PARTIAL", cutoff: "2026-10-28", pricing_method: "包时",
  source_url: "https://tenant.feishu.cn/sheets/synthetic?sheet=one",
  latest_sync_id: 17, latest_sync_status: "PARTIAL",
  position_attendance: [{ position_name: "AI训练与评测专员", person_count: 1, attendance_hours: "8", attendance_days: "1", known_count: 1, missing_count: 0, complete: true, issues: [] }, { position_name: "项目助理", person_count: 1, attendance_hours: null, attendance_days: null, known_count: 0, missing_count: 1, complete: false, issues: [issue] }],
  metrics: [metric("automatic_quantity", "自动参考量", "294", 47, 14, "小时"), metric("value", "产值", "5547.16981132075471698", 47, 14, "元"), metric("internal_cost", "内部人员成本", "14608.818125", 48, 13, "元"), metric("cost", "成本", "14608.818125", 48, 15, "元")],
  rows: [{ source_id: 1, job_id: 17, date: "2026-10-27", employee_no: "SYN-1", person_name: "合成人员甲", source_kind: "internal", position_name: "AI训练与评测专员", work_type: "有产值质检", attendance_hours: "8", settlement_hours: "7", effective_quantity: null, quantity: "7", unit_price: "20", hourly_cost: "42.94875", value: "132.075471698", cost: "343.59", issues: [] }, { source_id: 2, job_id: 17, date: "2026-10-28", employee_no: "SYN-2", person_name: "合成人员乙", source_kind: "internal", position_name: "项目助理", work_type: "有产值质检", attendance_hours: null, settlement_hours: null, effective_quantity: null, quantity: null, unit_price: "20", hourly_cost: "52.145", value: null, cost: null, issues: [issue] }],
  issues: [{ ...issue, count: 13, source_ids: [2], dates: ["2026-10-28"], job_id: 17 }],
};

test("partial weekly preview exposes known subtotals and auditable rows without submitting", async ({ page }, info) => {
  const writes: string[] = [];
  const pageErrors: string[] = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  await page.route("**/api/**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (!path.startsWith("/api/")) return route.continue();
    if (request.method() !== "GET") {
      writes.push(path);
      return route.fulfill({ status: 500, json: { detail: "Preview must not write" } });
    }
    if (path.endsWith("operations/capabilities")) return route.fulfill({ json: { can_view: true, can_submit: true, can_comment: false, is_finance: false, can_manage_sources: false, can_view_cash: false, can_manage_cash: false, can_supervise: false, scope: "self", current_week_start: "2026-10-23", current_week_end: "2026-10-29" } });
    if (path.endsWith("operations/projects/60/weeks/2026-10-23")) return route.fulfill({ json: {
      id: null, project_id: 60, project_name: "合成质检项目", project_code: "SYN-60", pm_id: 1, pm_name: "合成PM", week_start: "2026-10-23", week_end: "2026-10-29", first_submitted_at: null, confirmation_status: "UNSUBMITTED", calculation_status: "PREVIEW", can_create: true, baseline_version: "MMOS1.0-WEEKLY-20261023-V1", computed_at: "2026-10-28T08:00:00Z", automatic_quantity: null, output_value: null, total_cost: null, profit: null, profit_margin: null, quantity_unit: "小时", reference_unit: "小时", issues: [issue], warnings: [], metrics: [], lookups: { pricing_method: "包时", unit_price: "20" }, calculation_detail: detail,
    } });
    // Operating-view scope does not automatically grant raw output access.
    return route.fulfill({ status: 403, json: { detail: "当前角色无产出原始记录查看权限" } });
  });
  await page.goto("/test/browser/operating-workbench.html?path=/workbench/projects/60/weeks/2026-10-23");
  await expect(page.getByRole("heading", { name: "合成质检项目", exact: true })).toBeVisible();
  await expect(page.getByText(/5,547\.17/).first()).toBeVisible();
  await expect(page.getByText(/14,608\.82/).first()).toBeVisible();
  await expect(page.getByText(/合成人员甲/).first()).toBeVisible();
  await expect(page.getByText(/合成人员乙/).first()).toBeVisible();
  const staffing = page.locator('section').filter({ has: page.getByRole('heading', { name: '内部岗位与出勤', exact: true }) });
  await expect(staffing.getByRole('cell', { name: '项目助理', exact: true })).toBeVisible();
  await expect(staffing.getByText('待补齐 · 缺1条')).toBeVisible();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.waitForLoadState('networkidle');
    await expect(page.getByRole("heading", { name: "合成质检项目", exact: true })).toBeVisible();
    await expect(page.getByText(/合成人员甲/).first()).toBeVisible();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath(`weekly-partial-${width}.png`), fullPage: true });
  }
  expect(writes).toEqual([]);
  expect(pageErrors).toEqual([]);
});
