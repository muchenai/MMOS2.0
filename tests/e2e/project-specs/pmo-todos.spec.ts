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

    await pmPage.goto(`/trials/${approved.project_id}`);
    await pmPage.getByRole("button", { name: "登记试标结果" }).click();
    await pmPage.getByLabel("试标结果", { exact: true }).click();
    await pmPage.locator(".ant-select-dropdown:visible .ant-select-item-option-content")
      .filter({ hasText: "试标失败" }).click();
    await pmPage.getByLabel("失败原因", { exact: true }).fill("试标验收未达标");
    await pmPage.getByLabel("经验总结", { exact: true }).fill("应提前检查样本");
    await pmPage.getByLabel("改进措施", { exact: true }).fill("增加样本预检");
    const recorded = pmPage.waitForResponse((response) =>
      /\/trials\/\d+\/result$/.test(response.url()) && response.request().method() === "POST"
    );
    await pmPage.getByRole("button", { name: "确认登记" }).click();
    expect((await recorded).status()).toBe(200);
    await expect(pmPage.getByText("试标失败", { exact: true }).first()).toBeVisible();
    await expect.poll(async () =>
      (await (await pm.request.get(`${base}projects/${approved.project_id}`)).json()).status
    ).toBe("TRIAL_FAILED");

    await pmoPage.goto(`/trials/${approved.project_id}`);
    await pmoPage.getByRole("button", { name: "进入复盘" }).click();
    await expect(pmoPage.getByText("项目复盘", { exact: true })).toBeVisible();
    await pmoPage.getByRole("button", { name: "确认复盘完成并结束项目" }).click();
    await pmoPage.getByRole("tooltip").getByRole("button", { name: "确认结束" }).click();
    await expect(pmoPage.getByText("项目结束", { exact: true })).toBeVisible();
    const finished = await (await pmo.request.get(`${base}projects/${approved.project_id}`)).json();
    expect(finished.status).toBe("ENDED");
    expect(finished.ended_on).toBeTruthy();
    await pmPage.reload();
    await expect(pmPage.getByRole("button", { name: "登记试标结果" })).toHaveCount(0);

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
    const initiated = await (await pmo.request.get("/api/v1/approvals/todos?tab=INITIATED")).json();
    expect(initiated.items.some((row: { application_id: number }) => row.application_id === direct.id)).toBe(false);
  } finally {
    await Promise.all([admin, pmo, pm].map((context) => context.close()));
  }
});
