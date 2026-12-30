import { expect, test } from "@playwright/test";
import { legacyCapabilities, trialFixture, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

test("trial output save failure keeps results locked; saved binding unlocks both results", async ({ page }) => {
  let bound = false;
  let writes = 0;
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === "PUT") {
      expect(path.endsWith("/output-config")).toBe(true);
      writes++;
      if (writes === 1) return route.fulfill({ status: 422, json: { detail: "来源校验失败" } });
      bound = true;
      return route.fulfill({ json: {} });
    }
    const trial = { ...trialFixture, flow_revision: 7, quotation_timing: "DEFERRED_BEFORE_ACCEPTANCE", output_binding_required: true, output_binding_valid: bound, can_configure_output: true, can_record_result: true, can_record_failure: true };
    const json = path.endsWith("/iam/session") ? { authenticated: true, configured: true, user: { id: 1, display_name: "测试PM", employee_no: "TEST001", permissions: [] } }
      : path.endsWith("/capabilities") ? { ...legacyCapabilities, can_view_projects: true, can_edit_projects: true }
      : path.endsWith("/trials") ? { count: 1, items: [{ ...trial, project_name: "产出试标", project_code: "T001" }] }
      : path.endsWith("/output-config") ? { project_id: 1, version: 0, kind: "FEISHU", table_url: "", status: "UNCONFIGURED", can_edit: true, field_mapping: {}, present_columns: [], missing_columns: [] }
      : { count: 0, items: [] };
    return route.fulfill({ json });
  });
  await page.goto("/trials");
  await expect(page.getByRole("button", { name: "试标成功", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "试标失败", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "配置产出表", exact: true }).click();
  await page.getByLabel("飞书产出表格链接", { exact: true }).fill("https://tenant.feishu.cn/sheets/book?sheet=s1");
  await page.getByRole("button", { name: /跳过预览直接保存/ }).click();
  await expect(page.getByText("来源校验失败", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "试标成功", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: /跳过预览直接保存/ }).click();
  await expect(page.getByRole("dialog", { name: "试标产出来源" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "试标成功", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "试标失败", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "试标成功", exact: true }).click();
  await expect(page.getByText("报价时点：延迟报价", { exact: true })).toBeVisible();
});

test("startup management route renders one management form", async ({ page }) => {
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    const json = path.endsWith("/iam/session") ? { authenticated: true, configured: true, user: { id: 1, display_name: "测试PM", employee_no: "TEST001", permissions: [] } }
      : path.endsWith("/capabilities") ? { ...legacyCapabilities, can_view_projects: true }
      : path.endsWith("/projects/7") ? { ...projectFixture, project_id: 7, flow_revision: 7, status: "WAITING_START" }
      : path.endsWith("/startup") ? { project_id: 7, project_version: 1, flow_revision: 7, project_status: "WAITING_START", links: {}, missing_conditions: ["MANAGEMENT"], progression_status: "COMPLETE", can_submit_management: true, can_manage_output: true, can_view_output: true }
      : { count: 0, items: [] };
    return route.fulfill({ json });
  });
  await page.goto("/projects/7/startup/MANAGEMENT");
  await expect(page.getByLabel("项目管理文档链接", { exact: true })).toBeVisible();
  await expect(page.getByLabel("飞书产出表格链接", { exact: true })).toHaveCount(0);
});
