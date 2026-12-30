import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
test.use({ actionTimeout: 15_000 });
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

test("only PMO registers the pre-revision-7 failure with its required review", async ({ browser }, testInfo) => {
  test.setTimeout(90_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const title = `必填复盘-${Date.now()}`;
    const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: `${title}客户` });
    const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
    const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
    const draft = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `claim-${title}` });
    const ready = await write(pm, `${base}applications/${draft.id}`, { version: draft.version, start_date: "2026-10-13" }, "PATCH");
    const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: ready.version });
    const approved = await write(pmo, `${base}applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
    const pmPage = await pm.newPage();
    await pmPage.goto("/trials");
    const pmRow = pmPage.getByRole("row", { name: new RegExp(title) });
    await expect(pmRow).toBeVisible();
    await expect(pmRow.getByRole("button", { name: /试标失败|试标成功/ })).toHaveCount(0);
    const page = await pmo.newPage();
    const posts: string[] = [];
    page.on("request", request => { if (request.method() === "POST" && /\/trials\/\d+\//.test(request.url())) posts.push(new URL(request.url()).pathname); });
    await page.goto(`/trials/${approved.project_id}`);
    await page.getByRole("button", { name: "试标失败", exact: true }).click();
    let dialog = page.getByRole("dialog", { name: "提交失败复盘", exact: true });
    await dialog.getByRole("button", { name: /取\s*消/ }).click();
    expect(posts).toHaveLength(0);
    await page.getByRole("button", { name: "试标失败", exact: true }).click();
    dialog = page.getByRole("dialog", { name: "提交失败复盘", exact: true });
    await dialog.getByRole("button", { name: "提交并结束项目", exact: true }).click();
    await expect(dialog.getByText("请填写试标失败原因", { exact: true })).toBeVisible();
    await expect(dialog.getByText("请填写失败复盘内容", { exact: true })).toBeVisible();
    expect(posts).toHaveLength(0);
    expect((await (await pm.request.get(`${base}projects/${approved.project_id}`)).json()).status).toBe("TRIAL");
    await dialog.getByLabel("试标失败原因", { exact: true }).fill("准确率未达到约定标准");
    await dialog.getByLabel("失败复盘内容", { exact: true }).fill("补齐样本校准与交叉复核，复盘本次规则理解偏差。");
    await dialog.getByLabel("复盘资料链接", { exact: true }).fill("https://example.test/review");
    await page.screenshot({ path: testInfo.outputPath("failure-review.png"), animations: "disabled" });
    const finished = page.waitForResponse(response => /\/trials\/\d+\/result$/.test(new URL(response.url()).pathname) && response.request().method() === "POST");
    await dialog.getByRole("button", { name: "提交并结束项目", exact: true }).click();
    const response = await finished;
    expect(response.status()).toBe(200);
    expect(await response.json()).toMatchObject({ status: "FAILED", result: "FAILURE", project_status: "ENDED", retrospective_content: "补齐样本校准与交叉复核，复盘本次规则理解偏差。" });
    await expect(dialog).toHaveCount(0);
    expect(posts).toHaveLength(1);
    expect((await (await pm.request.get(`${base}projects/${approved.project_id}`)).json()).status).toBe("ENDED");
    await page.reload();
    await expect(page.getByRole("button", { name: "试标失败", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "提交失败复盘", exact: true })).toHaveCount(0);
  } finally { await admin.close(); await pmo.close(); await pm.close(); }
});
