import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";

const projectName = "Eval&Insight-RL-task生产项目-包人月-202608028-".repeat(6);
const base = "/api/v1/annotation-projects/";

for (const width of [1440, 390]) {
  test(`output project names stay inside their column and rows open details at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const workspaceReads: URL[] = [];
    const responses: Record<string, unknown> = {
      [`${base}attendance/test-clock`]: {
        enabled: false, mode: "DISABLED", active: false, can_manage: false,
        revision: 0, timezone: "Asia/Shanghai",
        real_now: "2026-10-22T00:00:00Z", business_now: "2026-10-22T00:00:00Z", expires_at: null,
      },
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
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/output-workspace")) workspaceReads.push(url);
      const data = responses[url.pathname];
      return route.request().method() === "GET" && data ? route.fulfill({ json: data }) : route.fallback();
    });
    await page.goto("/output-attendance");
    const row = page.getByRole("row").filter({ hasText: "SYNTH-P012" });
    const name = row.locator(".commercial-project-text strong");
    await expect(name).toHaveText(projectName);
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
    await row.locator(".commercial-project-link").hover();
    await expect(page.getByRole("tooltip")).toContainText(projectName);
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    // LAN HTTP has no Clipboard API; exercise the real browser copy fallback.
    if (width === 390) await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined }));
    await row.getByRole("button", { name: "复制项目名称" }).click();
    await expect(row.getByRole("status")).toHaveText("已复制");
    if (width === 390) await page.evaluate(() => Reflect.deleteProperty(navigator, "clipboard"));
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(projectName);
    await expect(page.getByRole("region", { name: "项目全名" })).toHaveCount(0);
    const search = page.getByRole("searchbox", { name: "产出项目搜索" });
    await search.fill("合成搜索");
    await search.press("Enter");
    await expect(page.getByRole("button", { name: "清除条件" })).toBeVisible();
    await expect(row).toBeVisible();
    await page.getByRole("combobox", { name: "来源状态筛选" }).click();
    await page.locator(".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option-content").getByText("未配置", { exact: true }).click();
    await expect.poll(() => workspaceReads.some(u => u.searchParams.get("source_status") === "UNCONFIGURED")).toBe(true);
    await page.getByRole("combobox", { name: "同步状态筛选" }).click();
    await page.locator(".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option-content").getByText("已完成", { exact: true }).click();
    await expect.poll(() => workspaceReads.some(u => u.searchParams.get("source_status") === "UNCONFIGURED" && u.searchParams.get("sync_status") === "SUCCEEDED")).toBe(true);
    await page.getByRole("textbox", { name: "产出日期范围" }).first().click();
    if (width < 768) {
      const calendar = page.locator(".mmos-date-range-popup .ant-picker-panel-container");
      expect(await calendar.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
      await page.screenshot({ path: test.info().outputPath("output-calendar-mobile.png"), animations: "disabled" });
    }
    await page.getByText("昨天", { exact: true }).click();
    await expect.poll(() => workspaceReads.some(u =>
      u.searchParams.get("source_status") === "UNCONFIGURED"
      && u.searchParams.get("sync_status") === "SUCCEEDED"
      && u.searchParams.get("date_from") === "2026-10-21",
    )).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`output-row-${width}.png`), fullPage: true, animations: "disabled" });
    await row.getByRole("cell", { name: "37", exact: true }).click();
    await expect(page).toHaveURL(/\/outputs\/projects\/12$/);
    // The detail page also reads the workspace with dates. Wait for that read to finish
    // before counting the requests made by the restored list.
    const returnButton = page.getByRole("button", { name: "返回产出收集" });
    await expect(returnButton).toBeVisible();
    const beforeReturn = workspaceReads.length;
    await returnButton.click();
    await expect(search).toHaveValue("合成搜索");
    await expect(page.getByRole("textbox", { name: "产出日期范围" }).first()).toHaveValue("2026-10-21");
    const restoredRead = () => workspaceReads.slice(beforeReturn).find(u => u.searchParams.has("date_from"));
    await expect.poll(() => restoredRead()?.searchParams.get("source_status")).toBe("UNCONFIGURED");
    expect(restoredRead()?.searchParams.get("sync_status")).toBe("SUCCEEDED");
    expect(restoredRead()?.searchParams.get("date_from")).toBe("2026-10-21");
    await row.focus();
    await row.press("Enter");
    await expect(page).toHaveURL(/\/outputs\/projects\/12$/);
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}
