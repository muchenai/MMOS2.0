import { expect, test } from "@playwright/test";

test("authorization groups preserve separate records and read-only migration sources", async ({ page }, testInfo) => {
  const record = { kind: "binding", role_id: 1, target_type: "department", department_id: 2,
    person_id: null, position_id: null, include_descendants: false, is_active: true,
    is_legacy_source: false, effect: "allow", valid_from: null, valid_until: null,
    reason: "原始授权原因", scopes: [{ permission_code: "annotation.view_project", scope: "all", department_ids: [], person_ids: [] }] };
  const writes: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== "GET") writes.push(path);
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true,
      user: { id: 1, display_name: "权限管理员", employee_no: "TEST001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "GRANULAR", operations: {
      "iam.view_permission_management": true }, view_permission_management: true, manage_permission_management: true };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/authorization/state")) json = { revision: 1, notice: "测试权限配置", catalog: [],
      roles: [{ id: 1, name: "PMO", permission_codes: [], is_active: true, version: 1, description: "" }],
      departments: [{ id: 2, name: "PMO经营治理办公室", status: "ACTIVE", parent_id: null }],
      people: [], positions: [], exceptions: [], legacy: [], events: [],
      bindings: [{ ...record, id: 1 }, { ...record, id: 2, is_active: false },
        { ...record, id: 3, include_descendants: true }, { ...record, id: 4, is_legacy_source: true }] };
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.goto("/permissions");
  await page.getByRole("tab", { name: "授权管理", exact: true }).click();
  await expect(page.getByRole("button", { name: /展开授权明细/ })).toHaveCount(2);
  await expect(page.getByText("2 条记录", { exact: true })).toBeVisible();
  const expand = page.getByRole("button", { name: /展开授权明细.*不含下级/ });
  await expand.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "管理授权", exact: true })).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath("authorization-groups-desktop.png"), fullPage: true });
  await page.getByLabel("搜索授权对象或角色", { exact: true }).fill("不存在对象");
  await expect(page.getByText("暂无符合条件的授权")).toBeVisible();
  await page.getByLabel("搜索授权对象或角色", { exact: true }).fill("PMO");
  await expect(page.getByRole("button", { name: /展开授权明细/ })).toHaveCount(2);
  await page.getByRole("tab", { name: /历史迁移来源/ }).click();
  await page.getByRole("button", { name: /展开授权明细/ }).click();
  await expect(page.getByText("历史来源只读", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "管理授权", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "删除授权", exact: true })).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: testInfo.outputPath("authorization-groups-mobile.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  expect(writes).toEqual([]);
  expect(errors).toEqual([]);
});

