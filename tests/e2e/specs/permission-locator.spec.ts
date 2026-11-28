import { expect, test, type Page } from "@playwright/test";

const menuPage = (key: string, order: number, entry: string[][], ...menu_path: string[]) => ({ key, order, entry, menu_path, section: menu_path[0], route: null, labels: [], note: "", in_navigation: true });
const menu_pages = [menuPage("banking", 23, [["iam.access_finance", "annotation.view_bank_accounts"]], "财务", "银行管理"), menuPage("finance_module", 30, [], "财务", "财务模块入口")];
const item = (code: string, name: string, page_key: string, kind: string, dependencies: string[] = [], dependency_names: string[] = []) => ({
  code, name, page_key, kind, kind_label: kind === "entry" ? "页面入口" : kind === "module_gate" ? "模块门槛" : "业务操作", dependencies, dependency_names,
  module: code.split(".")[0], object: "bank_accounts", action: "", deprecated: false, integration_status: "integrated", supported_scopes: ["all"],
  page_area: "", also_on_pages: [], description: "", scope_description: "全部表示该业务权限的全量范围。",
});
const catalog = [
  item("annotation.view_bank_accounts", "查看银行账户", "banking", "entry", ["iam.access_finance"], ["访问财务模块"]),
  item("annotation.reconcile_bank_accounts", "核对银行余额", "banking", "operation", ["annotation.view_bank_accounts"], ["查看银行账户"]),
  item("iam.access_finance", "访问财务模块", "finance_module", "module_gate"),
];
const role = { id: 4, name: "出纳", description: "", is_active: true, permission_codes: ["iam.access_finance"], version: 2 };
const binding = { kind: "binding", id: 11, name: "", description: "", role_id: 4, target_type: "person", person_id: 7, is_active: true, include_descendants: false, effect: "allow", reason: "出纳职责", is_legacy_source: false, scopes: [{ permission_code: "iam.access_finance", scope: "all", department_ids: [], person_ids: [] }] };

async function mockApi(page: Page, writes: { path: string; body: Record<string, unknown> }[]) {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== "GET") {
      writes.push({ path, body: route.request().postDataJSON() });
      if (path.endsWith("/authorization/preview")) return route.fulfill({ json: { preview_token: "locator-preview", affected_count: 1, revision: 1, changes: [], notice: "请核对授权内容" } });
      if (path.endsWith("/authorization/save")) return route.fulfill({ json: { id: 4, revision: 2 } });
      return route.fulfill({ status: 405, json: { detail: "禁止真实写入" } });
    }
    const data: Record<string, unknown> = {
      "/api/v1/iam/session": { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "权限管理员", employee_no: "A001", permissions: [] } },
      "/api/v1/annotation-projects/capabilities": { view_permission_management: true, manage_permission_management: true, permissions_mode: "GRANULAR", operations: {}, person_id: 1 },
      "/api/v1/approvals/todos/count": { count: 0 },
      "/api/v1/iam/authorization/state": { revision: 1, notice: "", catalog, menu_pages, roles: [role], bindings: [binding], exceptions: [], people: [{ id: 7, name: "王出纳", status: "ACTIVE" }], departments: [], positions: [], legacy: [], events: [] },
    };
    return route.fulfill({ status: path in data ? 200 : 404, json: data[path] ?? { detail: "Not found" } });
  });
}

test("administrator finds a permission by keywords and adds it to a role with synced scopes", async ({ page }, testInfo) => {
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  await mockApi(page, writes);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/permissions");
  await page.getByRole("searchbox", { name: "找权限" }).fill("银行 余额");
  await expect(page.getByText("找到 1 项权限")).toBeVisible();
  await page.getByRole("link", { name: "核对银行余额" }).click();
  const usage = page.getByRole("region", { name: "使用情况" });
  await expect(usage).toContainText("尚未被任何角色包含");
  await expect(page.getByText("财务 › 银行管理").first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("permission-locator-detail.png"), fullPage: true });
  await page.getByRole("button", { name: "加入角色" }).click();
  const dialog = page.locator(".ant-modal").filter({ has: page.locator(".ant-modal-title", { hasText: "加入角色" }) });
  await dialog.getByRole("combobox", { name: "选择角色" }).click();
  await page.locator(".ant-select-item-option-content", { hasText: "出纳" }).click();
  await expect(dialog.getByRole("checkbox", { name: "查看银行账户" })).not.toBeChecked();
  await expect(dialog).toContainText("该角色已有 1 条有效授权");
  await dialog.getByRole("button", { name: "全部加入" }).click();
  await dialog.getByRole("button", { name: "下一步：同步范围并预览" }).click();
  const editor = page.getByRole("dialog", { name: "角色配置" });
  await expect(editor.getByRole("checkbox", { name: "同步新增权限到已有授权" })).toBeChecked();
  // Keyboard selection: the lower dropdown can sit under the editor's sticky footer.
  for (const name of ["核对银行余额", "查看银行账户"]) {
    const select = editor.getByRole("combobox", { name: `${name}同步数据范围` });
    await select.click();
    await page.keyboard.press("Enter");
    await expect(select.locator("xpath=ancestor::*[contains(@class,'ant-select')][1]")).toContainText("全部");
  }
  await editor.getByRole("button", { name: "预览影响" }).click();
  await expect(editor.getByText("影响预览：1 人")).toBeVisible();
  await editor.getByRole("button", { name: "确认保存配置" }).click();
  await expect(page.getByText("权限配置已保存，找权限中的使用情况已刷新。")).toBeVisible();
  expect(writes.map(write => write.path)).toEqual(["/api/v1/iam/authorization/preview", "/api/v1/iam/authorization/save"]);
  expect(writes[1].body).toMatchObject({
    kind: "role", id: 4, preview_token: "locator-preview", sync_existing_bindings: true,
    permission_codes: ["iam.access_finance", "annotation.reconcile_bank_accounts", "annotation.view_bank_accounts"],
  });
  expect(writes[1].body.sync_scopes).toEqual([
    { permission_code: "annotation.reconcile_bank_accounts", scope: "all", department_ids: [], person_ids: [] },
    { permission_code: "annotation.view_bank_accounts", scope: "all", department_ids: [], person_ids: [] },
  ]);
  await expect(page).toHaveURL(/code=annotation\.reconcile_bank_accounts/);
});

test("a deep link opens the permission and its page entry conditions", async ({ page }) => {
  await mockApi(page, []);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/permissions?tab=locator&code=annotation.view_bank_accounts");
  await expect(page.getByRole("region", { name: "使用情况" })).toBeVisible();
  await expect(page.getByText("这是「财务 › 银行管理」的页面入口权限", { exact: false })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("navigation", { name: "按菜单查找" }).getByText(/^银行管理（/).click();
  await expect(page.getByRole("region", { name: "页面入口条件" })).toContainText("访问财务模块");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
