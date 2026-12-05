import { expect, test } from "@playwright/test";

const menuPage = (key: string, order: number, ...menu_path: string[]) => ({ key, order, menu_path, section: menu_path[0], route: null, labels: [], entry: [], note: "", in_navigation: true });
const menu_pages = [
  menuPage("projects", 2, "项目中心", "项目主库"), menuPage("customers", 11, "客户管理"), menuPage("people", 18, "人事管理", "人员主库"),
  menuPage("invoices", 24, "财务", "开票台账"), menuPage("organization", 30, "组织管理", "组织与职位维护"),
  menuPage("audit", 35, "账号与系统", "安全审计"), menuPage("permissions", 36, "账号与系统", "权限管理"),
];
const item = (code: string, name: string, page_key: string, supported_scopes: string[], integration_status = "integrated") => ({
  code, name, page_key, supported_scopes, integration_status, module: code.split(".")[0], object: "", action: "", deprecated: false,
  kind: "operation", kind_label: "业务操作", page_area: "", description: "", scope_description: "",
});

test("administrator finds permissions by menu page and previews a role before saving", async ({ page }, testInfo) => {
  const catalog = [
    item("annotation.view_project", "查看本人项目", "projects", ["self", "all"]),
    item("annotation.change_project", "编辑本人项目", "projects", ["self", "all"]),
    item("annotation.manage_customers", "管理客户", "customers", ["all"]),
    item("annotation.view_settlement_invoice", "查看发票台账", "invoices", ["self", "all"]),
    item("hr.manage_people", "维护人员", "people", ["all"], "pending"),
    item("organization.manage_structure", "维护组织职位", "organization", ["all"], "pending"),
    item("iam.view_permission_management", "查看权限配置", "permissions", ["all"], "pending"),
    item("audit.view_auditevent", "查看本人安全日志", "audit", ["self", "all"], "pending"),
  ];
  let saved: { permission_codes?: string[]; preview_token?: string } | undefined;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let json: unknown;
    if (path.endsWith("/iam/session")) json = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "权限管理员", employee_no: "A001", permissions: [] } };
    else if (path.endsWith("/capabilities")) json = { view_permission_management: true, manage_permission_management: true, can_view_projects: false, can_edit_projects: false, manage_all_projects: false, can_direct_create_project: false, manage_customers: false, manage_people: false, manage_person_links: false, person_id: 7 };
    else if (path.endsWith("/todos/count")) json = { count: 0 };
    else if (path.endsWith("/authorization/state")) json = { revision: 1, notice: "项目权限已接入运行时；其他模块仍为拟生效配置。", catalog, menu_pages, roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] };
    else if (path.endsWith("/authorization/preview")) json = { preview_token: "preview-1", affected_count: 0, revision: 1, changes: [], notice: "请核对授权内容" };
    else if (path.endsWith("/authorization/save")) { saved = route.request().postDataJSON(); json = { revision: 2 }; }
    else return route.fulfill({ status: 404, json: { detail: "Not found" } });
    await route.fulfill({ json });
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/permissions");
  await expect(page.getByRole("tab", { name: "找权限", selected: true })).toBeVisible();
  const tree = page.getByRole("navigation", { name: "按菜单查找" });
  await tree.getByText("财务（1）").click();
  await expect(page.getByRole("region", { name: "页面入口条件" })).toContainText("财务 › 开票台账");
  await expect(page.getByRole("link", { name: "查看发票台账" })).toBeVisible();
  await page.getByRole("button", { name: /^全部菜单/ }).click();
  await page.getByRole("searchbox", { name: "找权限" }).fill("hr.manage_people");
  await expect(page.getByText("待接入 · 不可新增授权", { exact: true })).toBeVisible();
  // Keywords combine: the menu path narrows "编辑" to the project page only.
  await page.getByRole("searchbox", { name: "找权限" }).fill("项目主库 编辑");
  await expect(page.getByRole("link", { name: "编辑本人项目" })).toBeVisible();
  await expect(page.getByRole("link", { name: "查看本人项目" })).toHaveCount(0);
  await page.getByRole("link", { name: "编辑本人项目" }).click();
  await expect(page.getByRole("region", { name: "使用情况" })).toContainText("尚未被任何角色包含");
  await expect(page).toHaveURL(/code=annotation\.change_project/);
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "角色管理" }).click();
  await page.getByRole("button", { name: "新建角色" }).click();
  const dialog = page.getByRole("dialog", { name: "角色配置" });
  await dialog.getByRole("textbox", { name: "角色名称" }).fill("项目查看员");
  await dialog.getByRole("textbox", { name: "变更原因" }).fill("配置项目查看职责");
  await dialog.getByRole("button", { name: "下一步：配置权限" }).click();
  await dialog.getByRole("button", { name: "添加权限" }).click();
  const picker = page.getByRole("dialog", { name: "添加角色权限" });
  await picker.getByRole("navigation", { name: "菜单位置" }).getByRole("button", { name: "项目中心" }).click();
  await picker.getByRole("checkbox", { name: "选择当前筛选结果" }).check();
  await expect(picker.getByRole("checkbox", { name: "查看本人项目" })).toBeChecked();
  await expect(picker.getByRole("checkbox", { name: "编辑本人项目" })).toBeChecked();
  await expect(picker.getByRole("checkbox", { name: "查看发票台账" })).toHaveCount(0);
  await picker.getByRole("searchbox", { name: "搜索权限" }).fill("编辑本人项目");
  await picker.getByRole("checkbox", { name: "编辑本人项目" }).uncheck();
  await picker.getByRole("searchbox", { name: "搜索权限" }).fill("");
  await expect(picker.getByRole("checkbox", { name: "查看本人项目" })).toBeChecked();
  await expect(picker.getByRole("checkbox", { name: "编辑本人项目" })).not.toBeChecked();
  await page.screenshot({ path: testInfo.outputPath("permission-categories-desktop.png"), fullPage: true });
  await picker.getByRole("button", { name: "加入待保存配置" }).click();
  await expect(dialog.getByRole("button", { name: "确认保存配置" })).toBeDisabled();
  await dialog.getByRole("button", { name: "预览影响" }).click();
  await expect(dialog.getByRole("button", { name: "确认保存配置" })).toBeEnabled();
  await dialog.getByRole("button", { name: "确认保存配置" }).click();
  await expect(dialog).not.toBeVisible();
  expect(saved?.permission_codes).toEqual(["annotation.view_project"]);
  expect(saved?.preview_token).toBe("preview-1");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "新建角色" }).click();
  await dialog.getByRole("textbox", { name: "角色名称" }).fill("移动端角色");
  await dialog.getByRole("textbox", { name: "变更原因" }).fill("移动端检查");
  await dialog.getByRole("button", { name: "下一步：配置权限" }).click();
  await dialog.getByRole("button", { name: "添加权限" }).click();
  await picker.getByRole("searchbox", { name: "搜索权限" }).fill("项目主库");
  await picker.getByRole("checkbox", { name: "选择当前筛选结果" }).check();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath("permission-categories-mobile.png"), fullPage: true });
});

