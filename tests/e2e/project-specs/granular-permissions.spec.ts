import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const auth = "/api/v1/iam/authorization/";

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", (route) => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}

async function request(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const csrf = (await context.cookies()).find((cookie) => cookie.name === "erp_csrftoken")!;
  return context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
}

async function write(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const response = await request(context, path, data, method);
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

async function choose(page: Page, label: string, name: string) {
  const field = page.getByLabel(label, { exact: true });
  if (label.endsWith("数据范围")) {
    if ((await field.locator("..").innerText()).includes(name)) return;
    await field.click();
    await field.press(name === "全部" ? "ArrowDown" : "ArrowUp");
    await field.press("Enter");
    await expect(field.locator("..")).toContainText(name);
    return;
  }
  await field.click();
  if (label === "授权人员" || label === "查询人员") {
    await field.fill(name);
  }
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: name }).click();
}

async function savePreview(page: Page, reason: string) {
  await page.getByLabel("变更原因", { exact: true }).fill(reason);
  await page.getByRole("button", { name: "预览影响", exact: true }).click();
  await expect(page.getByRole("button", { name: "确认保存配置", exact: true })).toBeEnabled();
  const saved = page.waitForResponse((response) => response.url().endsWith(`${auth}save`) && response.request().method() === "POST");
  const refreshed = page.waitForResponse((response) => new URL(response.url()).pathname === `${auth}state` && response.request().method() === "GET");
  await page.getByRole("button", { name: "确认保存配置", exact: true }).click();
  expect((await saved).status()).toBe(200);
  expect((await refreshed).status()).toBe(200);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "角色管理", exact: true })).toBeVisible();
}

