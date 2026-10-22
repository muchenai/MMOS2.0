import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";

const projectName = "Eval&Insight-RL-task生产项目-包人月-202608028-".repeat(6);
const base = "/api/v1/annotation-projects/";

for (const width of [1440, 390]) {
  test(`output project names stay inside their column and rows open details at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const responses: Record<string, unknown> = {
      [`${base}output-workspace`]: {
        today: "2026-10-22", date_from: "2026-10-22", date_to: "2026-10-22", recent_date_from: "2026-10-08", count: 1,
        items: [{ project_id: 12, project_code: "SYNTH-P012", project_name: projectName,
          customer_name: "超长客户名称".repeat(15), pm_name: "合成项目经理", source_status: "UNCONFIGURED",
          sync_status: "NOT_CONNECTED", source_version: 0, logical_source_id: "", can_view_source: false,
          can_edit_source: false, can_sync: false, can_sync_permission: false, can_view_output: true,
          can_bypass_backfill: false, sync_ready: false, summary: null, latest_job: null,
          incomplete_metrics: null, person_entry_count: 37, pending_quantity: null, last_successful_collection_at: null }],
      },
      [`${base}output-projects/12`]: { project_id: 12, project_code: "SYNTH-P012", project_name: projectName,
        can_view_output: true, can_sync: false, can_bypass_backfill: false, source_status: "UNCONFIGURED",
        source_version: 0, logical_source_id: "", today: "2026-10-22", recent_date_from: "2026-10-08", active_job: null },
      [`${base}projects/12/output-records`]: { count: 0, items: [] },
      [`${base}projects/12/output-jobs`]: { count: 0, items: [] },
      [`${base}projects/12/output-summary`]: { project_id: 12, totals: {}, basis: "DETAIL_ONLY", detail_count: 0, summary_count: 0, error_code: "" },
    };
    await page.route(`**${base}**`, route => {
      const data = responses[new URL(route.request().url()).pathname];
      return route.request().method() === "GET" && data ? route.fulfill({ json: data }) : route.fallback();
    });
    await page.goto("/output-attendance");
    const row = page.getByRole("row").filter({ hasText: "SYNTH-P012" });
    const name = row.locator(".oa-project-name strong");
    await expect(name).toHaveAttribute("title", projectName);
    await expect(row.getByRole("button", { name: projectName, exact: true })).toHaveCount(0);
    const geometry = await name.evaluate(element => {
      const cell = element.closest("td")!;
      const styles = getComputedStyle(element);
      const subtitle = cell.querySelector("small")!;
      const colorReference = document.createElement("span");
      colorReference.style.color = "var(--mmos-text)";
      cell.append(colorReference);
      const normalColor = getComputedStyle(colorReference).color;
      colorReference.remove();
      return { right: element.getBoundingClientRect().right, cellRight: cell.getBoundingClientRect().right,
        subtitleRight: subtitle.getBoundingClientRect().right, clipped: element.scrollWidth > element.clientWidth,
        overflow: styles.overflow, ellipsis: styles.textOverflow, color: styles.color, normalColor,
        documentWidth: document.documentElement.scrollWidth, viewport: innerWidth };
    });
    expect(geometry.right).toBeLessThanOrEqual(geometry.cellRight);
    expect(geometry.subtitleRight).toBeLessThanOrEqual(geometry.cellRight);
    expect(geometry.clipped).toBe(true);
    expect(geometry.overflow).toBe("hidden");
    expect(geometry.ellipsis).toBe("ellipsis");
    expect(geometry.color).toBe(geometry.normalColor);
    expect(geometry.documentWidth).toBeLessThanOrEqual(geometry.viewport + 1);
    await page.screenshot({ path: test.info().outputPath(`output-row-${width}.png`), fullPage: true });
    await row.getByRole("cell", { name: "37", exact: true }).click();
    await expect(page).toHaveURL(/\/outputs\/projects\/12$/);
    await page.getByRole("button", { name: "返回产出收集" }).click();
    await row.focus();
    await row.press("Enter");
    await expect(page).toHaveURL(/\/outputs\/projects\/12$/);
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}
