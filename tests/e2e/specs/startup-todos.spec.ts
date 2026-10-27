import { expect, test } from "@playwright/test";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

for (const width of [1440, 390]) {
  test(`PM opens missing startup material from personal inbox (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    let saved = false;
    await page.route("**/api/v1/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (route.request().method() === "POST") {
        if (!path.endsWith("/output-config/source-options")) return route.fulfill({ status: 405, json: {} });
        return route.fulfill({ json: { options: [
          { label: "标注产出", canonical_url: "https://tenant.feishu.cn/sheets/book?sheet=output", resource_kind: "SHEETS", document_id: "book", table_id: "output", view_id: "" },
          { label: "质检产出", canonical_url: "https://tenant.feishu.cn/sheets/book?sheet=quality", resource_kind: "SHEETS", document_id: "book", table_id: "quality", view_id: "" },
        ] } });
      }
      if (route.request().method() === "PUT") {
        expect(path.endsWith("/output-config")).toBe(true);
        const body = route.request().postDataJSON();
        expect(body.kind).toBe("FEISHU");
        expect(body.table_url).toBe("https://tenant.feishu.cn/sheets/book?sheet=quality");
        expect(body.version).toBe(0);
        saved = true;
      }
      const detail = {
        project_id: 7, project_version: saved ? 5 : 4, flow_revision: 7,
        project_status: "WAITING_START", first_started_at: null,
        links: saved ? { OUTPUT: { url: "https://tenant.feishu.cn/sheets/book?sheet=quality", submitted_at: "2026-10-26T10:00:00Z", submitted_by_id: 1, validated: true } } : {},
        missing_conditions: saved ? ["MANAGEMENT"] : ["MANAGEMENT", "OUTPUT"],
        progression_status: "COMPLETE", can_submit: true, can_submit_management: true, can_manage_output: true,
      };
      const json = path.endsWith("/iam/session")
        ? { authenticated: true, configured: true, user: { id: 1, display_name: "测试PM", employee_no: "TEST001", permissions: [] } }
        : path.endsWith("/capabilities") ? { ...legacyCapabilities, can_view_projects: true, can_edit_projects: true }
        : path.endsWith("/todos/count") ? { count: saved ? 1 : 2 }
        : path.endsWith("/project-work-items") ? { count: 1, items: [{
          id: 3, project_id: 7, project_code: "C007", project_name: "启动测试",
          kind: "STARTUP_OUTPUT", title: "配置产出表", status: "OPEN",
          created_at: "2026-10-26T10:00:00Z", completed_at: null, target_url: "/projects/7/startup/OUTPUT",
        }] }
        : /\/startup(?:\/links)?$/.test(path) ? detail
        : path.endsWith("/output-config") ? { project_id: 7, version: saved ? 1 : 0, table_url: saved ? "https://tenant.feishu.cn/sheets/book?sheet=quality" : "", kind: "FEISHU", status: saved ? "CONFIGURED" : "UNCONFIGURED", can_edit: true, present_columns: ["日期", "工号"], missing_columns: [], field_mapping: {}, validated_at: saved ? "2026-10-26T10:00:00Z" : null }
        : path.endsWith("/projects/7") ? { ...projectFixture, project_id: 7, flow_revision: 7, status: "WAITING_START" }
        : { count: 0, items: [] };
      await route.fulfill({ json });
    });
    await page.goto("/todos");
    await expect(page.getByRole("button", { name: "待办，2 项待处理" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.getByRole("button", { name: "去填写", exact: true }).click();
    await expect(page).toHaveURL(/\/projects\/7\/startup\/OUTPUT$/);
    await expect(page.getByRole("tab", { name: "文档与附件", exact: true })).toHaveAttribute("aria-selected", "true");
    const input = page.getByLabel("飞书产出表格链接", { exact: true });
    await expect(input).toBeFocused();
    await input.fill("https://tenant.feishu.cn/sheets/book");
    await page.getByRole("button", { name: "读取子表或视图", exact: true }).click();
    await page.getByLabel("选择子表或视图", { exact: true }).click();
    await page.getByText("质检产出", { exact: true }).click();
    await page.getByRole("button", { name: "保存产出配置", exact: true }).click();
    await expect(page.getByRole("button", { name: "待办，1 项待处理" })).toBeVisible();
    await expect(page.getByText("待完成：项目管理表", { exact: true })).toBeVisible();
    await expect(page.getByText("https://tenant.feishu.cn/sheets/book?sheet=quality", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}
