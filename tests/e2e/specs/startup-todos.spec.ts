import { expect, test } from "@playwright/test";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";

for (const width of [1440, 390]) {
  test(`PM opens missing startup material from personal inbox (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    let saved = false;
    await page.route("**/api/v1/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (route.request().method() === "POST") {
        if (!path.endsWith("/startup/links")) return route.fulfill({ status: 405, json: {} });
        const body = route.request().postDataJSON();
        expect(body.kind).toBe("OUTPUT");
        expect(body.url).toBe("https://example.com/output");
        saved = true;
      }
      const detail = {
        project_id: 7, project_version: saved ? 5 : 4, flow_revision: 7,
        project_status: "WAITING_START", first_started_at: null,
        links: saved ? { OUTPUT: { url: "https://example.com/output", submitted_at: "2026-10-26T10:00:00Z", submitted_by_id: 1 } } : {},
        missing_conditions: saved ? ["MANAGEMENT"] : ["MANAGEMENT", "OUTPUT"],
        progression_status: "COMPLETE", can_submit: true,
      };
      const json = path.endsWith("/iam/session")
        ? { authenticated: true, configured: true, user: { id: 1, display_name: "测试PM", employee_no: "TEST001", permissions: [] } }
        : path.endsWith("/capabilities") ? { ...legacyCapabilities, can_view_projects: true, can_edit_projects: true }
        : path.endsWith("/todos/count") ? { count: saved ? 1 : 2 }
        : path.endsWith("/project-work-items") ? { count: 1, items: [{
          id: 3, project_id: 7, project_code: "C007", project_name: "启动测试",
          kind: "STARTUP_OUTPUT", title: "提交产出表链接", status: "OPEN",
          created_at: "2026-10-26T10:00:00Z", completed_at: null, target_url: "/projects/7/startup/OUTPUT",
        }] }
        : /\/startup(?:\/links)?$/.test(path) ? detail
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
    const input = page.getByLabel("产出表链接", { exact: true });
    await expect(input).toBeFocused();
    await input.fill("https://example.com/output");
    await page.getByRole("button", { name: "保存产出表", exact: true }).click();
    await expect(page.getByRole("button", { name: "待办，1 项待处理" })).toBeVisible();
    await expect(page.getByText("待完成：项目管理表", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}
