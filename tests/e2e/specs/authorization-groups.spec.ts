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
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: testInfo.outputPath("authorization-groups-mobile.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  expect(writes).toEqual([]);
  expect(errors).toEqual([]);
});
