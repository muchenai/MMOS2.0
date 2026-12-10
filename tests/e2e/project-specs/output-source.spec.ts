import { readFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const auth = "/api/v1/iam/authorization/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}

async function write(context: BrowserContext, prefix: string, path: string, data: unknown, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(`${prefix}${path}`, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

async function grant(admin: BrowserContext, person: number, codes: string[], scope: "self" | "all") {
  const configure = async (change: Record<string, unknown>) => {
    const preview = await write(admin, auth, "preview", change);
    return write(admin, auth, "save", { ...change, preview_token: preview.preview_token });
  };
  const role = await configure({ kind: "role", name: `合成产出授权-${person}-${Date.now()}`, permission_codes: codes, is_active: true, reason: "隔离源配置验收授权" });
  await configure({ kind: "binding", role_id: role.id, target_type: "person", person_id: person, is_active: true, scopes: codes.map(permission_code => ({ permission_code, scope })), reason: "隔离产出数据范围" });
}

test("PA confirms output field aliases; read-only access and failed replacement preserve configuration", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const pa = await session(browser, "output_pa");
  const pm = await session(browser, "pm1");
  const other = await session(browser, "pm2");
  const reader = await session(browser, "outsider");
  const project = identities.output_source_project;
  try {
    await grant(admin, identities.output_pa.person_id, ["annotation.view_project_output_configuration", "annotation.manage_project_output_configuration"], "self");
    await grant(admin, identities.pm1.person_id, ["annotation.delegate_project_member_output_config"], "self");
    const memberPerms = await (await pm.request.get(`${base}projects/${project.id}/member-permissions`)).json();
    await write(pm, base, `projects/${project.id}/member-permissions`, {
      version: memberPerms.version,
      defaults: { ...memberPerms.defaults, PA: Array.from(new Set([...memberPerms.defaults.PA, "output_config"])) },
      members: memberPerms.members.map((row: { person_id: number; overrides: Record<string, boolean> }) => ({ person_id: row.person_id, overrides: row.overrides })),
    }, "PUT");
    await grant(admin, identities.outsider.person_id, ["annotation.view_project_output_configuration"], "all");
    const unrelated = await other.request.get(`${base}projects/${project.id}/output-config`);
    expect([403, 404]).toContain(unrelated.status());
    const paProjectList = await (await pa.request.get(`${base}projects?limit=100`)).json();
    expect(paProjectList.items).toEqual(expect.arrayContaining([expect.objectContaining({ project_id: project.id })]));
    expect(paProjectList.items).not.toEqual(expect.arrayContaining([expect.objectContaining({ project_id: identities.legacy_settlement_project.id })]));
    const page = await pa.newPage();
    await page.goto("/outputs");
    await page.getByLabel("产出项目搜索", { exact: true }).fill(project.code);
    await page.getByLabel("产出项目搜索", { exact: true }).press("Enter");
    await expect(page.getByRole("row").filter({ hasText: project.code })).toBeVisible();
    const sourcesTab = page.getByRole("tab", { name: "来源配置", exact: true });
    if (await sourcesTab.count()) await sourcesTab.click();
    const row = page.getByRole("row").filter({ hasText: project.code });
    await expect(row).toBeVisible();
    await expect(row.getByText(/PM 合成PM一/)).toBeVisible();
    await row.getByRole("button", { name: "配置产出表", exact: true }).click();
    const modal = page.getByRole("dialog", { name: "产出来源配置" });
    await modal.getByLabel("来源类型", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible").getByText("文件上传", { exact: true }).click();
    const upload = page.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/integrations/files");
    await modal.getByLabel("上传产出文件", { exact: true }).setInputFiles({ name: "产出接入.csv", mimeType: "text/csv", buffer: Buffer.from("工号,日期,姓名,项目名称,工作类型,出勤工时,实际产量,额外说明\n001,2026-10-14,合成人员,合成产出来源项目,标注,8,10,忽略说明\n", "utf8") });
    expect((await upload).status()).toBe(200);
    await expect(modal.getByText("产出接入.csv", { exact: true })).toBeVisible();
    await modal.getByRole("button", { name: "下一步：预览字段", exact: true }).click();
    await modal.getByRole("button", { name: "查看列名详情", exact: true }).click();
    await expect(modal.getByText("跳过列：实际产量、额外说明", { exact: true })).toBeVisible();
    await expect(modal.getByLabel("确认使用以上字段映射", { exact: true })).toHaveCount(0);
    await modal.getByRole("button", { name: "采用建议映射", exact: true }).click();
    await expect(modal.getByText("已匹配列：工号、日期、姓名、项目名称、工作类型、出勤工时、产出量", { exact: true })).toBeVisible();
    await expect(modal.getByText("跳过列：额外说明", { exact: true })).toBeVisible();
    await modal.getByRole("button", { name: "下一步：确认配置", exact: true }).click();
    await expect(modal.getByLabel("确认使用以上字段映射", { exact: true })).not.toBeChecked();
    await modal.getByRole("button", { name: "保存产出配置", exact: true }).click();
    await expect(modal.getByText("请确认使用以上字段映射", { exact: true })).toBeVisible();
    const notSaved = await (await pm.request.get(`${base}projects/${project.id}/output-config`)).json();
    expect(notSaved).toMatchObject({ status: "UNCONFIGURED", version: 0, field_mapping: {} });
    await modal.getByLabel("确认使用以上字段映射", { exact: true }).check({ timeout: 15_000 });
    await expect(modal.getByLabel("确认使用以上字段映射", { exact: true })).toBeChecked();
    const saveButton = modal.getByRole("button", { name: /保存产出配置/ });
    await expect(saveButton).not.toHaveClass(/ant-btn-loading/);
    await saveButton.click({ timeout: 15_000 });
    await expect(modal).toHaveCount(0);
    await expect(row.getByText("已校验", { exact: true })).toBeVisible();
    const configured = await (await pm.request.get(`${base}projects/${project.id}/output-config`)).json();
    expect(configured).toMatchObject({ kind: "FILE", status: "CONFIGURED", sync_ready: true, version: 1, field_mapping: { 产出量: "实际产量" } });
    expect(configured.present_columns).toEqual(["工号", "日期", "姓名", "项目名称", "工作类型", "出勤工时", "实际产量", "额外说明"]);
    expect(configured.missing_columns).toContain("有效产出量");
    const csrf = (await pa.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
    const rejected = await pa.request.put(`${base}projects/${project.id}/output-config`, { data: { version: configured.version, kind: "FILE", file_id: 999999 }, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
    expect(rejected.status()).toBe(422);
    const unchanged = await (await pa.request.get(`${base}projects/${project.id}/output-config`)).json();
    expect(unchanged).toMatchObject({ version: configured.version, file_id: configured.file_id, logical_source_id: configured.logical_source_id, field_mapping: { 产出量: "实际产量" } });
    await row.getByRole("button", { name: "修改产出表", exact: true }).click();
    await expect(modal.getByText("来源已保存，部分字段缺失", { exact: true })).toBeVisible();
    const captures = resolve("../../.data/output-source-ui");
    mkdirSync(captures, { recursive: true });
    await page.screenshot({ path: resolve(captures, "source-desktop.png"), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expect.poll(async () => {
      const bounds = await modal.boundingBox();
      return Boolean(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 390);
    }).toBe(true);
    await page.screenshot({ path: resolve(captures, "source-mobile.png"), fullPage: true });
    const readerPage = await reader.newPage();
    await readerPage.goto("/outputs");
    await readerPage.getByLabel("产出项目搜索", { exact: true }).fill(project.code);
    await readerPage.getByLabel("产出项目搜索", { exact: true }).press("Enter");
    const readerRow = readerPage.getByRole("row").filter({ hasText: project.code });
    await expect(readerRow).toBeVisible();
    await readerRow.getByRole("button", { name: "查看产出表", exact: true }).click();
    await expect(readerPage.getByRole("dialog").getByRole("button", { name: "保存产出配置" })).toHaveCount(0);
    const readerCsrf = (await reader.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
    const denied = await reader.request.put(`${base}projects/${project.id}/output-config`, { data: { version: configured.version, table_url: "" }, headers: { "X-CSRFToken": readerCsrf.value, Origin: origin } });
    expect(denied.status()).toBe(403);
  } finally {
    await Promise.allSettled([admin, pa, pm, other, reader].map(context => context.close()));
  }
});
