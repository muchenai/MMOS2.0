import { readFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect as baseExpect, test, type Browser, type BrowserContext } from "@playwright/test";
import type { components } from "../../../packages/api-client/src/generated/schema";

const expect = baseExpect.configure({ timeout: 15_000 });

type Project = components["schemas"]["ProjectOut"];

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown, method = "POST", prefix = base) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(`${prefix}${path}`, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

test("retired historical project import leaves the project list and detail accessible", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  try {
    const auth = "/api/v1/iam/authorization/";
    for (const code of ["assign_application_pm", "view_application", "edit_application", "view_project", "edit_project_basics"]) {
      const grant = {
        kind: "exception", person_id: identities.pmo.person_id, effect: "allow",
        reason: "验证原项目导入账号", scopes: [{ permission_code: `annotation.${code}`, scope: "all" }],
      };
      const preview = await write(admin, "preview", grant, "POST", auth);
      await write(admin, "save", { ...grant, preview_token: preview.preview_token }, "POST", auth);
    }
    const page = await pmo.newPage();
    const importRequests: string[] = [];
    page.on("request", request => {
      const path = new URL(request.url()).pathname;
      if (path.startsWith(`${base}historical-project-import/`)) importRequests.push(path);
    });

    const project = identities.output_source_project;
    await page.goto("/projects");
    const search = page.getByLabel("搜索项目", { exact: true });
    await search.fill(project.name);
    await search.press("Enter");
    const row = page.getByRole("row").filter({ hasText: project.name });
    await expect(row).toBeVisible();
    await expect(page.getByRole("button", { name: "历史项目导入", exact: true })).toHaveCount(0);
    await row.getByText(project.name, { exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${project.id}$`));
    await expect(page.getByRole("heading", { name: project.name, exact: true })).toBeVisible();

    await page.goto("/projects/historical-import");
    await expect(page.getByText("对象不存在或当前账号无权访问", { exact: true })).toBeVisible();
    expect(importRequests).toEqual([]);
  } finally {
    await Promise.all([pmo.close(), admin.close()]);
  }
});

test("project detail reference layout uses real records, scoped navigation and responsive fields", async ({ browser }) => {
  test.setTimeout(150_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  const other = await session(browser, "pm2");
  const temporaryBindings: Record<string, unknown>[] = [];
  const auth = "/api/v1/iam/authorization/";
  const configure = async (change: Record<string, unknown>) => {
    const preview = await write(admin, "preview", change, "POST", auth);
    return write(admin, "save", { ...change, preview_token: preview.preview_token }, "POST", auth);
  };
  const patchRaw = async (context: BrowserContext, path: string, data: unknown) => {
    const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
    return context.request.fetch(`${base}${path}`, { method: "PATCH", data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  };
  try {
    const name = `详情布局合成项目-${Date.now()}`;
    const customer = await write(admin, "customers", { project_prefix: `D${Date.now()}`, customer_name: `${name}客户` });
    const requirement = await write(pmo, "requirements", { name, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
    const available = await write(pmo, `requirements/${requirement.id}/submit`, { version: requirement.version });
    const draft = await write(pm, `requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: name });
    const prepared = await write(pm, `applications/${draft.id}`, { version: draft.version, project_name: name, task_type: "文本", start_date: "2026-10-01" }, "PATCH");
    const submitted = await write(pm, `applications/${draft.id}/submit`, { version: prepared.version });
    const approved = await write(pmo, `applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
    const id = approved.project_id;
    const project = await (await pm.request.get(`${base}projects/${id}`)).json() as Project;
    const granular = process.env.PROJECT_E2E_MODE === "GRANULAR";
    // §9.1 contract: the responsible PM with update_project_progress owns project personnel
    // configuration (people-options returns 200), while the 8 PMO basic fields (including
    // terminal) require full-portfolio edit_project_basics (all / all_except_self).
    expect((await pm.request.get(`${base}projects/${id}/people-options`)).status()).toBe(200);
    expect(project.editable_fields).not.toContain("terminal");
    expect(project.editable_fields).toEqual(expect.arrayContaining(["remarks", "key_progress", "pa_ids", "qa_lead_ids", "deputy_pm_id", "mentor_pm_id"]));
    expect((await patchRaw(pm, `projects/${id}`, { version: project.version, terminal: "越权终端" })).status()).toBe(403);
    expect((await other.request.get(`${base}projects/${id}/people-options`)).status()).toBe(404);
    if (granular) {
      // Self-only edit_project_basics never unlocks PMO basic fields for a PM.
      const selfBasicsRole = await configure({ kind: "role", name: `合成详情资料自范围-${id}`, permission_codes: ["annotation.edit_project_basics"], is_active: true, reason: "验证PM自范围不解锁PMO基础字段" });
      const selfBasicsBinding = { kind: "binding", role_id: selfBasicsRole.id, target_type: "person", person_id: identities.pm1.person_id, is_active: true, scopes: [{ permission_code: "annotation.edit_project_basics", scope: "self" }], reason: "验证PM自范围基础资料边界" };
      const savedSelfBasics = await configure(selfBasicsBinding);
      temporaryBindings.push({ ...selfBasicsBinding, id: savedSelfBasics.id });
      expect((await patchRaw(pm, `projects/${id}`, { version: project.version, terminal: "自范围越权终端" })).status()).toBe(403);
      await configure({ ...selfBasicsBinding, id: savedSelfBasics.id, is_active: false, reason: "撤销PM自范围验证绑定" });
      temporaryBindings.pop();

      // A non-owner with view_project + update_project_progress still cannot manage personnel.
      const nonOwnerRole = await configure({ kind: "role", name: `合成非责任进展-${id}`, permission_codes: ["annotation.view_project", "annotation.update_project_progress"], is_active: true, reason: "验证非责任人进展权不授予人员配置" });
      const nonOwnerBinding = { kind: "binding", role_id: nonOwnerRole.id, target_type: "person", person_id: identities.pm2.person_id, is_active: true, scopes: [{ permission_code: "annotation.view_project", scope: "all" }, { permission_code: "annotation.update_project_progress", scope: "all" }], reason: "验证非责任人人员候选403" };
      const savedNonOwner = await configure(nonOwnerBinding);
      temporaryBindings.push({ ...nonOwnerBinding, id: savedNonOwner.id });
      expect((await other.request.get(`${base}projects/${id}`)).status()).toBe(200);
      expect((await other.request.get(`${base}projects/${id}/people-options`)).status()).toBe(403);
      expect((await patchRaw(other, `projects/${id}`, { version: project.version, pa_ids: [] })).status()).toBe(403);
      await configure({ ...nonOwnerBinding, id: savedNonOwner.id, is_active: false, reason: "撤销非责任人验证绑定" });
      temporaryBindings.pop();
    }
    const page = await pm.newPage();
    page.setDefaultTimeout(15_000);
    await page.setViewportSize({ width: 1440, height: 1000 });
    const listResponse = page.waitForResponse(response => response.request().method() === "GET" && new URL(response.url()).pathname === `${base}projects`);
    await page.goto("/projects");
    const loadedList = await listResponse;
    expect(await loadedList.finished()).toBeNull();
    expect(loadedList.status()).toBe(200);
    expect((await loadedList.json()).items).toEqual(expect.arrayContaining([expect.objectContaining({ project_id: id })]));
    const projectRow = page.getByRole("row").filter({ hasText: name });
    await expect(projectRow).toBeVisible();
    await projectRow.getByRole("button", { name: "复制编号" }).click();
    await expect(page).toHaveURL(/\/projects$/);
    await projectRow.getByText(project.project_code, { exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${id}$`));
    await page.goto(`/projects/${id}`);
    await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "项目状态节点" })).toBeVisible();
    const compactStages = page.locator(".pd-title-row").getByRole("navigation", { name: "项目状态节点" });
    await expect(compactStages).toBeVisible();
    expect((await compactStages.boundingBox())!.height).toBeLessThan(55);
    await compactStages.getByRole("button", { name: /报价/ }).hover();
    await expect(page.getByRole("tooltip")).toContainText("报价");
    // The compact-stage tooltip can overlap the title; leave the trigger via
    // blank viewport space rather than targeting the covered heading.
    await page.mouse.move(0, 0);
    await expect(page.getByRole("tooltip")).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "概况", exact: true })).toHaveCount(0);
    await expect(page.getByRole("tablist")).toHaveCount(1);
    const fields = page.getByRole("region", { name: "按分类查看" });
    await expect(fields.getByRole("heading", { name: "按分类查看" })).toHaveCount(0);
    await expect(fields.getByRole("region", { name: "基本信息", exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "关联记录", exact: true })).toHaveCount(0);
    await page.getByRole("tab", { name: "关联记录与配置", exact: true }).click();
    await expect(fields.getByRole("region", { name: "关联记录", exact: true })).toBeVisible();
    await expect(fields.getByRole("region", { name: "关联记录", exact: true }).getByRole("button", { name })).toBeVisible();
    await expect(fields.getByText("项目管理文档", { exact: true })).toBeVisible();
    await page.getByRole("tab", { name: "基本信息", exact: true }).click();
    const capabilities = await (await pm.request.get(`${base}capabilities`)).json();
    const canViewOperating = granular
      ? capabilities.operations["annotation.view_operating_reports"] || capabilities.operations["annotation.view_operating_finance"]
      : capabilities.can_view_projects;
    await expect(page.getByRole("tab", { name: "成本与利润", exact: true })).toHaveCount(canViewOperating ? 1 : 0);
    await expect(page.getByText("最近动态", { exact: true })).toHaveCount(0);
    const people = await (await pm.request.get(`${base}projects/${id}/people-options`)).json() as components["schemas"]["Options"];
    const chosenPeople = people.items.filter(person => person.id !== project.pm_id).slice(0, 2);
    expect(chosenPeople).toHaveLength(2);
    await expect(page.getByRole("button", { name: "维护基础资料", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "更新项目进展", exact: true })).toHaveCount(0);
    await page.getByRole("button", { name: "编辑项目资料", exact: true }).click();
    const editor = page.getByRole("dialog", { name: "编辑项目资料" });
    await expect(editor.getByLabel("用途", { exact: true })).toHaveCount(0);
    await expect(editor.locator(".ant-form-item").filter({ has: page.locator("label").filter({ hasText: /^终端$/ }) }).locator("input")).toHaveAttribute("readonly", "");
    await editor.getByRole("combobox", { name: "PA", exact: true }).click();
    for (const person of chosenPeople) await page.locator(".ant-select-dropdown:visible").getByText(person.label, { exact: true }).click();
    await editor.getByRole("combobox", { name: "PA", exact: true }).press("Escape");
    await editor.getByRole("button", { name: "保存项目", exact: true }).click();
    await expect(editor).toHaveCount(0);

    // Full-portfolio PMO edits the PMO-only basic field (终端) without mutating the application snapshot.
    const pmoPage = await pmo.newPage();
    try {
      await pmoPage.goto(`/projects/${id}`);
      await pmoPage.getByRole("button", { name: "编辑项目资料", exact: true }).click();
      const pmoEditor = pmoPage.getByRole("dialog", { name: "编辑项目资料" });
      await expect(pmoEditor.getByLabel("用途", { exact: true })).toHaveCount(0);
      await pmoEditor.getByLabel("终端", { exact: true }).fill("真实接口测试终端");
      await pmoEditor.getByRole("button", { name: "保存项目", exact: true }).click();
      await expect(pmoEditor).toHaveCount(0);
    } finally { await pmoPage.close(); }
    await page.reload();
    await expect(fields.getByText("真实接口测试终端", { exact: true })).toBeVisible();
    const edited = await (await pm.request.get(`${base}projects/${id}`)).json() as Project;
    expect(edited.pa_ids).toEqual(chosenPeople.map(person => person.id).sort((a, b) => a - b));
    expect(edited.project_code).toBe(project.project_code);
    const applicationAfter = await (await pm.request.get(`${base}applications/${draft.id}`)).json();
    expect(applicationAfter.snapshot.terminal).not.toBe("真实接口测试终端");
    await page.getByRole("button", { name: "更多操作", exact: true }).click();
    await page.getByRole("menuitem", { name: "状态记录", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${id}/history$`));
    await page.getByRole("button", { name: "返回项目详情", exact: true }).click();
    await expect(page.getByRole("tab", { name: "全部", exact: true })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "基本信息", exact: true })).toHaveAttribute("aria-selected", "true");
    const captures = resolve("../../.data/project-detail-ui");
    mkdirSync(captures, { recursive: true });
    await page.screenshot({ path: resolve(captures, "detail-desktop.png"), fullPage: true });
    const metricsResponse = page.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${id}/metrics`);
    await page.getByRole("tab", { name: "产量", exact: true }).click();
    const metrics = await metricsResponse;
    expect(metrics.status()).toBe(200);
    const { output } = await metrics.json();
    const contentWidth = await fields.boundingBox();
    const categoryWidth = await fields.getByRole("region", { name: "产量", exact: true }).boundingBox();
    expect(categoryWidth!.width).toBeGreaterThan(contentWidth!.width * 0.9);
    // A readable, newly approved project has no configured output source.
    if (output) expect(output.logical_source_id).toBeFalsy();
    await expect(fields.getByText(output ? "尚未配置产出来源" : "无权查看产出数据", { exact: true })).toBeVisible();
    await expect(fields.getByText("项目名称", { exact: true })).toHaveCount(0);
    const customerTab = project.signing_summary?.required === false ? "客户标识" : "客户标识与签单";
    for (const category of ["基本信息", "项目人员", "生命周期与风险", "验收与回款", customerTab, "规则与经营", "文档与附件"]) {
      await page.getByRole("tab", { name: category, exact: true }).click();
      const panel = fields.getByRole("region", { name: category, exact: true });
      await expect(panel).toHaveCount(1);
      await expect(panel).toHaveCSS("border-top-width", "0px");
      await expect(panel.getByRole("heading", { name: category, exact: true })).toHaveCount(0);
      const box = await fields.getByRole("region", { name: category, exact: true }).boundingBox();
      expect(box!.width).toBeGreaterThan(contentWidth!.width * 0.9);
    }
    await page.getByRole("tab", { name: "项目人员", exact: true }).click();
    const personnel = fields.getByRole("region", { name: "项目人员", exact: true });
    const managers = personnel.getByRole("group", { name: "项目管理人员", exact: true });
    await expect(managers.getByRole("heading", { name: "项目管理人员" })).toBeVisible();
    await expect(personnel).toHaveCSS("border-top-width", "0px");
    await expect(personnel).toHaveCSS("border-radius", "0px");
    for (const column of ["姓名 / 人员编号", "公司职位", "项目角色", "来源"])
      await expect(managers.getByRole("columnheader", { name: column, exact: true })).toBeVisible();
    await expect(managers.getByText(edited.pm_name, { exact: true })).toBeVisible();
    for (const person of edited.pa_people ?? []) await expect(managers.getByText(person.name, { exact: true })).toBeVisible();
    await personnel.getByRole("button", { name: "管理人员配置", exact: true }).click();
    const roleEditor = page.getByRole("dialog", { name: "管理人员配置", exact: true });
    await expect(roleEditor).toContainText(project.project_code);
    await expect(roleEditor.getByRole("combobox", { name: "PA", exact: true })).toBeVisible();
    await roleEditor.getByRole("combobox", { name: "QA 负责人", exact: true }).click();
    for (const person of chosenPeople) await page.locator(".ant-select-dropdown:visible").getByText(person.label, { exact: true }).click();
    await roleEditor.getByRole("combobox", { name: "QA 负责人", exact: true }).press("Escape");
    await expect(page.locator(".ant-select-dropdown:visible")).toHaveCount(0);
    await page.setViewportSize({ width: 390, height: 844 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: resolve(captures, "detail-roles-mobile.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 1000 });
    const savedRoles = page.waitForResponse(response => response.request().method() === "PATCH" && new URL(response.url()).pathname === `${base}projects/${id}`);
    await roleEditor.getByRole("button", { name: "保存人员配置", exact: true }).click();
    const rolesResponse = await savedRoles;
    expect(rolesResponse.status()).toBe(200);
    expect(rolesResponse.request().postDataJSON()).toEqual({ version: edited.version, qa_lead_ids: chosenPeople.map(person => person.id) });
    await expect(roleEditor).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "项目人员", exact: true })).toHaveAttribute("aria-selected", "true");
    const configured = await (await pm.request.get(`${base}projects/${id}`)).json() as Project;
    expect(configured.qa_lead_ids).toEqual(edited.pa_ids);
    expect(configured.pa_ids).toEqual(edited.pa_ids);
    const roster = await (await pm.request.get(`${base}projects/${id}/personnel`)).json() as components["schemas"]["ProjectPersonnelOut"][];
    for (const person of chosenPeople) {
      const matching = roster.filter(row => (configured.pa_people ?? []).find(item => item.id === person.id)?.employee_no === row.employee_no);
      expect(matching).toHaveLength(1);
      expect(matching[0].roles).toEqual(expect.arrayContaining(["PA", "QA"]));
    }
    await page.screenshot({ path: resolve(captures, "detail-people.png"), fullPage: true });
    await personnel.getByRole("button", { name: "管理人员配置", exact: true }).click();
    for (const role of ["PA", "QA 负责人"]) {
      const select = roleEditor.locator(".ant-select").filter({ has: page.getByRole("combobox", { name: role, exact: true }) });
      await expect(select.locator(".ant-select-selection-item-content")).toHaveCount(2);
      await select.hover();
      await select.locator(".ant-select-clear").click();
    }
    const clearedResponse = page.waitForResponse(response => response.request().method() === "PATCH" && new URL(response.url()).pathname === `${base}projects/${id}`);
    await roleEditor.getByRole("button", { name: "保存人员配置", exact: true }).click();
    const cleared = await clearedResponse;
    expect(cleared.status()).toBe(200);
    expect(cleared.request().postDataJSON()).toEqual({ version: configured.version, pa_ids: [], qa_lead_ids: [] });
    await expect(roleEditor).toHaveCount(0);
    await page.reload();
    const empty = await (await pm.request.get(`${base}projects/${id}`)).json() as Project;
    expect(empty.pa_ids).toEqual([]); expect(empty.qa_lead_ids).toEqual([]);
    await page.getByRole("tab", { name: "验收与回款", exact: true }).click();
    await page.screenshot({ path: resolve(captures, "detail-category.png"), fullPage: true });
    await page.getByRole("tab", { name: "基本信息", exact: true }).click();
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.locator(".pd-field-groups")).toHaveCSS("grid-template-columns", /^\d+(?:\.\d+)?px$/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: resolve(captures, "detail-mobile.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole("navigation", { name: "项目状态节点" }).getByRole("button", { name: /报价/ }).click();
    await expect(page).toHaveURL(new RegExp(`/quotations/${id}$`));
    await page.goto(`/projects/${id}`);
    await page.getByRole("button", { name: "查看需求快照", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${id}/history$`));
    await page.getByRole("button", { name: "创建申请快照", exact: true }).click();
    await expect(page.getByRole("button", { name: "创建申请快照", exact: true })).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("row", { name: /创建时间.*创建人.*ERP 网页/ })).toBeVisible();
    await page.getByRole("button", { name: "返回项目详情", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${id}$`));
    await expect(page.getByRole("tab", { name: "基本信息", exact: true })).toHaveAttribute("aria-selected", "true");
    const deniedPage = await other.newPage();
    await deniedPage.goto(`/projects/${id}`);
    await expect(deniedPage.getByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
    await expect(deniedPage.getByRole("heading", { name, exact: true })).toHaveCount(0);
  } finally {
    try {
      for (const binding of temporaryBindings.reverse()) {
        await configure({ ...binding, is_active: false, reason: "结束合成布局场景，撤回临时验证绑定" });
      }
    } finally {
      await Promise.all([admin.close(), pmo.close(), pm.close(), other.close()]);
    }
  }
});
