import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test, type Browser, type BrowserContext } from "@playwright/test";
import { mutationAndRefresh } from "./refresh-evidence";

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
  const response = await context.request.fetch(path, { method, data, headers: { "X-CSRFToken": csrf.value, Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}` } });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}

test("application candidates use one real API table and replace a claimed requirement with a draft", async ({ browser }) => {
  test.setTimeout(90_000);
  const admin = await session(browser, "permission_admin");
  const pmo = await session(browser, "pmo");
  const pm = await session(browser, "pm1");
  try {
    const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "申请单表合成客户" });
    async function prepare(name: string) {
      const requirement = await write(pmo, `${base}requirements`, {
        name, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件",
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
    await expect(page.locator(".ant-table-wrapper")).toHaveCount(1);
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
  const granted: Record<string, unknown>[] = [];
  try {
    const customer = await write(admin, `${base}customers`, { project_prefix: `P${randomUUID().replace(/-/g, "").slice(0, 11).toUpperCase()}`, customer_name: "待办合成客户" });
    async function application(context: BrowserContext, title: string) {
      const requirement = await write(pmo, `${base}requirements`, { name: title, customer_id: customer.customer_id, business_type: "文本", pricing_method: "计件" });
      const available = await write(pmo, `${base}requirements/${requirement.id}/submit`, { version: requirement.version });
      const draft = await write(context, `${base}requirements/${requirement.id}/claim`, { version: available.version, idempotency_key: `todo-${requirement.id}` });
      return write(context, `${base}applications/${draft.id}`, { version: draft.version, project_name: title, task_type: "文本", start_date: "2026-10-01" }, "PATCH");
    }
    const draft = await application(pm, "待办审核验收项目");
    expect(draft.can_direct_initiate).toBe(false);
    const submitted = await write(pm, `${base}applications/${draft.id}/submit`, { version: draft.version });
    expect(submitted.status).toBe("SUBMITTED");
    const legacyTodo = await pmo.request.get(`/api/v1/approvals/todos/${submitted.todo_id}`);
    expect(legacyTodo.status()).toBe(200);
    expect((await legacyTodo.json()).routing_mode).toBe("LEGACY");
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
    const returnControl = pmoPage.getByRole("button", { name: "退回申请", exact: true });
    await expect(returnControl).toBeVisible();
    const returnId = Number(new URL(pmoPage.url()).pathname.split("/").at(-1));
    const returnedEvidence = await mutationAndRefresh<{ id: number; status: string }, { id: number; status: string; application_id: number }>(
      pmoPage, "PMO return", `/api/v1/approvals/todos/${returnId}/review`, `/api/v1/approvals/todos/${returnId}`,
      () => returnControl.click(),
    );
    expect(returnedEvidence.post).toMatchObject({ id: draft.id, status: "RETURNED" });
    expect(returnedEvidence.refreshed).toMatchObject({ id: returnId, status: "RETURNED", application_id: draft.id });
    await expect(pmoPage.getByText("已退回", { exact: true }).first()).toBeVisible();
    const returned = await (await pm.request.get(`${base}applications/${draft.id}`)).json();
    expect(returned.status).toBe("RETURNED");
    await write(pm, `${base}applications/${draft.id}/submit`, { version: returned.version });
    await pmoPage.goto("/todos");
    await pmoPage.getByRole("row", { name: /待办审核验收项目/ }).getByRole("button", { name: "处理", exact: true }).click();
    const approveControl = pmoPage.getByRole("button", { name: "通过并立项", exact: true });
    await expect(approveControl).toBeVisible();
    await expect(approveControl).toBeEnabled();
    const todoId = Number(new URL(pmoPage.url()).pathname.split("/").at(-1));
    expect(todoId).toBeGreaterThan(0);
    const approvedEvidence = await mutationAndRefresh<
      { id: number; status: string; project_id: number },
      { id: number; status: string; application_id: number; project_id: null; can_review: boolean; routing_mode: string; application: { id: number; status: string; project_id: number } }
    >(
      pmoPage, "PMO approve", `/api/v1/approvals/todos/${todoId}/review`, `/api/v1/approvals/todos/${todoId}`,
      () => approveControl.click(),
    );
    expect(approvedEvidence.post).toMatchObject({ id: draft.id, status: "APPROVED" });
    expect(approvedEvidence.post.project_id).toBeGreaterThan(0);
    expect(approvedEvidence.refreshed).toMatchObject({
      id: todoId, status: "APPROVED", application_id: draft.id, project_id: null, can_review: false, routing_mode: "LEGACY",
      application: { id: draft.id, status: "APPROVED", project_id: approvedEvidence.post.project_id },
    });
    await expect(approveControl).toHaveCount(0);
    await expect(pmoPage.getByRole("button", { name: "退回申请", exact: true })).toHaveCount(0);
    await expect(pmoPage.getByText("已通过", { exact: true }).first()).toBeVisible();
    const approved = await (await pm.request.get(`${base}applications/${draft.id}`)).json();
    expect(approved.status).toBe("APPROVED");
    expect(approved.project_id).toBeTruthy();

    await pmPage.goto("/trials");
    const pmRow = pmPage.getByRole("row", { name: /待办审核验收项目/ });
    await expect(pmRow).toBeVisible();
    await expect(pmRow.getByRole("button", { name: /试标失败|试标成功/ })).toHaveCount(0);
    await pmoPage.goto("/trials");
    const failedRow = pmoPage.getByRole("row", { name: /待办审核验收项目/ });
    await failedRow.getByRole("button", { name: "试标失败" }).click();
    await pmoPage.getByRole("textbox", { name: "试标失败原因" }).fill("试标验收未达标");
    await pmoPage.getByRole("textbox", { name: "失败复盘内容" }).fill("增加样本预检");
    const recorded = pmoPage.waitForResponse((response) =>
      /\/trials\/\d+\/result$/.test(response.url()) && response.request().method() === "POST"
    );
    await pmoPage.getByRole("button", { name: "提交并结束项目" }).click();
    expect((await recorded).status()).toBe(200);
    await expect(failedRow.getByText("试标失败已结束")).toBeVisible();
    const finished = await (await pmo.request.get(`${base}projects/${approved.project_id}`)).json();
    expect(finished.status).toBe("ENDED");
    expect(finished.ended_on).toBeTruthy();
    await pmPage.reload();
    await expect(pmRow.getByText("试标失败已结束")).toBeVisible();
    await expect(pmRow.getByRole("button", { name: "提交失败复盘" })).toHaveCount(0);

    const directDraft = await application(pmo, "PMO直接立项验收项目");
    if (!directDraft.can_direct_initiate) {
      // Match the direct-initiation fixture's explicit prerequisites without sibling ordering.
      const explanationPath = `/api/v1/iam/authorization/people/${identities.pmo.person_id}`;
      const before = await (await admin.request.get(explanationPath)).json();
      expect(before.operations).toEqual(expect.arrayContaining([
        expect.objectContaining({ permission_code: "annotation.view_application", effective_scope: "all" }),
        expect.objectContaining({ permission_code: "annotation.direct_create_project", effective_scope: "all" }),
        expect.objectContaining({ permission_code: "annotation.edit_application", effective_scope: "self" }),
      ]));
      expect(directDraft.can_direct_initiate).toBe(false);
      for (const code of ["annotation.assign_application_pm", "annotation.edit_application"]) {
        const change = { kind: "exception", person_id: identities.pmo.person_id, effect: "allow",
          reason: "隔离合成PMO待办用例独立准备指定PM和申请编辑前置授权",
          scopes: [{ permission_code: code, scope: "all" }] };
        const preview = await write(admin, "/api/v1/iam/authorization/preview", change);
        const saved = await write(admin, "/api/v1/iam/authorization/save", { ...change, preview_token: preview.preview_token });
        granted.push({ ...change, id: saved.id });
      }
      const after = await (await admin.request.get(explanationPath)).json();
      expect(after.operations).toEqual(expect.arrayContaining([
        expect.objectContaining({ permission_code: "annotation.assign_application_pm", effective_scope: "all" }),
        expect.objectContaining({ permission_code: "annotation.edit_application", effective_scope: "all" }),
      ]));
    }
    const direct = await (await pmo.request.get(`${base}applications/${directDraft.id}`)).json();
    expect(direct.can_direct_initiate).toBe(true);
    await pmoPage.goto(`/applications/${direct.id}`);
    await pmoPage.getByRole("button", { name: "确认立项", exact: true }).click();
    // Ant Design confirmation protects the irreversible business state change.
    const dialog = pmoPage.getByRole("tooltip");
    await expect(dialog).toBeVisible();
    const directEvidence = await mutationAndRefresh<{ status: string }, { status: string }>(
      pmoPage, "PMO direct initiation", `${base}applications/${direct.id}/direct-initiate`,
      `${base}applications/${direct.id}`, () => dialog.getByRole("button", { name: /确认/ }).click(),
    );
    expect(directEvidence.post.status).toBe("APPROVED");
    expect(directEvidence.refreshed.status).toBe("APPROVED");
    await expect(pmoPage.getByRole("button", { name: "确认立项", exact: true })).toHaveCount(0);
    await expect.poll(async () => (await (await pmo.request.get(`${base}applications/${direct.id}`)).json()).status).toBe("APPROVED");
    const directResult = await (await pmo.request.get(`${base}applications/${direct.id}`)).json();
    expect(directResult.initiation_method).toBe("DIRECT");
    expect(directResult.review_history).toHaveLength(0);
    await pmoPage.goto("/trials");
    const passedRow = pmoPage.getByRole("row", { name: /PMO直接立项验收项目/ });
    await passedRow.getByRole("button", { name: "试标成功" }).click();
    await pmoPage.getByRole("button", { name: "确认成功" }).click();
    await expect.poll(async () =>
      (await (await pmo.request.get(`${base}projects/${directResult.project_id}`)).json()).status
    ).toBe("WAITING_QUOTE");
    const quotationsLoaded = pmoPage.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === `${base}projects` && response.request().method() === "GET";
    });
    await pmoPage.goto("/projects");
    const quotationsResponse = await quotationsLoaded;
    expect(quotationsResponse.status()).toBe(200);
    await quotationsResponse.finished();
    await expect(pmoPage.getByText("PMO直接立项验收项目")).toBeVisible();
    const initiated = await (await pmo.request.get("/api/v1/approvals/todos?tab=INITIATED")).json();
    expect(initiated.items.some((row: { application_id: number }) => row.application_id === direct.id)).toBe(false);
  } finally {
    try {
      for (const exception of granted) {
        const revoke = { ...exception, is_active: false, reason: "结束合成PMO待办用例，撤回临时例外" };
        const preview = await write(admin, "/api/v1/iam/authorization/preview", revoke);
        await write(admin, "/api/v1/iam/authorization/save", { ...revoke, preview_token: preview.preview_token });
      }
    } finally {
      await Promise.all([admin, pmo, pm].map((context) => context.close()));
    }
  }
});
