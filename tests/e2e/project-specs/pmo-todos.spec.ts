import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";

const identities = JSON.parse(readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"));
const base = "/api/v1/annotation-projects/";

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({ storageState: identities[role].storage });
  await context.route("**/*", (route) => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await context.request.get("/api/v1/iam/session");
  return context;
}

async function write(context: BrowserContext, path: string, data: unknown, method = "POST") {
  const csrf = (await context.cookies()).find((cookie) => cookie.name === "erp_csrftoken")!;
  const response = await context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: "http://127.0.0.1:4175" } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

test("overview is one real API table and approval replaces the pending row", async ({ browser }) => {
  test.setTimeout(90_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const customer = await write(admin, `${base}customers`, { customer_name: "总览合成客户" });
    async function prepare(context: BrowserContext, name: string) {
      const requirement = await write(pmo, `${base}requirements`, {
        name, customer_id: customer.customer_id, business_type: "文本", pricing_method: "按量",
      });
      const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
      const draft = await write(context, `${base}requirements/${requirement.id}/claim`, {
        version: available.version, idempotency_key: `overview-${requirement.id}`,
      });
      return write(context, `${base}applications/${draft.id}`, {
        version: draft.version, start_date: "2026-10-01",
      }, "PATCH");
    }
    const direct = await prepare(pmo, "总览已创建项目");
    await write(pmo, `${base}applications/${direct.id}/direct-initiate`, { version: direct.version });
    const draft = await prepare(pm, "总览待审项目");
    const pending = await write(pm, `${base}applications/${draft.id}/submit`, { version: draft.version });
    const page = await pmo.newPage();
    await page.goto("/project-overview");
    await page.getByRole("searchbox", { name: "搜索项目" }).fill("总览");
    await page.getByRole("searchbox", { name: "搜索项目" }).press("Enter");
    await expect(page.getByRole("row", { name: /总览待审项目/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /总览已创建项目/ })).toBeVisible();
    await expect(page.getByRole("table")).toHaveCount(1);
    await expect(page.getByRole("tab", { name: "全部 2", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "已创建项目" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "我承接的项目" })).toHaveCount(0);
    const pmPage = await pm.newPage();
    await pmPage.goto("/project-overview");
    await pmPage.getByRole("searchbox", { name: "搜索项目" }).fill("总览");
    await pmPage.getByRole("searchbox", { name: "搜索项目" }).press("Enter");
    await expect(pmPage.getByRole("tab", { name: "全部 1", exact: true })).toBeVisible();
    await expect(pmPage.getByRole("row", { name: /总览待审项目/ })).toBeVisible();
    await expect(pmPage.getByRole("row", { name: /总览已创建项目/ })).toHaveCount(0);
    await page.getByRole("combobox", { name: "项目阶段" }).click();
    await page.getByTitle("立项申请（待审核）", { exact: true }).click();
    await expect(page.getByRole("row", { name: /总览已创建项目/ })).toHaveCount(0);
    await page.getByRole("combobox", { name: "项目状态" }).click();
    await page.getByTitle("待审核", { exact: true }).click();
    await expect(page.getByRole("row", { name: /总览待审项目/ })).toBeVisible();
    await expect(page.getByRole("tab", { name: "全部 1", exact: true })).toBeVisible();
    await page.getByRole("row", { name: /总览待审项目/ }).getByRole("button", { name: "详情", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/applications/${draft.id}$`));
    const approved = await write(pmo, `${base}applications/${draft.id}/review`, {
      version: pending.version, decision: "APPROVE", reason: "总览去重验收",
    });
    await page.goto("/project-overview");
    await page.getByRole("searchbox", { name: "搜索项目" }).fill("总览");
    await page.getByRole("searchbox", { name: "搜索项目" }).press("Enter");
    await expect(page.getByRole("tab", { name: "全部 2", exact: true })).toBeVisible();
    const row = page.getByRole("row", { name: /总览待审项目/ });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(approved.project_code);
    await row.getByRole("button", { name: "详情", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/projects/${approved.project_id}$`));
  } finally {
    await admin.close(); await pmo.close(); await pm.close();
  }
});

test("application candidates use one real API table and replace a claimed requirement with a draft", async ({ browser }) => {
  test.setTimeout(90_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const customer = await write(admin, `${base}customers`, { customer_name: "申请单表合成客户" });
    async function prepare(name: string) {
      const requirement = await write(pmo, `${base}requirements`, {
        name, customer_id: customer.customer_id, business_type: "文本", pricing_method: "按量",
        source_text: "申请单表机密原文",
      });
      return write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
    }
    const open = await prepare("申请单表开放需求");
    const claimed = await prepare("申请单表草稿项目");
    const draft = await write(pm, `${base}requirements/${claimed.id}/claim`, {
      version: claimed.version, idempotency_key: `candidates-${claimed.id}`,
    });
    const page = await pm.newPage();
    await page.goto("/applications");
    await page.getByRole("searchbox", { name: "搜索立项申请" }).fill("申请单表");
    await page.getByRole("searchbox", { name: "搜索立项申请" }).press("Enter");
    await expect(page.getByRole("row", { name: /申请单表草稿项目/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /申请单表开放需求/ })).toBeVisible();
    await expect(page.getByRole("table")).toHaveCount(1);
    await expect(page.getByRole("heading", { name: "待完善的申请" })).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "可承接需求" })).toHaveCount(0);
    await expect(page.getByText("申请单表机密原文")).toHaveCount(0);
    await page.getByRole("row", { name: /申请单表草稿项目/ }).getByRole("button", { name: "继续填写" }).click();
    await expect(page).toHaveURL(new RegExp(`/applications/${draft.id}$`));
    await page.goto("/applications");
    await page.getByRole("searchbox", { name: "搜索立项申请" }).fill("申请单表");
    await page.getByRole("searchbox", { name: "搜索立项申请" }).press("Enter");
    await page.getByRole("row", { name: /申请单表开放需求/ }).getByRole("button", { name: "查看并申请" }).click();
    await expect(page).toHaveURL(new RegExp(`/requirements/${open.id}$`));
    await write(pm, `${base}requirements/${open.id}/claim`, {
      version: open.version, idempotency_key: `candidates-${open.id}`,
    });
    await page.goto("/applications");
    await page.getByRole("searchbox", { name: "搜索立项申请" }).fill("申请单表");
    await page.getByRole("searchbox", { name: "搜索立项申请" }).press("Enter");
    const row = page.getByRole("row", { name: /申请单表开放需求/ });
    await expect(row).toHaveCount(1);
    await expect(row.getByRole("button", { name: "继续填写" })).toBeVisible();
    await expect(row.getByRole("button", { name: "查看并申请" })).toHaveCount(0);
    const candidates = await pm.request.get(`${base}applications/candidates?search=${encodeURIComponent("申请单表")}`);
    expect(candidates.status()).toBe(200);
    expect((await candidates.json()).count).toBe(2);
  } finally {
    await admin.close(); await pmo.close(); await pm.close();
  }
});

