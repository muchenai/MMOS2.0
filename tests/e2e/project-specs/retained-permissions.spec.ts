import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const auth = "/api/v1/iam/authorization/";
const codes = ["iam.manage_person_links", "iam.view_permission_management", "audit.view_auditevent", "audit.view_all_audit_events"];

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}

async function post(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  return context.request.post(path, { data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
}

async function choose(page: Page, label: string, name: string) {
  await page.getByLabel(label, { exact: true }).click();
  if (label === "授权人员") await page.getByRole("combobox", { name: label, exact: true }).fill(name);
  const choices = page.locator(".ant-select-dropdown:visible .ant-select-item-option-content");
  const option = choices.filter({ hasText: name });
  if (label === "角色") {
    // Ant Design virtualizes long role lists; off-screen roles are not DOM options yet.
    const holder = page.locator(".ant-select-dropdown:visible .ant-select-dropdown-list-holder");
    await expect.poll(async () => {
      if (await option.isVisible()) return true;
      await holder.evaluate(element => { element.scrollTop += element.clientHeight; });
      return false;
    }).toBe(true);
  }
  await option.click();
}

async function save(page: Page, reason: string) {
  await page.getByLabel("变更原因", { exact: true }).fill(reason);
  await page.getByRole("button", { name: "预览影响", exact: true }).click();
  await expect(page.getByRole("button", { name: "确认保存配置", exact: true })).toBeEnabled();
  const saved = page.waitForResponse(response => response.url().endsWith(`${auth}save`) && response.request().method() === "POST");
  await page.getByRole("button", { name: "确认保存配置", exact: true }).click();
  expect((await saved).status()).toBe(200);
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

test("retained IAM and audit rights use real UI preview, scoped access, explicit denial and revocation", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const ordinary = await session(browser, "retained_recipient");
  const foreign = await session(browser, "pm2");
  try {
    for (const path of [`${auth}state`, "/api/v1/iam/person-link-options", "/api/v1/audit/security-events"]) {
      expect((await ordinary.request.get(path)).status()).toBe(403);
    }
    // Make virtualization deterministic instead of relying on roles created by earlier tests.
    for (let index = 0; index < 12; index++) {
      const draft = { kind: "role", name: `合成虚拟列表角色-${index}`, reason: "合成离屏选项回归", permission_codes: [] };
      const previewResponse = await post(admin, `${auth}preview`, draft);
      expect(previewResponse.status()).toBe(200);
      const preview = await previewResponse.json();
      expect((await post(admin, `${auth}save`, { ...draft, preview_token: preview.preview_token })).status()).toBe(200);
    }
    const page = await admin.newPage();
    await page.goto("/permissions?tab=roles");
    const state = await (await admin.request.get(`${auth}state`)).json();
    const catalogCodes = state.catalog.map((row: { code: string }) => row.code);
    expect(catalogCodes).toEqual(expect.arrayContaining(codes));
    expect(new Set(catalogCodes).size).toBe(catalogCodes.length);
    expect(state.catalog.filter((row: { deprecated: boolean; integration_status: string }) => !row.deprecated && row.integration_status === "pending").map((row: { code: string }) => row.code).sort()).toEqual([
      "integration.confirm_writeback", "integration.retry_sync",
    ]);
    expect(state.catalog.find((row: { code: string }) => row.code === "integration.view_approval_events").integration_status).toBe("integrated");
    const labels = Object.fromEntries(state.catalog.map((row: { code: string; name: string }) => [row.code, row.name]));
    const roleName = "合成账号审计浏览器角色";
    await page.getByRole("button", { name: "新建角色", exact: true }).click();
    await page.getByLabel("角色名称", { exact: true }).fill(roleName);
    await page.getByLabel("变更原因", { exact: true }).fill("合成账号审计角色预览保存");
    await page.getByRole("button", { name: "下一步：配置权限", exact: true }).click();
    await page.getByRole("button", { name: "添加权限", exact: true }).click();
    const picker = page.getByRole("dialog", { name: "添加角色权限", exact: true });
    for (const code of codes) {
      await picker.getByLabel("搜索权限", { exact: true }).fill(code);
      await picker.getByRole("checkbox", { name: labels[code], exact: true }).check();
    }
    await picker.getByRole("button", { name: "加入待保存配置", exact: true }).click();
    await expect(picker).toHaveCount(0);
    await save(page, "合成账号审计角色预览保存");
    await page.getByRole("tab", { name: "授权管理", exact: true }).click();
    await page.getByRole("button", { name: "新增授权", exact: true }).click();
    await choose(page, "角色", roleName);
    await choose(page, "授权人员", "合成账号审计接收人");
    const expandNew = page.getByRole("button", { name: /^展开全部分组/ });
    if (await expandNew.isVisible()) await expandNew.click();
    for (const code of codes.filter(code => code !== "audit.view_all_audit_events")) {
      await page.getByRole("checkbox", { name: labels[code], exact: true }).check();
    }
    await choose(page, `${labels["audit.view_auditevent"]}数据范围`, "本人");
    await save(page, "合成配置只读与本人审计授权");
    expect((await ordinary.request.get(`${auth}state`)).status()).toBe(200);
    expect((await post(ordinary, `${auth}preview`, { kind: "role", name: "越权角色", reason: "合成拒绝测试", permission_codes: [] })).status()).toBe(403);
    expect((await ordinary.request.get("/api/v1/iam/person-link-options")).status()).toBe(200);
    expect((await ordinary.request.get("/api/v1/hr/people")).status()).toBe(403);
    const self = await (await ordinary.request.get("/api/v1/audit/security-events")).json();
    expect(self.total).toBeGreaterThan(0);
    expect(self.items.every((row: { actor_id: number }) => row.actor_id === identities.retained_recipient.user_id)).toBe(true);
    const employee = await ordinary.newPage();
    await employee.goto("/permissions?tab=roles");
    await expect(employee.getByRole("tab", { name: "角色管理", selected: true })).toBeVisible();
    await expect(employee.getByRole("button", { name: "新建角色", exact: true })).toHaveCount(0);
    await employee.goto("/person-links");
    await expect(employee.getByText("对象不存在或当前账号无权访问", { exact: true })).toBeVisible();
    await expect(employee.getByRole("heading", { name: "身份关联", exact: true })).toHaveCount(0);
    await expect(employee.getByRole("menuitem", { name: "身份关联", exact: true })).toHaveCount(0);
    // The page was removed; the explicitly granted IAM service still validates a known identity.
    const link = { user_id: identities.pm2.user_id, person_id: identities.pm2.person_id };
    const linked = await post(ordinary, "/api/v1/iam/person-links", link);
    expect(linked.status()).toBe(200);
    expect(await linked.json()).toEqual(link);
    expect((await foreign.request.get("/api/v1/iam/session")).status()).toBe(200);
    const auditLoaded = employee.waitForResponse(response => new URL(response.url()).pathname === "/api/v1/audit/security-events" && response.request().method() === "GET");
    await employee.goto("/audit");
    expect((await auditLoaded).status()).toBe(200);
    await expect(employee.getByRole("heading", { name: "安全审计", exact: true })).toBeVisible();
    await expect(employee.getByRole("cell", { name: "合成账号审计接收人", exact: true }).first()).toBeVisible();

    await page.getByRole("tab", { name: "授权管理", exact: true }).click();
    await page.getByLabel("搜索授权对象或角色", { exact: true }).fill(roleName);
    await page.getByRole("button", { name: /展开授权明细：合成账号审计接收人/ }).click();
    await page.getByRole("button", { name: "管理授权", exact: true }).click();
    const expandEdit = page.getByRole("button", { name: /^展开全部分组/ });
    if (await expandEdit.isVisible()) await expandEdit.click();
    await page.getByRole("checkbox", { name: labels["audit.view_all_audit_events"], exact: true }).check();
    await save(page, "合成审计全量查看授权");
    const full = await (await ordinary.request.get("/api/v1/audit/security-events")).json();
    expect(full.total).toBeGreaterThan(self.total);
    expect(full.items.some((row: { actor_id: number }) => row.actor_id !== identities.retained_recipient.user_id)).toBe(true);
    const deny = { kind: "exception", person_id: identities.retained_recipient.person_id, effect: "deny", scopes: [{ permission_code: "audit.view_auditevent", scope: "self" }], reason: "合成禁止本人审计" };
    const preview = await (await post(admin, `${auth}preview`, deny)).json();
    expect((await post(admin, `${auth}save`, { ...deny, preview_token: preview.preview_token })).status()).toBe(200);
    const deniedSelf = await (await ordinary.request.get("/api/v1/audit/security-events")).json();
    expect(deniedSelf.items.every((row: { actor_id: number }) => row.actor_id !== identities.retained_recipient.user_id)).toBe(true);
    await page.getByRole("tab", { name: "角色管理", exact: true }).click();
    const rolesPanel = page.getByRole("tabpanel", { name: "角色管理", exact: true });
    const roleRow = rolesPanel.getByRole("row", { name: new RegExp(roleName) });
    await expect.poll(async () => {
      if (await roleRow.isVisible()) return true;
      const next = rolesPanel.locator(".ant-pagination-next button");
      if (await next.isEnabled()) await next.click();
      return false;
    }).toBe(true);
    await roleRow.getByRole("button", { name: /编\s*辑/ }).click();
    await page.getByRole("button", { name: "清空已选权限", exact: true }).click();
    await save(page, "合成撤回全部账号审计权限");
    for (const path of [`${auth}state`, "/api/v1/iam/person-link-options", "/api/v1/audit/security-events"]) {
      expect((await ordinary.request.get(path)).status()).toBe(403);
    }
    expect((await post(ordinary, "/api/v1/iam/person-links", { user_id: identities.pm2.user_id, person_id: identities.pm2.person_id })).status()).toBe(403);
    await employee.reload();
    await expect(employee.getByRole("heading", { name: "安全审计", exact: true })).toHaveCount(0);
    await expect(employee.getByRole("menuitem", { name: "安全审计", exact: true })).toHaveCount(0);
  } finally {
    await admin.close(); await ordinary.close(); await foreign.close();
  }
});
