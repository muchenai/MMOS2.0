import { expect, test } from "@playwright/test";
import { projectMetricsFixture } from "../../../apps/web-admin/src/test/projectMetricsFixture";

for (const width of [1280, 390]) test(`project metrics filter, attendance and manual sync at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  let synced = false;
  const recordQueries: URLSearchParams[] = [];
  await page.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const data = structuredClone(projectMetricsFixture);
    if (url.pathname.endsWith("/metrics")) {
      data.month = url.searchParams.get("attendance_month") || data.month;
      const [year, month] = data.month.split("-").map(Number);
      data.date_from = `${data.month}-01`;
      data.date_to = `${data.month}-${new Date(Date.UTC(year, month, 0)).getUTCDate()}`;
      data.output!.metrics.total_output.value = synced ? "22" : "10";
      return route.fulfill({ json: data });
    }
    if (url.pathname.endsWith("/output-records")) { recordQueries.push(url.searchParams); return route.fulfill({ json: { count: 0, items: [] } }); }
    if (url.pathname.endsWith("/effective")) return route.fulfill({ json: { count: 1, items: [{ id: 1, name: "人员甲", role: "PM", values: { attendance_days: "10" }, effective_at: "2026-10-26T01:00:00Z" }] } });
    if (url.pathname.endsWith("/output-projects/7")) return route.fulfill({ json: { project_id: 7, project_name: "合成项目", can_sync: true, source_status: "CONFIGURED", source_version: 1, logical_source_id: "source-1", today: "2026-10-26", recent_date_from: "2026-10-12", active_job: null, can_bypass_backfill: true } });
    if (url.pathname.endsWith("/output-sync-requests")) { synced = true; return route.fulfill({ json: { id: 1, status: "QUEUED" } }); }
    return route.fulfill({ status: 404, json: { detail: "Unexpected test request" } });
  });
  await page.goto("/src/test/browser/project-metrics.html");
  await expect(page.getByRole("heading", { name: "总产量", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "人力投入" })).toBeVisible();
  const dates = page.getByRole("textbox", { name: "产出日期范围" });
  await dates.first().fill("2026-09-01");
  await dates.first().press("Enter");
  await dates.last().fill("2026-09-30");
  await dates.last().press("Enter");
  await expect.poll(() => recordQueries.some(query => query.get("date_from") === "2026-09-01" && query.get("date_to") === "2026-09-30")).toBe(true);
  await page.getByRole("combobox", { name: "产出确认状态" }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: /^已确认$/ }).click();
  await expect.poll(() => recordQueries.some(query => query.get("confirmation_status") === "已确认" && query.get("logical_source_id") === "source-1")).toBe(true);
  await page.goto("/src/test/browser/project-metrics.html?view=attendance");
  await expect(page.getByRole("textbox", { name: "出勤月份" })).toBeVisible();
  await expect(page.getByText("人员甲", { exact: true })).toBeVisible();
  await page.goto("/src/test/browser/project-metrics.html");
  await page.getByRole("button", { name: "手动同步产出", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByLabel("开始日期", { exact: true }).fill("2026-10-20");
  await page.getByLabel("结束日期", { exact: true }).fill("2026-10-26");
  await page.getByRole("dialog").getByRole("button", { name: /同步|提交/ }).last().click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("22", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