test("PM review, failed trial retrospective, and PMO direct initiation", async ({ browser }) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const customer = await write(admin, `${base}customers`, { customer_name: "待办合成客户" });
    async function application(context: BrowserContext, title: string) {
      const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "按量" });
      const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
      const draft = await write(context, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `todo-${requirement.id}` });
      return write(context, `${base}applications/${draft.id}`, { version: draft.version, project_name: title, task_type: "文本", start_date: "2026-10-01" }, "PATCH");
    }
    const draft = await application(pm, "待办审核验收项目");
    expect(draft.can_direct_initiate).toBe(false);
    const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: draft.version });
    expect(submitted.status).toBe("SUBMITTED");
    const pmPage = await pm.newPage();
    await pmPage.goto(`/applications/${draft.id}`);
    await expect(pmPage.getByRole("button", { name: "审核通过", exact: true })).toHaveCount(0);
    await expect(pmPage.getByRole("button", { name: "退回申请", exact: true })).toHaveCount(0);

    const pmoPage = await pmo.newPage();
    await pmoPage.goto(`/applications/${draft.id}`);
    await expect(pmoPage.getByRole("button", { name: "审核通过", exact: true })).toHaveCount(0);
    await pmoPage.goto("/todos");
    await pmoPage.getByRole("row", { name: /待办审核验收项目/ }).getByRole("button", { name: "处理", exact: true }).click();
    await pmoPage.getByLabel("处理原因", { exact: true }).fill("请补充后重新提交");
    await pmoPage.getByRole("button", { name: "退回申请", exact: true }).click();
    await expect(pmoPage.getByText("已退回", { exact: true }).first()).toBeVisible();
    const returned = await (await pm.request.get(`${base}applications/${draft.id}`)).json();
    expect(returned.status).toBe("RETURNED");
    await write(pm, `${base}applications/${draft.id}/submit`, { version: returned.version });
    await pmoPage.goto("/todos");
    await pmoPage.getByRole("row", { name: /待办审核验收项目/ }).getByRole("button", { name: "处理", exact: true }).click();
    await pmoPage.getByRole("button", { name: "通过并立项", exact: true }).click();
    await expect(pmoPage.getByText("已通过", { exact: true }).first()).toBeVisible();
    const approved = await (await pm.request.get(`${base}applications/${draft.id}`)).json();
    expect(approved.status).toBe("APPROVED");
    expect(approved.project_id).toBeTruthy();

    await pmPage.goto("/trials");
    const failedRow = pmPage.getByRole("row", { name: /待办审核验收项目/ });
    await failedRow.getByRole("button", { name: "试标失败" }).click();
    const recorded = pmPage.waitForResponse((response) =>
      /\/trials\/\d+\/result$/.test(response.url()) && response.request().method() === "POST"
    );
    await pmPage.getByRole("button", { name: "确认失败" }).click();
    expect((await recorded).status()).toBe(200);
    await expect(failedRow.getByRole("button", { name: "提交失败复盘" })).toBeVisible();
    await expect.poll(async () =>
      (await (await pm.request.get(`${base}projects/${approved.project_id}`)).json()).status
    ).toBe("RETROSPECTIVE");
    await failedRow.getByRole("button", { name: "提交失败复盘" }).click();
    await pmPage.getByRole("textbox", { name: "试标失败原因" }).fill("试标验收未达标");
    await pmPage.getByRole("textbox", { name: "失败复盘内容" }).fill("增加样本预检");
    await pmPage.getByRole("button", { name: "提交并结束项目" }).click();
    await expect(failedRow.getByText("项目结束")).toBeVisible();
    const finished = await (await pmo.request.get(`${base}projects/${approved.project_id}`)).json();
    expect(finished.status).toBe("ENDED");
    expect(finished.ended_on).toBeTruthy();
    await pmPage.reload();
    await expect(failedRow.getByRole("button", { name: "提交失败复盘" })).toHaveCount(0);

    const direct = await application(pmo, "PMO直接立项验收项目");
    expect(direct.can_direct_initiate).toBe(true);
    await pmoPage.goto(`/applications/${direct.id}`);
    await pmoPage.getByRole("button", { name: "确认立项", exact: true }).click();
    // Ant Design confirmation protects the irreversible business state change.
    const dialog = pmoPage.getByRole("tooltip");
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: /确认/ }).click();
    await expect.poll(async () => (await (await pmo.request.get(`${base}applications/${direct.id}`)).json()).status).toBe("APPROVED");
    const directResult = await (await pmo.request.get(`${base}applications/${direct.id}`)).json();
    expect(directResult.initiation_method).toBe("DIRECT");
    expect(directResult.review_history).toHaveLength(0);
    await pmoPage.goto("/trials");
    const passedRow = pmoPage.getByRole("row", { name: /PMO直接立项验收项目/ });
    await passedRow.getByRole("button", { name: "试标通过" }).click();
    await pmoPage.getByRole("button", { name: "确认通过" }).click();
    await expect.poll(async () =>
      (await (await pmo.request.get(`${base}projects/${directResult.project_id}`)).json()).status
    ).toBe("QUOTING");
    await pmoPage.goto("/quotations");
    await expect(pmoPage.getByText("PMO直接立项验收项目")).toBeVisible();
    const initiated = await (await pmo.request.get("/api/v1/approvals/todos?tab=INITIATED")).json();
    expect(initiated.items.some((row: { application_id: number }) => row.application_id === direct.id)).toBe(false);
  } finally {
    await Promise.all([admin, pmo, pm].map((context) => context.close()));
  }
});
