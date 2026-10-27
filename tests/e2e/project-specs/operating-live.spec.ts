/** Real Session + Django + PostgreSQL acceptance; no mocked ERP responses. */
import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  const response = await context.request.get("/api/v1/iam/session");
  expect(response.status()).toBe(200);
  expect((await response.json()).authenticated).toBe(true);
  expect((await context.cookies()).some(cookie => cookie.httpOnly && cookie.name !== "erp_csrftoken")).toBe(true);
  return context;
}

async function write(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken");
  expect(csrf, "A real same-origin CSRF cookie must be issued").toBeTruthy();
  return context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf!.value, Origin: origin } });
}

async function grant(admin: BrowserContext, roleName: string, codes: string[], scope: "self" | "all") {
  const configure = async (change: Record<string, unknown>) => {
    const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
    expect(preview.status(), await preview.text()).toBe(200);
    const response = await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: (await preview.json()).preview_token });
    expect(response.status(), await response.text()).toBe(200);
    return response.json();
  };
  const role = await configure({ kind: "role", name: `合成经营验收-${roleName}`, permission_codes: codes, is_active: true, reason: "隔离经营流程验收授权" });
  await configure({ kind: "binding", role_id: role.id, target_type: "person", person_id: identities[roleName].person_id, is_active: true, scopes: codes.map(permission_code => ({ permission_code, scope })), reason: "隔离经营流程精确范围" });
}

test("real sessions create and edit a weekly report, PMO comments, finance remains read-only", async ({ browser }, info) => {
  test.setTimeout(150_000);
  const admin = await session(browser, "permission_admin");
  const pm = await session(browser, "pm1");
  const pmo = await session(browser, "pmo");
  const finance = await session(browser, "financial_operator");
  const other = await session(browser, "pm2");
  const contexts = [admin, pm, pmo, finance, other];
  try {
    await grant(admin, "pm1", ["annotation.view_operating_reports", "annotation.submit_operating_reports"], "self");
    await grant(admin, "pmo", ["annotation.view_operating_reports", "annotation.comment_operating_reports"], "all");
    await grant(admin, "financial_operator", ["annotation.view_operating_finance"], "all");
    await grant(admin, "pm2", ["annotation.view_operating_reports", "annotation.submit_operating_reports"], "self");
    const project = identities.output_source_project;
    const pmPage = await pm.newPage();
    await pmPage.goto("/");
    await pmPage.getByRole("combobox", { name: "经营项目", exact: true }).click();
    await pmPage.locator(".ant-select-dropdown:visible").getByText(`${project.code} · ${project.name}`, { exact: true }).click();
    await pmPage.getByRole("button", { name: "填写本周周报", exact: true }).click();
    const form = pmPage.getByRole("dialog");
    expect(await form.getByLabel("核对有效量", { exact: true }).inputValue()).toBe("");
    for (const [label, value] of [["核对有效量", "12.3401"], ["项目补贴（元）", "0"], ["额外成本（元）", "0"], ["关键偏差", "来源待维护，保留缺失状态"], ["应对措施", "后续补齐真实来源后重算"]]) await form.getByLabel(label, { exact: true }).fill(value);
    const createdResponse = pmPage.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname === `${base}operations/reports`);
    await form.getByRole("button", { name: "保存周补充", exact: true }).click();
    const createdHttp = await createdResponse;
    expect(createdHttp.status(), await createdHttp.text()).toBe(200);
    const created = await createdHttp.json();
    await expect(pmPage.getByRole("heading", { name: project.name, exact: true })).toBeVisible();
    expect(created).toMatchObject({ project_id: project.id, version: 1, checked_quantity: "12.3401", can_edit: true });
    expect(created.first_submitted_at).toBeTruthy();
    const reportId = created.id;
    const reportUrl = `${base}operations/reports/${reportId}`;

    await pmPage.getByRole("button", { name: "填写周补充", exact: true }).click();
    const editing = pmPage.getByRole("dialog");
    await editing.getByLabel("核对有效量", { exact: true }).fill("13.25");
    await editing.getByLabel("补充备注", { exact: true }).fill("真实浏览器更正记录");
    const updatedResponse = pmPage.waitForResponse(response => response.request().method() === "PATCH" && new URL(response.url()).pathname === reportUrl);
    await editing.getByRole("button", { name: "保存周补充", exact: true }).click();
    const updatedHttp = await updatedResponse;
    expect(updatedHttp.status(), await updatedHttp.text()).toBe(200);
    const updated = await updatedHttp.json();
    expect(updated).toMatchObject({ version: 2, checked_quantity: "13.25", remarks: "真实浏览器更正记录", first_submitted_at: created.first_submitted_at });
    expect(updated.audit.some((item: { actor_id: number; action: string }) => item.actor_id === identities.pm1.user_id && item.action === "updated")).toBe(true);

    const pmoPage = await pmo.newPage();
    await pmoPage.goto(`/workbench/reports/${reportId}`);
    await pmoPage.getByLabel("PMO批注", { exact: true }).fill("PMO已核对补充说明，来源缺失继续保留");
    const commentedResponse = pmoPage.waitForResponse(response => response.request().method() === "PATCH" && new URL(response.url()).pathname === `${reportUrl}/comment`);
    await pmoPage.getByRole("button", { name: "保存批注", exact: true }).click();
    const commentedHttp = await commentedResponse;
    expect(commentedHttp.status(), await commentedHttp.text()).toBe(200);
    const commented = await commentedHttp.json();
    expect(commented).toMatchObject({ comment_version: 1, version: 2, checked_quantity: "13.25", deviation: created.deviation });
    expect(commented.audit.some((item: { actor_id: number; action: string }) => item.actor_id === identities.pmo.user_id && item.action === "commented")).toBe(true);

    const financePage = await finance.newPage();
    await financePage.goto(`/workbench/reports/${reportId}`);
    await expect(financePage.getByRole("heading", { name: project.name, exact: true })).toBeVisible();
    await expect(financePage.getByRole("button", { name: "填写周补充", exact: true })).toHaveCount(0);
    await expect(financePage.getByRole("button", { name: "保存批注", exact: true })).toHaveCount(0);
    expect((await write(finance, reportUrl, { version: 2, remarks: "越权更正应拒绝" }, "PATCH")).status()).toBe(403);
    expect((await write(finance, `${reportUrl}/comment`, { version: 1, comment: "越权批注应拒绝" }, "PATCH")).status()).toBe(403);
    for (const context of [pm, pmo, finance]) {
      expect((await context.request.get(`${base}cash-journal`)).status()).toBe(403);
      expect((await context.request.get(`${base}cash-overview`)).status()).toBe(403);
    }
    expect([403, 404]).toContain((await other.request.get(reportUrl)).status());
    const finalReport = await (await pm.request.get(reportUrl)).json();
    expect(finalReport).toMatchObject({ version: 2, comment_version: 1, checked_quantity: "13.25", remarks: "真实浏览器更正记录" });
    expect(finalReport.issues.length, "Incomplete fixture sources must not become a fabricated complete result").toBeGreaterThan(0);
    await financePage.screenshot({ path: info.outputPath("operating-live-finance-readonly.png"), fullPage: true });
    await pmPage.setViewportSize({ width: 390, height: 844 });
    await expect(pmPage.getByRole("heading", { name: project.name, exact: true })).toBeVisible();
    expect(await pmPage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await pmPage.screenshot({ path: info.outputPath("operating-live-pm-mobile.png"), fullPage: true });
  } finally {
    for (const context of contexts) await context.close();
  }
});
