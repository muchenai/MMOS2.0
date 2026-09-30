import { expect, test } from "@playwright/test";

test("administrator selects grouped role permissions and previews before saving", async ({ page }, testInfo) => {
  const catalog = [
    { code: "annotation.view_project", name: "查看本人项目", module: "annotation", supported_scopes: ["self", "all"], integration_status: "integrated" },
    { code: "annotation.change_project", name: "编辑本人项目", module: "annotation", supported_scopes: ["self", "all"], integration_status: "integrated" },
    { code: "annotation.manage_customers", name: "管理客户", module: "annotation", supported_scopes: ["all"], integration_status: "integrated" },
    { code: "annotation.view_settlement", name: "查看开票回款进度", module: "annotation", supported_scopes: ["self", "all"], integration_status: "integrated" },
    { code: "hr.manage_people", name: "维护人员", module: "hr", supported_scopes: ["all"], integration_status: "pending" },
    { code: "organization.manage_structure", name: "维护组织职位", module: "organization", supported_scopes: ["all"], integration_status: "pending" },
    { code: "iam.view_permission_management", name: "查看权限配置", module: "iam", supported_scopes: ["all"], integration_status: "pending" },
    { code: "audit.view_auditevent", name: "查看本人安全日志", module: "audit", supported_scopes: ["self", "all"], integration_status: "pending" },
  ];
  let saved: { permission_codes?: string[]; preview_token?: string } | undefined;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "权限管理员", employee_no: "A001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { view_permission_management: true, manage_permission_management: true, can_view_projects: false, can_edit_projects: false, manage_all_projects: false, can_direct_create_project: false, manage_customers: false, manage_people: false, manage_person_links: false, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/authorization/state")) json = { revision: 1, notice: "项目权限已接入运行时；其他模块仍为拟生效配置。", catalog, roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] };
    else if (path.endsWith("/authorization/preview")) json = { preview_token: "preview-1", affected_count: 0, revision: 1, changes: [], notice: "请核对授权内容" };
    else if (path.endsWith("/authorization/save")) { saved = route.request().postDataJSON(); json = { revision: 2 }; }
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/permissions");
  await page.getByRole("tab", { name: "权限目录" }).click();
  await expect(page.getByText("开票与回款", { exact: true })).toBeVisible();
  await page.getByRole("searchbox", { name: "搜索权限" }).fill("hr.manage_people");
  await expect(page.getByText("拟生效配置", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "角色管理" }).click();
  await page.getByRole("button", { name: "新建角色" }).click();
  const dialog = page.getByRole("dialog", { name: "角色配置" });
  await dialog.getByRole("textbox", { name: "角色名称" }).fill("项目查看员");
  await dialog.getByRole("checkbox", { name: "选择项目管理全部权限" }).check();
  await expect(dialog.getByRole("checkbox", { name: "查看本人项目" })).toBeChecked();
  await expect(dialog.getByRole("checkbox", { name: "编辑本人项目" })).toBeChecked();
  await dialog.getByRole("searchbox", { name: "搜索权限" }).fill("编辑本人项目");
  await dialog.getByRole("checkbox", { name: "选择项目管理筛选结果" }).uncheck();
  await dialog.getByRole("searchbox", { name: "搜索权限" }).fill("");
  await expect(dialog.getByRole("checkbox", { name: "查看本人项目" })).toBeChecked();
  await expect(dialog.getByRole("checkbox", { name: "编辑本人项目" })).not.toBeChecked();
  await page.screenshot({ path: testInfo.outputPath("permission-categories-desktop.png"), fullPage: true });
  await dialog.getByRole("textbox", { name: "变更原因" }).fill("配置项目查看职责");
  await expect(dialog.getByRole("button", { name: "确认保存配置" })).toBeDisabled();
  await dialog.getByRole("button", { name: "预览影响" }).click();
  await expect(dialog.getByRole("button", { name: "确认保存配置" })).toBeEnabled();
  await dialog.getByRole("checkbox", { name: "编辑本人项目" }).check();
  await expect(dialog.getByRole("button", { name: "确认保存配置" })).toBeDisabled();
  await dialog.getByRole("checkbox", { name: "编辑本人项目" }).uncheck();
  await dialog.getByRole("button", { name: "预览影响" }).click();
  await dialog.getByRole("button", { name: "确认保存配置" }).click();
  await expect(dialog).not.toBeVisible();
  expect(saved?.permission_codes).toEqual(["annotation.view_project"]);
  expect(saved?.preview_token).toBe("preview-1");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "新建角色" }).click();
  await dialog.getByRole("searchbox", { name: "搜索权限" }).fill("项目管理");
  await dialog.getByRole("checkbox", { name: "选择项目管理筛选结果" }).check();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath("permission-categories-mobile.png"), fullPage: true });
});
