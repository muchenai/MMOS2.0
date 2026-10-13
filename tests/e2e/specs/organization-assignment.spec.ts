import { expect, test, type Page } from "@playwright/test";

test("company position form uses one fixed company and never sends a department", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", (route) => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: {
      "organization.view_departments": true, "organization.view_positions": true,
      "organization.create_position": true,
    }, manage_organization: false,
  } }));
  await page.route("**/api/v1/organization/departments", (route) => route.fulfill({ json: [{
    organization_id: 2, organization_code: "D2", organization_name: "研发部", organization_type: "DEPARTMENT",
    company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", parent_id: 1, version: 0, status: "ACTIVE",
  }] }));
  await page.route("**/api/v1/organization/department-options", (route) => route.fulfill({ json: [{
    id: 1, name: "重庆沐晨人工智能科技有限公司", company_id: 1, kind: "COMPANY", version: 0,
  }] }));
  let submitted: unknown;
  await page.route("**/api/v1/organization/positions", (route) => {
    if (route.request().method() === "POST") {
      submitted = route.request().postDataJSON();
      return route.fulfill({ json: { position_id: 3, company_id: 1, position_name: "工程师", version: 0, status: "ACTIVE" } });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto("/organization");
  await expect(page.getByRole("tree")).toContainText("研发部");
  await page.getByRole("button", { name: "新建职位" }).click();
  const dialog = page.getByRole("dialog", { name: "新建职位" });
  await expect(dialog.getByText("重庆沐晨人工智能科技有限公司")).toBeVisible();
  await expect(dialog.getByLabel("所属部门")).toHaveCount(0);
  await dialog.getByLabel("职位名称").fill("工程师");
  await dialog.getByRole("button", { name: /^保\s*存$/ }).click();
  await expect.poll(() => submitted).toEqual({ name: "工程师", company_id: 1, status: "ACTIVE" });
  await expect(dialog).toHaveCount(0);
});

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

test("scoped department creation uses action options without disclosing the company root", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", (route) => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: {
      "organization.view_departments": true, "organization.create_department": true,
    },
  } }));
  await page.route("**/api/v1/organization/departments", (route) => {
    if (route.request().method() === "POST") return route.fulfill({ json: { organization_id: 12 } });
    return route.fulfill({ json: [{ organization_id: 9, organization_code: "D9", organization_name: "授权部门",
      parent_id: 2, company_id: 1, status: "ACTIVE", version: 0 }] });
  });
  let operation: string | null = null;
  await page.route((url) => url.pathname === "/api/v1/organization/department-options", (route) => {
    operation = new URL(route.request().url()).searchParams.get("operation");
    return route.fulfill({ json: [{ id: 9, name: "授权部门", company_id: 1, kind: "DEPARTMENT", version: 0 }] });
  });
  await page.goto("/organization");
  await expect(page.getByRole("tree")).toContainText("授权部门");
  await page.getByRole("button", { name: "新建部门" }).click();
  const dialog = page.getByRole("dialog", { name: "新建部门" });
  await dialog.getByLabel("部门名称").fill("下级小组");
  await expect(dialog.getByLabel("上级部门").locator("..", { has: page.locator("input") })).toBeVisible();
  expect(operation).toBe("create_department");
  const submitted = page.waitForRequest((req) => req.method() === "POST" && new URL(req.url()).pathname === "/api/v1/organization/departments");
  await dialog.getByRole("button", { name: /^保\s*存$/ }).click();
  expect((await submitted).postDataJSON()).toEqual({ name: "下级小组", company_id: 1, parent_id: 9, status: "ACTIVE" });
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "职位" })).toHaveCount(0);
});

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
    route.fulfill({ json: { company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", assignment_version: 0,
      departments: [{ id: 2, name: "研发部", code: "D2", version: 1 }], positions: [{ id: 3, name: "工程师", code: "P3", version: 1 }], managers: [] } }),
  );
  let previewCommand: unknown;
  await page.route("**/api/v1/hr/people/10/assignments/preview", (route) => {
    previewCommand = route.request().postDataJSON();
    return route.fulfill({ json: { person_id: 10, assignment_version: 0, authorization_revision: 1, preview_token: "signed-preview",
      before: { company_id: null, department_id: null, position_id: null, manager_id: null },
      after: { company_id: 1, department_id: 2, position_id: null, manager_id: null },
      operations_before: [], operations_after: [], potential_permissions: [], login_ready: false,
    } });
  });
  let savedAssignment: unknown;
  await page.route("**/api/v1/hr/people/10/assignments", async (route) => {
    if (route.request().method() === "POST") {
      savedAssignment = route.request().postDataJSON();
      await route.fulfill({ json: { assignment_id: 15, company_id: 1, department_id: 2, position_id: null, manager_id: null,
        effective_from: "2026-10-10", effective_to: null, status: "ACTIVE", changed_by_id: 1, change_reason: "组织调整", result_version: 1 } });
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
  await dialog.getByRole("button", { name: "预览变更影响" }).click();
  await expect(dialog.getByText("确认任职变更影响")).toBeVisible();
  expect(savedAssignment).toBeUndefined();
  await dialog.getByRole("button", { name: "确认变更" }).click();
  const command = { company_id: 1, department_id: 2, position_id: null, manager_id: null, expected_version: 0, idempotency_key: expect.any(String), reason: "组织调整" };
  expect(previewCommand).toEqual(command);
  await expect.poll(() => savedAssignment).toEqual({ ...command, preview_token: "signed-preview" });
});

test("old Feishu preview confirmation fails closed during the upgrade", async ({ page }) => {
  await authorizeHr(page);
  await page.route("**/api/v1/annotation-projects/capabilities", route => route.fulfill({ json: {
    permissions_mode: "GRANULAR", operations: { "integration.view_sync": true, "integration.confirm_import": true },
  } }));
  await page.route("**/api/v1/integrations/feishu/configs", route => route.fulfill({ json: [{
    id: 1, version: 1, company_name: "合成公司", tenant_key: "tenant-1", read_enabled: true,
    authority_mode: "INITIALIZING", can_confirm_import: true, can_manage_mapping: false,
  }] }));
  const batch = {
    id: 5,
    created_at: "2026-09-28T10:00:00Z",
    status: "PREVIEW",
    mode: "INITIAL",
    schema_version: 1,
    version: 1,
    read_only: true,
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
  await page.route(/\/api\/v1\/integrations\/feishu\/directory\/batches(?:\?.*)?$/, (route) =>
    route.fulfill({ json: [batch] }),
  );
  await page.route("**/api/v1/integrations/feishu/directory/batches/5", (route) =>
    route.fulfill({ json: batch }),
  );
  await page.route(/\/api\/v1\/integrations\/feishu\/directory\/batches\/5\/items(?:\?.*)?$/, route => route.fulfill({ json: { items: [], total: 0 } }));
  await page.route("**/api/v1/organization/departments", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/v1/organization/positions", (route) =>
    route.fulfill({ json: [] }),
  );
  let confirmations = 0;
  await page.route("**/api/v1/integrations/feishu/directory/batches/5/confirm", async (route) => {
    confirmations += 1;
    await route.fulfill({ status: 503, json: { detail: "通讯录导入确认升级中，请勿使用旧批次写入人员或任职" } });
  });

  await page.goto("/directory-sync");
  await page.getByRole("button", { name: "查看批次" }).click();
  const dialog = page.getByRole("dialog", { name: "同步批次 #5" });
  await expect(dialog.getByText("历史批次仅查看安全元数据，不提供旧 JSON 编辑或执行入口。")).toBeVisible();
  await expect(dialog.getByText("张三", { exact: true })).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "检查导入准备" })).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: /确认.*导入/ })).toHaveCount(0);
  expect(confirmations).toBe(0);
  await expect(dialog).toBeVisible();
});
