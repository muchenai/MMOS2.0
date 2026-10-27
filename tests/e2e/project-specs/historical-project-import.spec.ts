import { readFileSync } from "node:fs";
import { expect, test, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;

async function write(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  return context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
}

test("historical import preserves source identity and real PM ownership without invented workflow", async ({ browser }, info) => {
  test.setTimeout(180_000);
  const admin = await browser.newContext({ storageState: identities.permission_admin.storage });
  const pmo = await browser.newContext({ storageState: identities.pmo.storage });
  const pm = await browser.newContext({ storageState: identities.pm1.storage });
  const otherPm = await browser.newContext({ storageState: identities.pm2.storage });
  const contexts = [admin, pmo, pm, otherPm];
  try {
    for (const context of contexts) {
      await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
      expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
    }
    for (const code of ["assign_application_pm", "view_application", "edit_application", "view_project", "edit_project_basics"]) {
      const change = { kind: "exception", person_id: identities.pmo.person_id, effect: "allow", reason: "合成历史项目导入测试", scopes: [{ permission_code: `annotation.${code}`, scope: "all" }] };
      const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
      expect(preview.status(), await preview.text()).toBe(200);
      const saved = await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: (await preview.json()).preview_token });
      expect(saved.status(), await saved.text()).toBe(200);
    }
    expect((await (await pm.request.get(`${base}historical-project-import/capabilities`)).json()).allowed).toBe(false);
    const customerResponse = await write(admin, `${base}customers`, { customer_name: "合成历史导入客户", customer_full_name: "合成历史导入客户有限公司", taxpayer_id: "SYNTHETIC-HISTORICAL" });
    expect(customerResponse.status()).toBe(200);
    const customer = await customerResponse.json();
    const row = { row_key: "history-e2e-1", project_code: "HIST-E2E-001", project_name: "合成历史出勤项目", pm_id: null, source_url: "https://example.com/source", source_label: "合成出勤来源（不含工资）", hold_reason: "", selected: true };
    const payload = { customer_id: customer.customer_id, rows: [row] };
    expect((await write(pm, `${base}historical-project-import/preview`, payload)).status()).toBe(403);
    const page = await pmo.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/projects");
    await page.getByRole("button", { name: "历史项目导入", exact: true }).click();
    await expect(page).toHaveURL(/\/projects\/historical-import$/);
    await page.getByLabel("导入客户", { exact: true }).click();
    await page.getByLabel("导入客户", { exact: true }).fill(customer.customer_name);
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: customer.customer_name }).click();
    await page.getByLabel("候选 JSON 文件", { exact: true }).setInputFiles({ name: "history.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({ rows: [row] })) });
    await expect(page.locator("main")).toContainText(row.project_name);
    expect(errors).toEqual([]);
    await expect(page.getByRole("button", { name: "确认导入", exact: true })).toBeDisabled();
    const candidate = page.getByRole("row").filter({ hasText: row.project_name });
    await candidate.getByRole("combobox", { name: "项目 PM", exact: true }).click();
    await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: "SYNTH-PM1" }).click();
    const checked = page.waitForResponse(response => response.url().endsWith("/historical-project-import/preview") && response.request().method() === "POST");
    await page.getByRole("button", { name: "预检", exact: true }).click();
    expect((await checked).status()).toBe(200);
    await expect(page.getByRole("button", { name: "确认导入", exact: true })).toBeEnabled();
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath("historical-import-mobile.png"), fullPage: true, animations: "disabled" });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: info.outputPath("historical-import-desktop.png"), fullPage: true, animations: "disabled" });
    await page.getByRole("button", { name: "确认导入", exact: true }).click();
    const confirmed = page.waitForResponse(response => response.url().endsWith("/historical-project-import/confirm") && response.request().method() === "POST");
    await page.getByRole("button", { name: "导入所选项目", exact: true }).click();
    const response = await confirmed;
    expect(response.status(), await response.text()).toBe(200);
    const result = await response.json();
    expect(result.created_count).toBe(1);
    const id = result.items[0].project_id;
    const replay = await write(pmo, `${base}historical-project-import/confirm`, response.request().postDataJSON());
    expect(replay.status()).toBe(200);
    expect((await replay.json()).replayed).toBe(true);
    const detail = await (await pm.request.get(`${base}projects/${id}`)).json();
    expect(detail.project_code).toBe(row.project_code);
    expect(detail.pm_id).toBe(identities.pm1.person_id);
    expect(detail.project_origin).toBe("HISTORICAL_IMPORT");
    expect(detail.requirement_id).toBeNull();
    expect(detail.status).toBe("OPERATING");
    expect((await otherPm.request.get(`${base}projects/${id}`)).status()).toBe(404);
    const history = await (await pmo.request.get(`${base}projects/${id}/history`)).json();
    expect(history.application).toBeNull();
    expect(history.statuses).toHaveLength(1);
    expect(history.statuses[0].from_status).toBe("");
    expect(history.statuses[0].to_status).toBe("OPERATING");
    await page.goto(`/projects/${id}`);
    await expect(page.getByRole("heading", { name: row.project_name, exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: /立项.*历史资料未提供/ }).first()).toBeVisible();
    const edit = await write(pmo, `${base}projects/${id}`, { version: detail.version, project_name: row.project_name, remarks: "合成历史项目维护验收" }, "PATCH");
    expect(edit.status(), await edit.text()).toBe(200);
    const maintained = await (await pmo.request.get(`${base}projects/${id}`)).json();
    expect(maintained.remarks).toBe("合成历史项目维护验收");
    expect(maintained.project_code).toBe(row.project_code);
    expect(maintained.historical_import_metadata.original_project_code).toBe(row.project_code);
    expect(errors).toEqual([]);
  } finally { await Promise.all(contexts.map(context => context.close())); }
});