test("a grouped single authorization is previewed, revoked and retained in a read-only archive", async ({ page }, testInfo) => {
  const record = { kind: "exception", id: 12, person_id: 4, name: "", description: "", role_id: null,
    target_type: "person", department_id: null, position_id: null, include_descendants: false,
    is_active: true, is_legacy_source: false, effect: "deny", valid_from: null, valid_until: "2026-12-31T00:00:00Z",
    reason: "原始禁止原因", scopes: [{ permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] }] };
  const writes: { path: string; body: unknown }[] = [];
  const errors: string[] = [];
  let deleted = false;
  const archive = { id: 90, action: "authorization.deleted", object_id: "12", actor_name: "权限管理员", created_at: "2026-10-14T10:00:00Z", reason: "清理禁止规则", before: { configuration: { ...record, scopes: [{ ...record.scopes[0], id: 88, is_active: true, effect: "deny", valid_until: "2026-12-31T00:00:00Z", reason: "范围原因" }] } }, after: { configuration: { kind: "exception", id: 12, archived: true } }, person_names: { "4": "员工甲" } };
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (route.request().method() !== "GET") writes.push({ path, body: route.request().postDataJSON() });
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "权限管理员", employee_no: "TEST001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { permissions_mode: "GRANULAR", operations: { "iam.view_permission_management": true }, view_permission_management: true, manage_permission_management: true };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/authorization/state")) json = { revision: deleted ? 2 : 1, notice: "测试权限配置", catalog: [{ code: "annotation.view_project", name: "查看项目", module: "annotation", object: "project", action: "view", integration_status: "integrated", supported_scopes: ["self", "all"], deprecated: false }], roles: [], departments: [], positions: [], people: [{ id: 4, name: "员工甲", employee_no: "E4", status: "ACTIVE", department_id: null, parent_id: null }], bindings: [], exceptions: deleted ? [{ ...record, id: 13 }] : [record, { ...record, id: 13 }], legacy: [], events: [] };
    else if (path.endsWith("/delete-preview")) json = { preview_token: "delete-token", affected_count: 1, revision: 1, notice: "删除此禁止后恢复本人范围", changes: [{ person_id: 4, name: "员工甲", before: [{ permission_code: "annotation.view_project", effective_scope: "none", allows: [], denies: [{ source: "人员明确禁止", scope: "self", department_ids: [], person_ids: [], valid_until: null }] }], after: [{ permission_code: "annotation.view_project", effective_scope: "self", allows: [{ source: "项目角色", scope: "self", department_ids: [], person_ids: [], valid_until: null }], denies: [] }] }] };
    else if (path.endsWith("/authorization/delete")) { deleted = true; json = { kind: "exception", id: 12, revision: 2 }; }
    else if (path.endsWith("/archives") || path.endsWith("/events")) json = { count: deleted ? 1 : 0, items: deleted ? [archive] : [] };
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.goto("/permissions");
  await page.getByRole("tab", { name: "授权管理", exact: true }).click();
  await expect(page.getByRole("button", { name: "删除授权", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: /展开授权明细/ }).click();
  await expect(page.getByRole("button", { name: "删除授权", exact: true })).toHaveCount(2);
  await page.getByRole("button", { name: "删除授权", exact: true }).first().click();
  const dialog = page.getByRole("dialog", { name: "删除授权并归档" });
  await expect(dialog.getByText("#12", { exact: true })).toBeVisible();
  await expect(dialog.getByText("删除禁止规则可能扩大访问范围。", { exact: true })).toBeVisible();
  await expect(dialog.getByRole("button", { name: "确认撤销并归档" })).toBeDisabled();
  await dialog.getByLabel("删除原因", { exact: true }).fill("清理禁止规则");
  await dialog.getByRole("button", { name: "预览删除影响", exact: true }).click();
  await expect(dialog.getByRole("button", { name: "确认撤销并归档" })).toBeEnabled();
  await dialog.getByRole("button", { name: "展开行" }).click();
  await expect(dialog.getByText("删除前", { exact: true })).toBeVisible();
  await expect(dialog.getByText("删除后", { exact: true })).toBeVisible();
  await dialog.locator(".ant-modal-body").evaluate(element => { element.scrollTop = 0; });
  await page.screenshot({ path: testInfo.outputPath("authorization-delete-preview-desktop.png"), fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await dialog.locator(".ant-modal-body").evaluate(element => { element.scrollTop = 0; });
  await page.screenshot({ path: testInfo.outputPath("authorization-delete-preview-mobile.png"), fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 1280, height: 900 });
  await dialog.getByRole("button", { name: "确认撤销并归档" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("授权已撤销并永久归档", { exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "授权管理", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: /展开授权明细/ }).click();
  await expect(page.getByRole("button", { name: "删除授权", exact: true })).toHaveCount(1);
  await page.getByRole("tab", { name: "已删除授权", exact: true }).click();
  await expect(page.getByText("清理禁止规则", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "删除授权", exact: true })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "已删除授权", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.screenshot({ path: testInfo.outputPath("authorization-delete-archive.png"), fullPage: true, animations: "disabled" });
  await page.getByRole("button", { name: "原始配置", exact: true }).click();
  await expect(page.getByRole("dialog").getByText(/原始禁止原因/)).toBeVisible();
  await expect(page.getByRole("dialog").getByText(/范围原因/)).toBeVisible();
  expect(writes).toEqual([
    { path: "/api/v1/iam/authorization/delete-preview", body: { kind: "exception", id: 12, reason: "清理禁止规则" } },
    { path: "/api/v1/iam/authorization/delete", body: { kind: "exception", id: 12, reason: "清理禁止规则", preview_token: "delete-token" } },
  ]);
  expect(errors).toEqual([]);
});
