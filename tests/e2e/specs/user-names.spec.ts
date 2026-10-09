import { expect, test } from "@playwright/test";

test("security audit displays names and keeps user primary keys out of the table", async ({ page }) => {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let body: unknown = { count: 0, items: [] };
    if (path.endsWith("/iam/session")) {
      body = { authenticated: true, configured: true, sso_enabled: true,
        user: { id: 10001, display_name: "管理员姓名", employee_no: "TEST-001",
          permissions: ["audit.view_auditevent"] } };
    } else if (path.endsWith("/capabilities")) {
      body = { permissions_mode: "LEGACY", operations: { "audit.view_auditevent": true }, can_view_projects: true, can_edit_projects: false, manage_all_projects: false,
        can_direct_create_project: false, manage_customers: false, manage_people: false,
        manage_person_links: false, person_id: 1 };
    } else if (path.endsWith("/security-events")) {
      body = { total: 1, items: [{ id: 1, actor_id: 10001, actor_name: "管理员姓名",
        target_user_id: 10002, target_user_name: "员工姓名", action: "access_provisioned",
        outcome: "ok", request_id: null, created_at: "2026-10-08T01:00:00Z" }] };
    }
    await route.fulfill({ json: body });
  });
  await page.goto("/audit");
  const table = page.getByRole("table");
  await expect(table.getByRole("cell", { name: "管理员姓名", exact: true })).toBeVisible();
  await expect(table.getByRole("cell", { name: "员工姓名", exact: true })).toBeVisible();
  await expect(table.getByText("10001", { exact: true })).toHaveCount(0);
  await expect(table.getByText("10002", { exact: true })).toHaveCount(0);
  await expect(table.getByRole("columnheader", { name: "操作人", exact: true })).toBeVisible();
});
