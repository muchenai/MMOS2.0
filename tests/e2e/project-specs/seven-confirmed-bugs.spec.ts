import { readFileSync, mkdirSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { resolve } from "node:path";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const fixtures = identities.seven_bugs;
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const captures = resolve("../../.data/seven-confirmed-bugs");
test.use({ actionTimeout: 15_000 });

async function session(browser: Browser, role = "permission_admin") {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function write(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(cookie => cookie.name === "erp_csrftoken")!;
  const response = await context.request.post(`${base}${path}`, { data, headers: { "X-CSRFToken": csrf.value, Origin: origin } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

test("third-row source header, empty workbook audit, complete output fields and restored columns", async ({ browser }) => {
  test.setTimeout(150_000);
  const context = await session(browser);
  const project = identities.output_source_project;
  mkdirSync(captures, { recursive: true });
  try {
    const page = await context.newPage();
    await page.goto("/outputs");
    await page.getByLabel("产出项目搜索", { exact: true }).fill(project.code);
    await page.getByLabel("产出项目搜索", { exact: true }).press("Enter");
    const row = page.getByRole("row").filter({ hasText: project.code });
    await row.getByRole("button", { name: "配置产出表", exact: true }).click();
    const modal = page.getByRole("dialog", { name: "产出来源配置" });
    await modal.getByLabel("来源类型", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible").getByText("文件上传", { exact: true }).click();
    const csv = [
      "合成说明：实际表头在第三行", "",
      "日期,工号,姓名,人员类型,项目名称,工作类型,质检通过量,外部人员类型,产出量,有效产出量",
      `${fixtures.today},SYNTH-PM1,合成PM一,内部,${project.name},标注,0,,5,5`,
      `${fixtures.today},,合成七项外部人员,外部,${project.name},标注,3,兼职,3,3`,
    ].join("\n");
    await modal.getByLabel("上传产出文件").setInputFiles({ name: "third-row.csv", mimeType: "text/csv", buffer: Buffer.from(csv, "utf8") });
    await expect(modal.getByText("third-row.csv", { exact: true })).toBeVisible();
    await modal.getByRole("button", { name: "下一步：预览字段", exact: true }).click();
    await modal.getByRole("button", { name: "查看列名详情", exact: true }).click();
    await expect(modal.getByText(/已匹配列：/).filter({ hasText: "质检通过量" }).filter({ hasText: "外部人员类型" })).toBeVisible();
    await page.screenshot({ path: resolve(captures, "source-third-row.png"), fullPage: true, animations: "disabled" });
    await modal.getByRole("button", { name: "下一步：确认配置", exact: true }).click();
    await modal.getByRole("button", { name: "保存产出配置", exact: true }).click();
    await expect(modal).toHaveCount(0);
    const config = await (await context.request.get(`${base}projects/${project.id}/output-config`)).json();
    expect(config).toMatchObject({ version: 1, status: "CONFIGURED" });
    const job = await write(context, `projects/${project.id}/output-sync-requests`, { version: config.version, date_from: fixtures.today, date_to: fixtures.today, idempotency_key: randomUUID(), reason: "合成七项验收" });
    await expect.poll(async () => (await (await context.request.get(`${base}output-jobs/${job.id}`)).json()).job.status, { timeout: 25_000 }).toBe("SUCCEEDED");
    await page.goto(`/outputs/projects/${project.id}`);
    await page.getByLabel("产出结束日期", { exact: true }).fill(fixtures.today);
    const internal = page.getByRole("row").filter({ has: page.getByRole("button", { name: "合成PM一", exact: true }) });
    await internal.getByRole("button", { name: "全部字段", exact: true }).click();
    let fields = page.getByRole("dialog", { name: "产出记录 · 全部字段" });
    await expect(fields.getByText("质检通过量", { exact: true })).toBeVisible();
    await expect(fields.getByText("外部人员类型", { exact: true })).toBeVisible();
    await expect(fields.locator("tr").filter({ hasText: "质检通过量" })).toContainText("0");
    await expect(fields).toHaveCSS("transform", "none");
    await page.screenshot({ path: resolve(captures, "output-all-fields.png"), animations: "disabled" });
    await fields.getByText("质检通过量", { exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: resolve(captures, "output-quality-zero.png"), animations: "disabled" });
    await page.keyboard.press("Escape");
    await expect(fields).toHaveCount(0);
    await page.getByRole("button", { name: "列配置", exact: true }).click();
    await page.getByRole("checkbox", { name: "显示列：质检通过量", exact: true }).check();
    await page.getByRole("checkbox", { name: "显示列：外部人员类型", exact: true }).check();
    await page.getByRole("button", { name: "恢复默认", exact: true }).click();
    await expect(page.getByRole("checkbox", { name: "显示列：质检通过量", exact: true })).not.toBeChecked();
    await page.reload();
    await page.getByRole("button", { name: "列配置", exact: true }).click();
    await expect(page.getByRole("checkbox", { name: "显示列：外部人员类型", exact: true })).not.toBeChecked();
    await page.screenshot({ path: resolve(captures, "output-default-columns.png"), fullPage: true, animations: "disabled" });
    await page.getByRole("button", { name: "列配置", exact: true }).click();
    await page.getByRole("button", { name: "合成七项外部人员", exact: true }).click();
    await page.getByRole("button", { name: "全部字段", exact: true }).click();
    fields = page.getByRole("dialog", { name: "产出记录 · 全部字段" });
    await expect(fields.getByText("兼职", { exact: true })).toBeVisible();
    await expect(fields.getByText("质检通过量", { exact: true })).toBeVisible();
    await expect(fields).toHaveCSS("transform", "none");
    await fields.getByText("兼职", { exact: true }).scrollIntoViewIfNeeded();
    await expect(fields.getByText("兼职", { exact: true })).toBeInViewport();
    await page.screenshot({ path: resolve(captures, "person-all-fields.png"), animations: "disabled" });

    await page.goto("/outputs");
    await page.getByLabel("产出项目搜索", { exact: true }).fill(project.code);
    await page.getByLabel("产出项目搜索", { exact: true }).press("Enter");
    await page.getByRole("row").filter({ hasText: project.code }).getByRole("button", { name: "修改产出表", exact: true }).click();
    await modal.getByLabel("上传产出文件").setInputFiles(fixtures.empty_file);
    await expect(modal.getByText("seven-empty.xlsx", { exact: true })).toBeVisible();
    const rejected = page.waitForResponse(response => response.request().method() === "PUT" && response.url().endsWith(`/projects/${project.id}/output-config`));
    await modal.getByRole("button", { name: "跳过预览直接保存", exact: true }).click();
    expect((await rejected).status()).toBe(422);
    const emptyError = modal.getByText(/文件为空，未找到有效表头/).first();
    await emptyError.scrollIntoViewIfNeeded();
    await expect(emptyError).toBeInViewport();
    await page.screenshot({ path: resolve(captures, "empty-workbook.png"), fullPage: true, animations: "disabled" });
    const unchanged = await (await context.request.get(`${base}projects/${project.id}/output-config`)).json();
    expect(unchanged).toMatchObject({ version: config.version, file_id: config.file_id });
    const history = await (await context.request.get(`${base}projects/${project.id}/history`)).json();
    expect(history.operations.filter((entry: { action: string }) => entry.action.includes("output") && entry.action.includes("fail"))).toHaveLength(1);
  } finally { await context.close(); }
});

test("parent options paginate all 71 entries and parent detail links only authorized children", async ({ browser }) => {
  test.setTimeout(90_000);
  const context = await session(browser);
  const pm = await session(browser, "pm1");
  try {
    const page = await context.newPage();
    await page.goto("/applications/subprojects/new");
    const parent = page.getByLabel("主项目", { exact: true });
    await parent.fill("七项验收分页主项目");
    await expect(page.getByText(/共\s*71/)).toBeVisible();
    await page.getByRole("button", { name: "下一页选项", exact: true }).click();
    await expect(page.getByText("共 71 项 · 第 2 页", { exact: true })).toBeVisible();
    await page.screenshot({ path: resolve(captures, "parent-options-page2.png"), fullPage: true, animations: "disabled" });
    await page.getByRole("button", { name: "下一页选项", exact: true }).click();
    await page.getByRole("button", { name: "下一页选项", exact: true }).click();
    await expect(page.getByRole("button", { name: "下一页选项", exact: true })).toBeDisabled();
    await parent.click();
    const lastOption = page.locator(".ant-select-dropdown:visible .ant-select-item-option").first();
    const selectedName = await lastOption.textContent();
    await lastOption.click();
    await expect(page.locator(".ant-select").filter({ has: parent })).toContainText(selectedName!.trim());
    await parent.click();
    await page.getByRole("button", { name: "上一页选项", exact: true }).click();
    await expect(page.locator(".ant-select").filter({ has: parent })).toContainText(selectedName!.trim());

    await page.goto(`/projects/${fixtures.parents[0].id}`);
    await expect(page.getByText("关联子项目", { exact: true })).toBeVisible();
    const child = page.getByRole("row").filter({ hasText: fixtures.children[0].name });
    await expect(child).toBeVisible();
    await expect(page.getByRole("row").filter({ hasText: fixtures.children[1].name })).toBeVisible();
    await page.screenshot({ path: resolve(captures, "parent-linked-children.png"), fullPage: true, animations: "disabled" });
    await child.getByRole("button", { name: "查看", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${fixtures.children[0].id}$`));
    const returnToParent = page.getByRole("button", { name: `SYNTH-SEVEN-01 · ${fixtures.parents[0].name}`, exact: true });
    await expect(returnToParent).toBeVisible();
    await page.screenshot({ path: resolve(captures, "child-return-to-parent.png"), fullPage: true, animations: "disabled" });
    await returnToParent.click();
    await expect(page).toHaveURL(new RegExp(`/projects/${fixtures.parents[0].id}$`));
    const pmPage = await pm.newPage();
    await pmPage.goto(`/projects/${fixtures.parents[0].id}`);
    await expect(pmPage.getByRole("row").filter({ hasText: fixtures.children[0].name })).toBeVisible();
    await expect(pmPage.getByRole("row").filter({ hasText: fixtures.children[1].name })).toHaveCount(0);
  } finally { await context.close(); await pm.close(); }
});
