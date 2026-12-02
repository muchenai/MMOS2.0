import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";

const base = "/api/v1/annotation-projects/operations";
for (const width of [1440, 390]) {
  test(`historical trial week keeps its date when submitted at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const preview = {
      id: null, project_id: 12, project_code: "SYNTH-WEEK", project_name: "合成待启动试标项目",
      pm_id: 7, pm_name: "合成经理", week_start: "2026-10-16", week_end: "2026-10-22",
      first_submitted_at: null, confirmation_status: "UNSUBMITTED", calculation_status: "PREVIEW",
      can_create: true, is_backfill: true, baseline_version: "synthetic", computed_at: null,
      automatic_quantity: "8", output_value: "0", total_cost: "240", profit: "-240",
      profit_margin: null, quantity_unit: "小时", reference_unit: "小时", issues: [], warnings: [],
      inclusion_reasons: ["本周有试标记录"], scope_issues: [], lookups: {}, calculation_detail: null,
      metrics: [{ key: "trial_hours", label: "试标出勤工时", section: "operating", unit: "小时", value: "8", complete: true, issues: [] },
        { key: "trial_cost_total", label: "试标成本（已计入总成本）", section: "operating", unit: "元", value: "240", complete: true, issues: [] }],
    };
    const saved = { ...preview, id: 81, first_submitted_at: "2026-10-30T06:00:00Z", updated_at: "2026-10-30T06:00:00Z",
      confirmation_status: "CONFIRMED", calculation_status: "SUCCEEDED", version: 1, comment_version: 0,
      checked_quantity: "", subsidy: "0", extra_cost: "0", deviation: "试标周补报", measures: "核对工时",
      plan_quantity: null, staffing_plan: "", remarks: "", pmo_comment: "", can_edit: true, can_comment: false,
      input_version: 1, calculated_version: 1, financial_summary: null, audit: [] };
    let submissions = 0;
    await page.route(`**${base}/**`, route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path === `${base}/capabilities`) return route.fulfill({ json: {
        can_view: true, can_submit: true, can_comment: false, is_finance: false, can_manage_sources: false,
        can_view_cash: false, can_manage_cash: false, can_supervise: false, scope: "self",
        current_week_start: "2026-10-30", current_week_end: "2026-11-05",
      } });
      if (path === `${base}/projects/12/weeks/2026-10-16`) return route.fulfill({ json: preview });
      if (path === `${base}/reports` && request.method() === "POST") {
        expect(request.postDataJSON()).toMatchObject({ project_id: 12, week_start: "2026-10-16", deviation: "试标周补报" });
        submissions += 1;
        return route.fulfill({ json: saved });
      }
      if (path === `${base}/reports/81`) return route.fulfill({ json: saved });
      return route.fallback();
    });
    await page.goto("/workbench/projects/12/weeks/2026-10-16");
    await expect(page.getByText("本周有试标记录", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "填写周报" }).click();
    const drawer = page.getByRole("dialog", { name: "填写周报" });
    await expect(drawer.getByText(/本次提交归入 2026-10-16 至 2026-10-22/)).toBeInViewport();
    await drawer.getByLabel("关键偏差").fill("试标周补报");
    await drawer.getByLabel("应对措施").fill("核对工时");
    await page.screenshot({ path: test.info().outputPath(`weekly-backfill-${width}.png`), animations: "disabled" });
    await drawer.getByRole("button", { name: "提交周报" }).click();
    await expect(page).toHaveURL(/\/workbench\/reports\/81$/);
    await expect(page.getByText(/2026-10-16 至 2026-10-22/).first()).toBeVisible();
    expect(submissions).toBe(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}
