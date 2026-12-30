import { expect, test } from "@playwright/test";

test("batch people and role propagation use one reviewed write each", async ({ page }, info) => {
  const view = "annotation.view_project", edit = "annotation.edit_project_basics";
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const people = [1, 2].map(id => ({ id, name: `授权测试${id}`, employee_no: `TEST${id}`, status: "ACTIVE" }));
  await page.route("**/api/v1/**", async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    let json: unknown;
    if (request.method() !== "GET") writes.push({ path, body: request.postDataJSON() });
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "测试管理员", employee_no: "ADMIN", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "GRANULAR", operations: { "iam.view_permission_management": true }, view_permission_management: true, manage_permission_management: true };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/authorization/state")) json = { revision: 1, notice: "测试", catalog: [view, edit].map((code, index) => ({ code, name: index ? "编辑项目" : "查看项目", module: "annotation", object: "project", action: index ? "edit" : "view", deprecated: false, supported_scopes: ["self", "all"], integration_status: "integrated" })), roles: [{ id: 1, name: "项目角色", permission_codes: [view], is_active: true, version: 1, description: "" }], departments: [], people, positions: [], bindings: [], exceptions: [], legacy: [], events: [] };
    else if (path.endsWith("/people-options")) json = people;
    else if (path.endsWith("/authorization/preview")) json = { revision: 1, preview_token: "reviewed", affected_count: 2, changes: [], notice: "预览" };
    else if (path.endsWith("/authorization/save")) json = { id: 1, revision: 2 };
    else return route.fulfill({ status: 404, json: { detail: "Unmocked request" } });
    await route.fulfill({ json });
  });
  await page.goto("/permissions");
  await page.getByRole("tab", { name: "授权管理", exact: true }).click();
  await page.getByRole("button", { name: "新增授权", exact: true }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox", { name: "角色", exact: true }).click();
  await page.locator(".ant-select-dropdown:visible").getByText("项目角色", { exact: true }).click();
  await dialog.getByRole("combobox", { name: "授权人员", exact: true }).click();
  for (const id of [1, 2]) await page.locator(".ant-select-dropdown:visible").getByText(`授权测试${id} TEST${id}`, { exact: true }).click();
  await dialog.getByText("授权配置", { exact: true }).click();
  await dialog.getByRole("checkbox", { name: "查看项目", exact: true }).check();
  await dialog.getByLabel("变更原因", { exact: true }).fill("批量分配职责");
  await dialog.getByRole("button", { name: "预览影响", exact: true }).click();
  await expect(dialog.getByRole("heading", { name: "影响预览：2 人", exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath("batch-preview.png"), fullPage: true });
  await dialog.getByRole("button", { name: "确认保存配置", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes[1].body).toMatchObject({
    person_ids: [1, 2], person_id: null, preview_token: "reviewed",
    scopes: [{ permission_code: view, scope: "all", department_ids: [], person_ids: [] }],
  });
  await page.getByRole("tab", { name: "角色管理", exact: true }).click();
  await page.getByRole("button", { name: /^编\s*辑$/ }).click();
  dialog = page.getByRole("dialog", { name: "角色配置", exact: true });
  await dialog.getByRole("button", { name: "添加权限", exact: true }).click();
  const picker = page.getByRole("dialog", { name: "添加角色权限", exact: true });
  await picker.getByRole("checkbox", { name: "编辑项目", exact: true }).check();
  await picker.getByRole("button", { name: "加入待保存配置", exact: true }).click();
  await expect(picker).toHaveCount(0);
  // Propagating a new role permission to existing grants is an explicit opt-in.
  const sync = dialog.getByRole("checkbox", { name: "同步权限及数据范围变更到已有授权", exact: true });
  await expect(sync).not.toBeChecked();
  await sync.check();
  const syncSelect = dialog.getByRole("combobox", { name: "编辑项目同步数据范围", exact: true });
  await expect(syncSelect.locator("xpath=ancestor::*[contains(@class,'ant-select')][1]")).toContainText("全部");
  await syncSelect.click();
  await page.locator(".ant-select-dropdown:visible").getByText("本人 / 本人负责", { exact: true }).click();
  await dialog.getByLabel("变更原因", { exact: true }).fill("扩展职责");
  await dialog.getByRole("button", { name: "预览影响", exact: true }).click();
  await expect(dialog.getByRole("button", { name: "确认保存配置", exact: true })).toBeEnabled();
  await page.screenshot({ path: info.outputPath("role-sync-preview.png"), fullPage: true });
  await dialog.getByRole("button", { name: "确认保存配置", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes[3].body).toMatchObject({ sync_existing_bindings: true, sync_scopes: [{ permission_code: edit, scope: "self" }], preview_token: "reviewed" });
  expect(writes).toHaveLength(4);
  expect(errors).toEqual([]);
});