test("role editor toolbar stays pinned without covering steps and supports one-click select all for roles and bindings", async ({ page }) => {
  const catalog = [
    item("annotation.view_project", "查看本人项目", "projects", ["self", "all"]),
    item("annotation.change_project", "编辑本人项目", "projects", ["self", "all"]),
    item("annotation.manage_customers", "管理客户", "customers", ["all"]),
    item("annotation.view_settlement_invoice", "查看发票台账", "invoices", ["self", "all"]),
    {
      ...item("iam.fin_invoice_taxpayer_id_view", "发票 · 税号 · 完整查看", "invoices", ["self", "all"]),
      finance_resource: "invoice", finance_resource_label: "发票", finance_field: "taxpayer_id", finance_field_name: "税号", finance_action: "view", finance_action_label: "完整查看",
    },
    item("hr.manage_people", "维护人员", "people", ["all"], "pending"),
  ];
  const people = [{ id: 7, name: "王小明", status: "ACTIVE", employee_no: "E007", department_id: null }];
  const roles = [{
    id: 1, name: "全部职位", description: "全量岗位角色", is_active: true, version: 1,
    permission_codes: ["annotation.view_project", "annotation.manage_customers", "iam.fin_invoice_taxpayer_id_view", "hr.manage_people"],
  }];
  const previews: Record<string, unknown>[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/iam/session")) return route.fulfill({ json: { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "权限管理员", employee_no: "A001", permissions: [] } } });
    if (path.endsWith("/capabilities")) return route.fulfill({ json: { view_permission_management: true, manage_permission_management: true, can_view_projects: false, can_edit_projects: false, manage_all_projects: false, can_direct_create_project: false, manage_customers: false, manage_people: false, manage_person_links: false, person_id: 7 } });
    if (path.endsWith("/todos/count")) return route.fulfill({ json: { count: 0 } });
    if (path.endsWith("/authorization/state")) return route.fulfill({ json: { revision: 1, notice: "", catalog, menu_pages, roles, bindings: [], exceptions: [], people, departments: [], positions: [], legacy: [], events: [] } });
    if (path.endsWith("/authorization/people-options")) return route.fulfill({ json: people });
    if (path.endsWith("/authorization/preview")) {
      previews.push(route.request().postDataJSON());
      return route.fulfill({ json: { preview_token: "preview-all", affected_count: 1, revision: 1, changes: [], notice: "请核对授权内容" } });
    }
    return route.fulfill({ status: 404, json: { detail: "Not found" } });
  });

  await page.setViewportSize({ width: 1280, height: 640 });
  await page.goto("/permissions?tab=roles");
  await expect(page.locator(".erp-page-header")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "权限管理", exact: true })).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "当前位置" }).getByText("权限管理", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: /^编\s*辑$/ }).click();
  const editor = page.getByRole("dialog", { name: "角色配置" });
  const toolbar = page.locator("#main-content > section > section > section > div");
  const steps = editor.locator(".ant-steps");
  await expect(toolbar).toBeVisible();
  await expect(steps).toBeVisible();

  // At scrollY = 0, the role toolbar must sit strictly above the steps bar without covering it.
  const [initialToolbar, initialSteps] = await Promise.all([toolbar.boundingBox(), steps.boundingBox()]);
  expect(initialToolbar!.y + initialToolbar!.height).toBeLessThanOrEqual(initialSteps!.y + 1);

  // One-click select all grantable permissions directly on the role configuration page.
  await editor.getByRole("button", { name: "一键全选全部权限" }).click();
  await editor.getByRole("textbox", { name: "变更原因" }).fill("全选角色权限");
  await editor.getByRole("button", { name: "预览影响" }).click();
  await expect(editor.getByRole("button", { name: "确认保存配置" })).toBeEnabled();
  expect((previews[0].permission_codes as string[]).sort()).toEqual([
    "annotation.change_project",
    "annotation.manage_customers",
    "annotation.view_project",
    "annotation.view_settlement_invoice",
    "hr.manage_people",
    "iam.fin_invoice_taxpayer_id_view",
  ]);

  // Scrolling down keeps the role toolbar pinned immediately beneath the shared topbar.
  await page.evaluate(() => window.scrollTo({ top: 320, behavior: "instant" }));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(100);
  const topbar = page.locator(".erp-topbar");
  await expect.poll(async () => {
    const [bar, pin] = await Promise.all([topbar.boundingBox(), toolbar.boundingBox()]);
    return Math.abs(pin!.y - (bar!.y + bar!.height));
  }).toBeLessThanOrEqual(1);
  expect(await toolbar.evaluate((element) => {
    const box = element.getBoundingClientRect();
    const hit = document.elementFromPoint(box.left + 24, box.top + box.height / 2);
    return element.contains(hit);
  })).toBe(true);

  await toolbar.getByRole("button", { name: "返回角色列表" }).click();
  await page.getByRole("button", { name: "放弃修改" }).click();
  await expect(editor).toHaveCount(0);

  // One-click select all permissions of the chosen role when authorizing a person.
  await page.getByRole("tab", { name: "授权管理" }).click();
  await page.getByRole("button", { name: "新增授权" }).click();
  const bindingModal = page.locator(".ant-modal").filter({ has: page.locator(".ant-modal-title", { hasText: "授权配置" }) });
  await bindingModal.getByRole("combobox", { name: "角色" }).click();
  await page.locator(".ant-select-item-option-content", { hasText: "全部职位" }).click();
  await bindingModal.getByRole("combobox", { name: "授权人员" }).click();
  await page.locator(".ant-select-item-option-content", { hasText: "王小明" }).click();
  const selectAllRole = bindingModal.getByRole("checkbox", { name: "一键全选该角色权限" });
  await selectAllRole.check();
  await expect(selectAllRole).toBeChecked();
  await bindingModal.getByRole("textbox", { name: "变更原因" }).fill("给人员全选角色权限");
  await bindingModal.getByRole("button", { name: "预览影响" }).click();
  await expect(bindingModal.getByRole("button", { name: "确认保存配置" })).toBeEnabled();
  const scopes = previews[1].scopes as { permission_code: string; scope: string }[];
  expect(scopes.map(s => ({ code: s.permission_code, scope: s.scope })).sort((a, b) => a.code.localeCompare(b.code))).toEqual([
    { code: "annotation.manage_customers", scope: "all" },
    { code: "annotation.view_project", scope: "all" },
    { code: "iam.fin_invoice_taxpayer_id_view", scope: "all" },
  ]);
});
