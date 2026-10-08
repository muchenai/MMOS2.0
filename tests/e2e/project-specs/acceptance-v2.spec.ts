import { mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_WEB_PORT ?? "4175"}`;
async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}
async function acceptanceTask(context: BrowserContext, acceptanceId: number) {
  const tasks = await (await context.request.get("/api/v1/approvals/todos?tab=PENDING&limit=100")).json();
  const task = tasks.items.find((row: { acceptance_id: number }) => row.acceptance_id === acceptanceId);
  expect(task).toBeTruthy();
  return task.id as number;
}
async function executingProject(admin: BrowserContext, pmo: BrowserContext, pm: BrowserContext, title: string) {
  const customer = await write(admin, `${base}customers`, { customer_name: `${title}客户` });
  const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
  const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
  const draft = await write(pm, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `claim-${title}` });
  const prepared = await write(pm, `${base}applications/${draft.id}`, { version: draft.version, project_name: title, task_type: "文本", start_date: "2026-10-01" }, "PATCH");
  const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: prepared.version });
  const approved = await write(pmo, `${base}applications/${draft.id}/review`, { version: submitted.version, decision: "APPROVE" });
  const trials = await (await pm.request.get(`${base}trials`)).json();
  const trial = trials.items.find((row: { project_id: number }) => row.project_id === approved.project_id);
  await write(pm, `${base}trials/${trial.trial_id}/result`, { version: trial.version, result: "SUCCESS" });
  const quote = await write(pm, `${base}quotations`, { project_id: approved.project_id, pricing_method: "计件", unit_price: "1", submit: true, idempotency_key: `quote-${title}` });
  await write(pmo, `${base}quotations/${quote.quote_id}/review`, { version: quote.version, decision: "APPROVE" });
  return approved.project_id as number;
}

test("paused final acceptance completes delivery while existing stages continue and finance confirms zero", async ({ browser }) => {
  test.setTimeout(150_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const title = `V2验收合成-${Date.now()}`;
    const id = await executingProject(admin, pmo, pm, title);
    const prior = await write(pm, `${base}acceptances`, { project_id: id, title: "待补一期", delivery_scope: "一期", amount: "100.00" });
    const project = await (await pm.request.get(`${base}projects/${id}`)).json();
    await write(pm, `${base}projects/${id}/delivery-action`, { version: project.version, action: "PAUSE", reason: "等待验收" });
    const page = await pm.newPage();
    await page.goto(`/projects/${id}/acceptances`);
    await page.getByRole("button", { name: "新增验收批次", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("批次名称", { exact: true }).fill("最终零金额验收");
    await dialog.getByLabel("交付范围", { exact: true }).fill("最终范围全部完成");
    await dialog.getByLabel("开始日期", { exact: true }).fill("2026-10-01");
    await dialog.getByLabel("结束日期", { exact: true }).fill("2026-10-08");
    await dialog.getByLabel("数据量描述", { exact: true }).fill("1000条");
    await dialog.getByRole("checkbox", { name: "最终验收批次" }).check();
    await page.setViewportSize({ width: 390, height: 844 });
    const bounds = await dialog.boundingBox();
    expect(bounds!.x).toBeGreaterThanOrEqual(0);
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
    mkdirSync(resolve("../../.data/projectline-ui"), { recursive: true });
    await page.screenshot({ path: resolve("../../.data/projectline-ui/acceptance-mobile.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await dialog.getByLabel("上传受控文件").first().setInputFiles({ name: "evidence.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") });
    await expect(dialog.getByRole("link", { name: /已关联附件/ })).toBeVisible();
    const submittedResponse = page.waitForResponse(response => /\/acceptances\/\d+\/submit$/.test(new URL(response.url()).pathname) && response.request().method() === "POST");
    await dialog.getByRole("button", { name: "保存并提交" }).click();
    const submitted = await (await submittedResponse).json();
    expect(submitted.acceptance_no).toMatch(/^\d{10}$/);
    const reviewPage = await pmo.newPage();
    await reviewPage.goto(`/todos/${await acceptanceTask(pmo, submitted.acceptance_id)}`);
    const finalReview = reviewPage.waitForResponse(response => /\/todos\/\d+\/review$/.test(new URL(response.url()).pathname) && response.request().method() === "POST");
    await reviewPage.getByRole("button", { name: "通过验收", exact: true }).click();
    expect((await finalReview).status()).toBe(200);
    await expect(reviewPage.getByRole("button", { name: "通过验收", exact: true })).toHaveCount(0);
    const completed = await (await pm.request.get(`${base}projects/${id}`)).json();
    expect(completed.status).toBe("DELIVERY_COMPLETED");
    expect(completed.ended_on).toBeTruthy();
    await page.reload();
    await expect(page.getByRole("button", { name: "新增验收批次", exact: true })).toHaveCount(0);
    const existing = page.getByRole("row", { name: /待补一期/ });
    await existing.getByRole("button", { name: "编辑批次", exact: true }).click();
    await dialog.getByLabel("开始日期", { exact: true }).fill("2026-10-01");
    await dialog.getByLabel("结束日期", { exact: true }).fill("2026-10-02");
    await dialog.getByLabel("数据量描述", { exact: true }).fill("补交100条");
    await dialog.getByLabel("上传受控文件").first().setInputFiles({ name: "stage.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGP8//8/AwMDEwMYAAAkBgMBXaJOiAAAAABJRU5ErkJggg==", "base64") });
    await expect(dialog.getByRole("link", { name: /已关联附件/ })).toBeVisible();
    const stageResponse = page.waitForResponse(response => response.url().endsWith(`/acceptances/${prior.acceptance_id}/submit`));
    await dialog.getByRole("button", { name: "保存并提交" }).click();
    const stage = await (await stageResponse).json();
    expect(stage.status).toBe("SUBMITTED");
    await reviewPage.goto(`/todos/${await acceptanceTask(pmo, stage.acceptance_id)}`);
    const stageReview = reviewPage.waitForResponse(response => /\/todos\/\d+\/review$/.test(new URL(response.url()).pathname) && response.request().method() === "POST");
    await reviewPage.getByRole("button", { name: "通过验收", exact: true }).click();
    expect((await stageReview).status()).toBe(200);
    await expect(reviewPage.getByRole("button", { name: "通过验收", exact: true })).toHaveCount(0);
    expect((await (await pm.request.get(`${base}projects/${id}`)).json()).status).toBe("DELIVERY_COMPLETED");
    const requests = await (await admin.request.get(`${base}billing-requests?project_id=${id}`)).json();
    const zero = requests.items.find((row: { acceptance_no: string }) => row.acceptance_no === submitted.acceptance_no);
    await page.goto("/acceptances");
    await page.getByRole("tab", { name: "已通过", exact: true }).click();
    const acceptedRow = page.getByRole("row", { name: new RegExp(submitted.acceptance_no) });
    await acceptedRow.getByRole("button", { name: "查看详情", exact: true }).click();
    await expect(page.getByRole("region", { name: "验收详情", exact: true })).toBeVisible();
    await page.screenshot({ path: resolve("../../.data/projectline-ui/acceptance-detail.png"), fullPage: true });
    await page.getByRole("button", { name: "返回列表", exact: true }).click();
    await expect(page.getByRole("tab", { name: "已通过", exact: true })).toHaveAttribute("aria-selected", "true");
    const financePage = await admin.newPage();
    await financePage.goto("/invoices");
    const invoiceRow = financePage.getByRole("row", { name: new RegExp(submitted.acceptance_no) });
    await invoiceRow.getByRole("button", { name: "查看详情", exact: true }).click();
    await expect(financePage.getByRole("region", { name: "开票事项详情", exact: true })).toBeVisible();
    await expect(financePage.getByRole("button", { name: "标记已到账", exact: true })).toHaveCount(0);
    await financePage.screenshot({ path: resolve("../../.data/projectline-ui/billing-detail.png"), fullPage: true });
    await financePage.getByRole("button", { name: "确认无需开票", exact: true }).click();
    await financePage.getByLabel("处理原因", { exact: true }).fill("合同无需开票");
    const zeroResponse = financePage.waitForResponse(response => response.url().endsWith(`/billing-requests/${zero.id}/complete-zero`));
    await financePage.getByRole("dialog").getByRole("button", { name: /^确\s*定$/ }).click();
    expect((await zeroResponse).status()).toBe(200);
    await expect(financePage.getByText("无需开票", { exact: true })).toBeVisible();
  } finally { await Promise.all([admin.close(), pmo.close(), pm.close()]); }
});
