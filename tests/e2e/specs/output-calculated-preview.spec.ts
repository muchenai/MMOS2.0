import { expect, test } from "@playwright/test";
import { pearlBlueApi } from "../fixtures/pearl-blue";
import { legacyCapabilities } from "../../../apps/web-admin/src/test/fixtures";

const base = "/api/v1/annotation-projects/";
for (const width of [1440, 390]) {
  test(`computed sheet preview explains scope and keeps URL after failure at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const guard = await pearlBlueApi(page);
    const url = "https://synthetic.feishu.cn/sheets/doc?sheet=selected";
    let previewCount = 0;
    const responses: Record<string, unknown> = {
      [`${base}attendance/test-clock`]: {
        enabled: false, mode: "DISABLED", active: false, can_manage: false,
        revision: 0, timezone: "Asia/Shanghai",
        real_now: "2026-10-29T00:00:00Z", business_now: "2026-10-29T00:00:00Z", expires_at: null,
      },
      [`${base}capabilities`]: { ...legacyCapabilities, permissions_mode: "GRANULAR", operations: {
        "annotation.view_project_output": true,
        "annotation.view_project_output_configuration": true,
        "annotation.manage_project_output_configuration": true,
      } },
      [`${base}output-workspace`]: {
        today: "2026-10-29", date_from: "2026-10-29", date_to: "2026-10-29",
        recent_date_from: "2026-10-15", count: 1, items: [{
          project_id: 12, project_code: "SYNTH-CALC", project_name: "合成引用项目",
          customer_name: "合成客户", pm_name: "合成经理", source_status: "UNCONFIGURED",
          sync_status: "NOT_CONNECTED", source_version: 0, logical_source_id: "",
          can_view_source: true, can_edit_source: true, can_sync: false,
          can_sync_permission: false, can_view_output: true, can_bypass_backfill: false,
          sync_ready: false, summary: null, latest_job: null, incomplete_metrics: null,
          person_entry_count: 0, pending_quantity: null, last_successful_collection_at: null,
        }],
      },
      [`${base}projects/12/output-config`]: {
        project_id: 12, version: 0, kind: "FEISHU", table_url: url,
        can_edit: true, status: "UNCONFIGURED", field_mapping: {},
        missing_columns: [], present_columns: [], file_id: null, file_name: "", sheet_name: "",
        collection_status: "NOT_CONNECTED", schema_status: "NOT_READ",
        schema_error_code: "", sync_ready: false,
      },
    };
    await page.route(`**${base}**`, route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path === `${base}projects/12/output-config/preview` && request.method() === "POST") {
        expect(request.postDataJSON().table_url).toBe(url);
        previewCount += 1;
        return previewCount === 1
          ? route.fulfill({ json: { read_mode: "CALCULATED", actual_columns: ["工号", "日期", "项目名称"],
            canonical_columns: ["工号", "日期", "项目名称"], mapped_columns: ["工号", "日期", "项目名称"],
            missing_columns: [], field_mapping: {}, suggested_mapping: {} } })
          : route.fulfill({ status: 422, json: { detail: "公式计算结果未完整返回，已停止同步并保留历史数据" } });
      }
      return request.method() === "GET" && responses[path]
        ? route.fulfill({ json: responses[path] }) : route.fallback();
    });
    await page.goto("/output-attendance");
    await page.getByRole("button", { name: "配置产出表", exact: true }).click();
    const modal = page.getByRole("dialog", { name: "产出来源配置" });
    await modal.getByRole("button", { name: "下一步：预览字段", exact: true }).click();
    await expect(modal.getByText("公式引用表 · 读取当前子表计算结果")).toBeVisible();
    await expect(modal.getByText("同步时校验完整计算结果，读取失败保留历史记录。")).toBeVisible();
    await expect(modal.getByRole("button", { name: "重新预览" })).not.toHaveClass(/ant-btn-loading/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`calculated-preview-${width}.png`) });
    await modal.getByRole("button", { name: "重新预览" }).click();
    await expect(modal.getByText("公式计算结果未完整返回，已停止同步并保留历史数据")).toBeVisible();
    await modal.getByRole("button", { name: "上一步：修改来源", exact: true }).click();
    await expect(modal.getByLabel("飞书产出表格链接")).toHaveValue(url);
    expect(previewCount).toBe(2);
    expect(guard.unexpected).toEqual([]);
    expect(guard.errors).toEqual([]);
  });
}
