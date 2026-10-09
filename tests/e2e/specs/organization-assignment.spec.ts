import { expect, test, type Page } from "@playwright/test";

async function authorizeHr(page: Page) {
  await page.route("**/api/v1/approvals/todos/count", (route) =>
    route.fulfill({ json: { count: 0 } }),
  );
  await page.route("**/api/v1/iam/session", (route) =>
    route.fulfill({
      json: {
        authenticated: true,
        configured: true,
        sso_enabled: true,
        user: {
          id: 1,
          display_name: "人事管理员",
          employee_no: "HR001",
          permissions: [],
        },
      },
    }),
  );
  await page.route("**/api/v1/annotation-projects/capabilities", (route) =>
    route.fulfill({
      json: {
        permissions_mode: "LEGACY", operations: {},
        can_view_projects: false,
        can_edit_projects: false,
        manage_all_projects: false,
        manage_customers: false,
        manage_people: true,
        manage_person_links: false,
        manage_assignments: true,
        manage_organization: true,
        manage_directory_sync: true,
        person_id: null,
      },
    }),
  );
}

test("HR administrator can adjust an assignment in the personnel dialog", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/hr/people?**", (route) =>
    route.fulfill({ json: { count: 1, items: [{ person_id: 10, employee_no: "E010", name: "张三", status: "ACTIVE", person_type: "EMPLOYEE", organization_id: null, position_id: null, manager_id: null }] } }),
  );
  await page.route("**/api/v1/organization/departments", (route) =>
    route.fulfill({ json: [{ organization_id: 2, organization_code: "D00002", organization_name: "研发部", parent_id: null, status: "ACTIVE" }] }),
  );
  await page.route("**/api/v1/organization/positions", (route) =>
    route.fulfill({ json: [{ position_id: 3, position_code: "P00003", position_name: "工程师", organization_id: 2, status: "ACTIVE" }] }),
  );
  await page.route((url) => url.pathname === "/api/v1/hr/assignment-options", (route) =>
    route.fulfill({ json: { departments: [{ id: 2, name: "研发部" }], positions: [{ id: 3, name: "工程师" }], managers: [] } }),
  );
  let savedAssignment: unknown;
  await page.route("**/api/v1/hr/people/10/assignments", async (route) => {
    if (route.request().method() === "POST") {
      savedAssignment = route.request().postDataJSON();
      await route.fulfill({ json: { assignment_id: 15 } });
    } else {
      await route.fulfill({ json: { items: [] } });
    }
  });

  await page.goto("/people");
  await page.getByRole("button", { name: "任职管理" }).click();
  const dialog = page.getByRole("dialog", { name: "张三 · 任职管理" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("combobox", { name: "部门" }).click();
  await page.getByTitle("研发部").click();
  await dialog.getByRole("textbox", { name: "变更原因" }).fill("组织调整");
  await dialog.getByRole("button", { name: "保存任职" }).click();
  await expect.poll(() => savedAssignment).toEqual({ organization_id: 2, position_id: null, manager_id: null, reason: "组织调整" });
});

test("first Feishu preview requires an explicit confirmation", async ({ page }) => {
  await authorizeHr(page);
  const batch = {
    id: 5,
    created_at: "2026-09-28T10:00:00Z",
    status: "PREVIEW",
    mode: "INITIAL",
    scope: { department_ids: ["dep-1"], visible_users: 1 },
    summary: { departments: 1, people: 1 },
    error_code: "",
    tenant_key: "tenant-1",
    requested_by_id: 1,
    confirmed_by_id: null,
    confirmed_at: null,
    departments: [{ external_id: "dep-1", parent_external_id: "0", name: "研发部", classification: "NEW", decision: "CREATE", organization_id: null }],
    items: [{ open_id: "ou-1", employee_no: "E010", name: "张三", status: "ACTIVE", job_title: "工程师", department_ids: ["dep-1"], classification: "NEW", decision: "IMPORT", chosen_department_id: "dep-1", chosen_position_id: null, chosen_position_name: "工程师", person_id: null }],
  };
  await page.route("**/api/v1/integrations/feishu/directory/batches", (route) =>
    route.fulfill({ json: [batch] }),
  );
  await page.route("**/api/v1/integrations/feishu/directory/batches/5", (route) =>
    route.fulfill({ json: batch }),
  );
  await page.route("**/api/v1/organization/departments", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/v1/organization/positions", (route) =>
    route.fulfill({ json: [] }),
  );
  let confirmations = 0;
  await page.route("**/api/v1/integrations/feishu/directory/batches/5/confirm", async (route) => {
    confirmations += 1;
    await route.fulfill({ json: { ...batch, status: "CONFIRMED" } });
  });

  await page.goto("/directory-sync");
  await page.getByRole("button", { name: "查看预览" }).click();
  const dialog = page.getByRole("dialog", { name: "导入批次 #5" });
  await expect(dialog.getByText("研发部")).toBeVisible();
  expect(confirmations).toBe(0);
  await dialog.getByRole("button", { name: "确认首次导入" }).click();
  await expect.poll(() => confirmations).toBe(1);
});