async function createProject(owner: BrowserContext, pmo: BrowserContext, customerId: number, name: string) {
  const requirement = await write(pmo, `${base}requirements`, { name, customer_id: customerId, business_type: "文本", pricing_method: "计件" });
  const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
  const draft = await write(owner, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `granular-${requirement.id}` });
  const ready = await write(owner, `${base}applications/${draft.id}`, { version: draft.version, project_name: name, task_type: "文本", start_date: "2026-10-01" }, "PATCH");
  const submitted = await write(owner, `${base}applications/${draft.id}/submit`, { version: ready.version });
  const approved = await write(pmo, `${base}applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
  return (await owner.request.get(`${base}projects/${approved.project_id}`)).json();
}

test("isolated signed cutover enables granular operations for ordinary PM", async ({ browser }) => {
  const context = await browser.newContext({ storageState: identities.pm1.storage });
  try {
    const response = await context.request.get("/api/v1/annotation-projects/capabilities");
    expect(response.status()).toBe(200);
    const capabilities = await response.json();
    expect(capabilities.permissions_mode).toBe("GRANULAR");
    expect(capabilities.operations["annotation.update_project_progress"]).toBe(true);
  } finally {
    await context.close();
  }
});

test("administrator previews role scopes, recipient writes own progress, then UI withdrawal denies browser and API", async ({ browser }, info) => {
  test.setTimeout(180_000);
  const admin = await session(browser, "permission_admin");
  const recipient = await session(browser, "recipient");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm2");
  try {
    const page = await admin.newPage();
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
    await page.goto("/permissions?tab=roles");
    await expect(page.getByRole("tab", { name: "角色管理", selected: true })).toBeVisible();
    const state = await (await admin.request.get(`${auth}state`)).json();
    const codes = ["view_available_requirements", "claim_requirement", "view_application", "edit_application", "submit_application", "view_project", "update_project_progress"];
    const labels = Object.fromEntries(state.catalog.map((row: {code: string; name: string}) => [row.code, row.name]));
    await page.getByRole("button", { name: "新建角色", exact: true }).click();
    await page.getByLabel("角色名称", { exact: true }).fill("合成细权浏览器角色");
    await page.getByLabel("说明", { exact: true }).fill("真实表单配置：全量查看、本人进展");
    const size = await page.getByLabel("说明", { exact: true }).boundingBox();
    expect(size!.height).toBeGreaterThan(20);
    expect(size!.width).toBeGreaterThan(100);
    await page.getByLabel("说明", { exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("granular-role-editor.png"), fullPage: true });
    console.log(`Synthetic role editor textarea: ${size!.width} x ${size!.height}px`);
    await page.getByLabel("变更原因", { exact: true }).fill("合成细权限角色预览发布");
    await page.getByRole("button", { name: "下一步：配置权限", exact: true }).click();
    await page.getByRole("button", { name: "添加权限", exact: true }).click();
    const picker = page.getByRole("dialog", { name: "添加角色权限", exact: true });
    for (const code of codes) {
      await picker.getByLabel("搜索权限", { exact: true }).fill(`annotation.${code}`);
      await picker.getByRole("checkbox", { name: labels[`annotation.${code}`], exact: true }).check();
    }
    await picker.getByRole("button", { name: "加入待保存配置", exact: true }).click();
    await expect(picker).toHaveCount(0);
    await savePreview(page, "合成细权限角色预览发布");
    await page.getByRole("tab", { name: "授权管理", exact: true }).click();
    await page.getByRole("button", { name: "新增授权", exact: true }).click();
    await choose(page, "角色", "合成细权浏览器角色");
    await choose(page, "授权人员", "合成细权接收人");
    const expandNew = page.getByRole("button", { name: /^展开全部分组/ });
    if (await expandNew.isVisible()) await expandNew.click();
    for (const code of codes) await page.getByRole("checkbox", { name: labels[`annotation.${code}`], exact: true }).check();
    await choose(page, `${labels["annotation.update_project_progress"]}数据范围`, "本人");
    await choose(page, `${labels["annotation.view_project"]}数据范围`, "全部");
    await savePreview(page, "合成全量读本人写授权");

    const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "细权限浏览器合成客户" });
    const own = await createProject(recipient, pmo, customer.customer_id, "细权限本人项目");
    const other = await createProject(pm, pmo, customer.customer_id, "细权限其他PM项目");
    expect((await recipient.request.get(`${base}projects/${other.project_id}`)).status()).toBe(200);
    expect((await request(recipient, `${base}projects/${other.project_id}`, { version: other.version, remarks: "越权" }, "PATCH")).status()).toBe(403);
    expect((await request(recipient, `${base}projects/${own.project_id}`, { version: own.version, project_name: "越权资料" }, "PATCH")).status()).toBe(403);
    expect((await pm.request.get(`${base}projects/${own.project_id}`)).status()).toBe(404);
    expect((await pmo.request.get(`${base}projects/${own.project_id}`)).status()).toBe(200);
    const employee = await recipient.newPage();
    employee.on("pageerror", (error) => errors.push(error.message));
    const ownLoaded = employee.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${own.project_id}` && response.request().method() === "GET");
    await employee.goto(`/projects/${own.project_id}`);
    const ownResponse = await ownLoaded;
    expect(ownResponse.status()).toBe(200);
    await ownResponse.finished();
    await expect(employee.getByRole("heading", { name: "细权限本人项目", exact: true })).toBeVisible();
    await expect(employee.getByRole("button", { name: "维护基础资料" })).toHaveCount(0);
    await expect(employee.getByText("创建申请快照", { exact: true })).toHaveCount(0);
    await expect(employee.getByRole("button", { name: "更新项目进展", exact: true })).toHaveCount(0);
    // Keep exact-action backend permission coverage after removing the detail editor.
    await write(recipient, `${base}projects/${own.project_id}`, { version: own.version, remarks: "细权合法进展已保存" }, "PATCH");
    await employee.reload();
    await employee.getByRole("tab", { name: "生命周期与风险", exact: true }).click();
    await expect(employee.getByText("细权合法进展已保存", { exact: true })).toBeVisible();
    const updated = await (await recipient.request.get(`${base}projects/${own.project_id}`)).json();
    expect(updated.remarks).toBe("细权合法进展已保存");

    await page.getByRole("tab", { name: "角色管理", exact: true }).click();
    await page.getByRole("searchbox", { name: "搜索角色" }).fill("合成细权浏览器角色");
    await page.getByRole("row", { name: /合成细权浏览器角色/ }).getByRole("button", { name: /编\s*辑/ }).click();
    await page.getByRole("button", { name: "添加权限", exact: true }).click();
    const editPicker = page.getByRole("dialog", { name: "添加角色权限", exact: true });
    await editPicker.getByLabel("搜索权限", { exact: true }).fill("annotation.update_project_progress");
    await editPicker.getByRole("checkbox", { name: labels["annotation.update_project_progress"], exact: true }).uncheck();
    await editPicker.getByRole("button", { name: "加入待保存配置", exact: true }).click();
    await expect(editPicker).toHaveCount(0);
    await savePreview(page, "浏览器撤回单独进展动作");
    const revokedProjectLoaded = employee.waitForResponse(response => new URL(response.url()).pathname === `${base}projects/${own.project_id}` && response.request().method() === "GET");
    await employee.reload();
    const revokedProjectResponse = await revokedProjectLoaded;
    expect(revokedProjectResponse.status()).toBe(200);
    await revokedProjectResponse.finished();
    await expect(employee.getByRole("heading", { name: "细权限本人项目", exact: true })).toBeVisible();
    await expect(employee.getByRole("button", { name: "更新项目进展", exact: true })).toHaveCount(0);
    expect((await request(recipient, `${base}projects/${own.project_id}`, { version: updated.version, remarks: "已撤权" }, "PATCH")).status()).toBe(403);
    await employee.getByRole("button", { name: "返回项目列表", exact: true }).click();
    await expect(employee).toHaveURL(/\/projects$/);
    // Removing one grant must explain the converted PM source that still applies.
    await page.getByRole("tab", { name: "授权管理", exact: true }).click();
    await page.getByRole("button", { name: "新增授权", exact: true }).click();
    await choose(page, "角色", "合成细权浏览器角色");
    await choose(page, "授权人员", "合成PM一");
    const expandTemp = page.getByRole("button", { name: /^展开全部分组/ });
    if (await expandTemp.isVisible()) await expandTemp.click();
    await page.getByRole("checkbox", { name: labels["annotation.view_project"], exact: true }).check();
    await choose(page, `${labels["annotation.view_project"]}数据范围`, "全部");
    await savePreview(page, "合成PM临时全量查看");
    await page.getByRole("tab", { name: "授权管理", exact: true }).click();
    await page.getByLabel("搜索授权对象或角色", { exact: true }).fill("合成细权浏览器角色");
    await page.getByRole("button", { name: /展开授权明细：合成PM一/ }).click();
    await page.getByRole("button", { name: "管理授权", exact: true }).click();
    await page.getByRole("switch", { name: "启用配置", exact: true }).uncheck();
    await savePreview(page, "撤回临时来源保留迁移来源");
    const explanation = await (await admin.request.get(`${auth}people/${identities.pm1.person_id}`)).json();
    const remaining = explanation.operations.find((operation: { permission_code: string }) => operation.permission_code === "annotation.view_project");
    expect(remaining.effective_scope).toBe("self");
    expect(remaining.allows.length).toBeGreaterThan(0);
    await page.getByRole("tab", { name: "人员权限查询", exact: true }).click();
    await choose(page, "查询人员", "合成PM一");
    const explanationRow = page.getByRole("row").filter({ has: page.getByRole("cell", { name: labels["annotation.view_project"], exact: true }) });
    await expect(explanationRow).toContainText("本人");
    await explanationRow.getByRole("button", { name: "展开", exact: true }).click();
    await expect(page.locator(".ant-table-expanded-row").first()).toContainText(remaining.allows[0].source);
    await choose(page, "查询人员", "合成PMO");
    const inherited = await (await admin.request.get(`${auth}people/${identities.pmo.person_id}`)).json();
    const inheritedView = inherited.operations.find((operation: { permission_code: string }) => operation.permission_code === "annotation.view_project");
    expect(inheritedView.effective_scope).toBe("all");
    const pmoExpand = explanationRow.getByRole("button", { name: "展开", exact: true });
    if (await pmoExpand.isVisible()) await pmoExpand.click();
    await expect(page.locator(".ant-table-expanded-row").first()).toContainText("合成PMO角色");
    const requirements = await pmo.newPage();
    requirements.on("pageerror", (error) => errors.push(error.message));
    requirements.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
    await requirements.goto("/requirements/new");
    const source = requirements.getByLabel("需求原文", { exact: true });
    await source.fill("项目名称：合成尺寸检查\n业务类型：文本标注");
    const sourceSize = await source.boundingBox();
    expect(sourceSize!.height).toBeGreaterThan(20);
    expect(sourceSize!.width).toBeGreaterThan(100);
    await requirements.getByRole("button", { name: "识别填充" }).click();
    await expect(requirements.getByLabel("需求名称", { exact: true })).toHaveValue("合成尺寸检查");
    console.log(`Requirement source textarea: ${sourceSize!.width} x ${sourceSize!.height}px; recognition/navigation functional`);
    expect(errors).toEqual([]);
    console.log("Real browser navigation completed; no page errors or administrator console errors.");
  } finally {
    await admin.close(); await recipient.close(); await pmo.close(); await pm.close();
  }
});

