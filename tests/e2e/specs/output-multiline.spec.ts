import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";

const base = "/api/v1/annotation-projects/";
for (const width of [1440, 390]) {
  test(`same-day output rows retain project and support notes at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const items = ["常规任务", "支援任务"].map((note, index) => ({
      id: index + 1, project_id: 12, person_key: "person:7", employee_no: "SYNTH-007",
      person_name: "合成人员", person_type: "内部", work_date: "2026-10-29",
      work_type: "有产值质检", subproject_identifier: "", record_kind: "DETAIL",
      parent_record_key: "", confirmation_status: "待确认",
      normalized_fields: { 出勤工时: "4", 项目名称: "金融质检", 备注: note },
      missing_columns: [], source_record_key: `m2:synthetic-${index}`, logical_source_id: "current",
      updated_at: "2026-10-29T10:00:00+08:00",
    }));
    const responses: Record<string, unknown> = {
      [`${base}output-projects/12`]: { project_id: 12, project_code: "SYNTH-P012",
        project_name: "合成多条产出项目", can_view_output: true, can_sync: false,
        can_bypass_backfill: false, source_status: "CONFIGURED", source_version: 1,
        logical_source_id: "current", today: "2026-10-29", recent_date_from: "2026-10-15", active_job: null },
      [`${base}projects/12/output-records`]: { count: 2, items },
      [`${base}projects/12/output-jobs`]: { count: 0, items: [] },
      [`${base}projects/12/output-summary`]: { project_id: 12, totals: { attendance_hours: "8" },
        basis: "DETAIL_ONLY", detail_count: 2, summary_count: 0, error_code: "" },
      [`${base}output-workspace`]: { items: [{ project_id: 12, incomplete_metrics: [] }] },
    };
    await page.route(`**${base}**`, route => {
      const response = responses[new URL(route.request().url()).pathname];
      return route.request().method() === "GET" && response
        ? route.fulfill({ json: response }) : route.fallback();
    });
    await page.goto("/outputs/projects/12");
    const rows = page.getByRole("row").filter({ hasText: "SYNTH-007" });
    await expect(rows).toHaveCount(2);
    await expect(rows.first().getByText("金融质检", { exact: true })).toBeAttached();
    await expect(rows.last().getByText("支援任务", { exact: true })).toBeAttached();
    await rows.last().getByRole("button", { name: "全部字段" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("支援任务", { exact: true })).toBeVisible();
    await expect(dialog.getByText("金融质检", { exact: true })).toBeVisible();
    await dialog.getByText("支援任务", { exact: true }).scrollIntoViewIfNeeded();
    await expect(dialog.getByText("支援任务", { exact: true })).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`output-multiline-${width}.png`), animations: "disabled" });
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}
