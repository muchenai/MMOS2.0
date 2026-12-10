import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/iam/authorization";

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", (route) => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}

async function write(context: BrowserContext, path: string, data: unknown) {
  const cookies = await context.cookies();
  const csrf = cookies.find((cookie) => cookie.name === "erp_csrftoken")!;
  return context.request.post(`${base}/${path}`, { data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
}

test("project role configuration grants access and an explicit deny revokes it", async ({ browser }, info) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const outsider = await session(browser, "outsider");
  try {
    // Exercise pagination even when this test runs alone.
    for (let index = 0; index < 12; index++) {
      const draft = { kind: "role", name: `合成权限分页角色-${index}`, permission_codes: [], reason: "合成分页回归" };
      const preview = await write(admin, "preview", draft);
      expect(preview.status()).toBe(200);
      const token = (await preview.json()).preview_token;
      expect((await write(admin, "save", { ...draft, preview_token: token })).status()).toBe(200);
    }
    const page = await admin.newPage();
    await page.goto("/permissions?tab=roles");
    await expect(page.getByRole("tab", { name: "角色管理", selected: true })).toBeVisible();
    await page.getByRole("button", { name: "新建角色", exact: true }).click();
    await page.getByLabel("角色名称", { exact: true }).fill("合成权限验收角色");
    await page.getByLabel("变更原因", { exact: true }).fill("合成浏览器验收");
    await page.getByRole("button", { name: "下一步：配置权限", exact: true }).click();
    // Select an existing registered permission, using its public catalog label.
    const initial = await (await admin.request.get(`${base}/state`)).json();
    const permission = initial.catalog.find((row: { code: string }) => row.code === "annotation.view_project");
    await page.getByRole("button", { name: "添加权限", exact: true }).click();
    const picker = page.getByRole("dialog", { name: "添加角色权限", exact: true });
    await picker.getByLabel("搜索权限", { exact: true }).fill(permission.code);
    await picker.getByRole("checkbox", { name: permission.name, exact: true }).check();
    await picker.getByRole("button", { name: "加入待保存配置", exact: true }).click();
    await expect(picker).toHaveCount(0);
    await page.getByRole("button", { name: "预览影响", exact: true }).click();
    await expect(page.getByRole("button", { name: "确认保存配置", exact: true })).toBeEnabled();
    const refreshed = page.waitForResponse(response => new URL(response.url()).pathname === `${base}/state` && response.request().method() === "GET");
    await page.getByRole("button", { name: "确认保存配置", exact: true }).click();
    expect((await refreshed).status()).toBe(200);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByRole("table").first()).toBeVisible();
    const state = await (await admin.request.get(`${base}/state`)).json();
    const roleCell = page.getByRole("button", { name: "合成权限验收角色", exact: true });
    // Earlier scenarios create real roles; the new role need not be on page one.
    for (let index = 0; index < state.roles.length && !(await roleCell.isVisible()); index++) {
      const next = page.locator(".ant-pagination-next").first();
      await expect(next).not.toHaveClass(/ant-pagination-disabled/);
      const current = await page.locator(".ant-pagination-item-active").first().innerText();
      await next.click();
      await expect(page.locator(".ant-pagination-item-active").first()).not.toHaveText(current);
    }
    await expect(roleCell).toBeVisible();
    const role = state.roles.find((row: { name: string }) => row.name === "合成权限验收角色");
    const binding = { kind: "binding", role_id: role.id, target_type: "person", person_id: identities.outsider.person_id, scopes: [{ permission_code: permission.code, scope: "self" }], reason: "合成授权验证" };
    const previewResponse = await write(admin, "preview", binding);
    expect(previewResponse.status()).toBe(200);
    const preview = await previewResponse.json();
    const saved = await write(admin, "save", { ...binding, preview_token: preview.preview_token });
    expect(saved.status()).toBe(200);
    expect((await write(admin, "save", { ...binding, preview_token: preview.preview_token })).status()).toBe(409);
    expect((await outsider.request.get(`${base}/state`)).status()).toBe(403);
    expect((await write(outsider, "preview", binding)).status()).toBe(403);
    const capabilities = await (await outsider.request.get("/api/v1/annotation-projects/capabilities")).json();
    expect(capabilities.permissions_mode).toBe("GRANULAR");
    expect(capabilities.operations["annotation.view_project"]).toBe(true);
    expect(capabilities.can_view_projects).toBe(true);
    expect((await outsider.request.get("/api/v1/annotation-projects/projects")).status()).toBe(200);
    const after = await (await admin.request.get(`${base}/state`)).json();
    expect(after.events.length).toBeGreaterThanOrEqual(2);
    const explanationPath = `${base}/people/${identities.outsider.person_id}`;
    const beforeDeny = await (await admin.request.get(explanationPath)).json();
    expect(beforeDeny.operations.find((row: { permission_code: string }) => row.permission_code === permission.code).effective_scope).toBe("self");
    const deny = { kind: "exception", person_id: identities.outsider.person_id, effect: "deny", scopes: [{ permission_code: permission.code, scope: "self" }], reason: "合成禁止验证" };
    const denyPreview = await (await write(admin, "preview", deny)).json();
    expect((await write(admin, "save", { ...deny, preview_token: denyPreview.preview_token })).status()).toBe(200);
    const afterDeny = await (await admin.request.get(explanationPath)).json();
    expect(afterDeny.operations.find((row: { permission_code: string }) => row.permission_code === permission.code).effective_scope).toBe("none");
    const denied = await (await outsider.request.get("/api/v1/annotation-projects/capabilities")).json();
    expect(denied.can_view_projects).toBe(false);
    expect(denied.operations["annotation.view_project"]).toBe(false);
    expect((await outsider.request.get("/api/v1/annotation-projects/projects")).status()).toBe(403);
    const bindingId = (await saved.json()).id;
    const revoked = { ...binding, id: bindingId, is_active: false, reason: "合成撤权验证" };
    const revokePreview = await (await write(admin, "preview", revoked)).json();
    expect((await write(admin, "save", { ...revoked, preview_token: revokePreview.preview_token })).status()).toBe(200);
    const final = await (await admin.request.get(explanationPath)).json();
    const operation = final.operations.find((row: { permission_code: string }) => row.permission_code === permission.code);
    expect(operation.allows).toHaveLength(0);
    expect(operation.denies).toHaveLength(1);
    expect(operation.effective_scope).toBe("none");
    await page.getByRole("tab", { name: "变更记录", exact: true }).click();
    await expect(page.getByRole("cell", { name: "合成撤权验证", exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath("permission-management.png"), fullPage: true });
  } finally {
    await admin.close();
    await outsider.close();
  }
});