test("converted assignment and organization actors retain bounded APIs without personnel access", async ({ browser }) => {
  const assignment = await session(browser, "assignment_only");
  const organization = await session(browser, "organization_only");
  try {
    for (const context of [assignment, organization]) expect((await context.request.get("/api/v1/hr/people")).status()).toBe(403);
    expect((await assignment.request.get("/api/v1/hr/assignment-options")).status()).toBe(422);
    const optionResponse = await assignment.request.get(`/api/v1/hr/assignment-options?person_id=${identities.pmo.person_id}`);
    expect(optionResponse.status()).toBe(200);
    const options = await optionResponse.json();
    expect(options.departments.length).toBeGreaterThan(0);
    for (const row of [...options.departments, ...options.positions]) expect(Object.keys(row).sort()).toEqual(["code", "id", "name", "version"]);
    for (const row of options.managers) expect(Object.keys(row).sort()).toEqual(["employee_no", "id", "name"]);
    expect((await assignment.request.get(`/api/v1/hr/people/${identities.pmo.person_id}/assignments`)).status()).toBe(200);
    const command = { name: "组织专员合成部门", company_id: options.company_id, parent_id: options.company_id, status: "ACTIVE" };
    expect((await request(assignment, "/api/v1/organization/departments", command)).status()).toBe(403);
    const created = await write(organization, "/api/v1/organization/departments", command);
    expect(created.organization_name).toBe("组织专员合成部门");
    expect((await organization.request.get(`/api/v1/hr/people/${identities.pmo.person_id}/assignments`)).status()).toBe(403);
  } finally { await assignment.close(); await organization.close(); }
});
