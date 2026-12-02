import { readFileSync } from "node:fs";
import { expect, test, type Browser, type Page, type Request } from "@playwright/test";

const base = "/api/v1/annotation-projects/";
type Role = "admin" | "pmo" | "pm1" | "pm2" | "outsider";
const identities = JSON.parse(
  readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"),
);

async function asRole(browser: Browser, role: Role) {
  const context = await browser.newContext({
    storageState: identities[role].storage,
  });
  // All business responses come from Django; reject accidental external traffic.
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    return url.hostname === "127.0.0.1" ? route.continue() : route.abort();
  });
  return { context, page: await context.newPage() };
}

async function choose(page: Page, label: string, text: string) {
  await page.getByLabel(label, { exact: true }).click();
  await page
    .locator(".ant-select-dropdown:visible .ant-select-item-option-content")
    .filter({ hasText: text })
    .click();
}
async function openHistory(page: Page) {
  await page.getByRole("button", { name: "更多操作", exact: true }).click();
  await page.getByRole("menuitem", { name: "状态记录", exact: true }).click();
}

async function readAfter(page: Page, label: string, path: string | RegExp, action: () => Promise<unknown>, status = 200) {
  const started = Date.now();
  const watched = new Set<Request>();
  const matches = (request: Request) => request.method() === "GET" && (
    typeof path === "string" ? new URL(request.url()).pathname === path : path.test(new URL(request.url()).pathname)
  );
  const log = (request: Request, event: string) => console.log(JSON.stringify({
    label, event, method: request.method(), path: new URL(request.url()).pathname, elapsed_ms: Date.now() - started,
  }));
  const onStart = (request: Request) => { if (matches(request)) { watched.add(request); log(request, "start"); } };
  const onFinished = (request: Request) => { if (watched.has(request)) log(request, "finished"); };
  const onFailed = (request: Request) => { if (watched.has(request)) log(request, "failed"); };
  page.on("request", onStart); page.on("requestfinished", onFinished); page.on("requestfailed", onFailed);
  // Bind completion to a new UI-triggered request, not an old in-flight response.
  const completed = page.waitForResponse(async response =>
    matches(response.request()) && watched.has(response.request()) && await response.finished() === null,
  ).then(async response => {
    const body = await response.json();
    expect(response.status(), `${label}: completed response status`).toBe(status);
    return body;
  });
  try {
    const [, body] = await Promise.all([action(), completed]);
    return body;
  } finally {
    page.off("request", onStart); page.off("requestfinished", onFinished); page.off("requestfailed", onFailed);
  }
}

test("real ERP forms enforce PM scope, reassignment, CSRF and immutable history", async ({
  browser,
}, info) => {
  test.setTimeout(120_000);
  const admin = await asRole(browser, "admin");
  const pmo = await asRole(browser, "pmo");
  const pm1 = await asRole(browser, "pm1");
  const pm2 = await asRole(browser, "pm2");
  const outsider = await asRole(browser, "outsider");
  try {
    await readAfter(admin.page, "customer-list", `${base}customers`, () => admin.page.goto("/customers"));
    await admin.page
      .getByRole("button", { name: "新建客户", exact: true })
      .click();
    await admin.page
      .getByLabel("客户名称", { exact: true })
      .fill("合成验收客户");
    await admin.page.getByLabel("客户全名", { exact: true }).fill("合成验收客户有限公司");
    await admin.page.getByLabel("纳税人识别号", { exact: true }).fill("SYNTHETIC-WORKFLOW");
    await readAfter(admin.page, "saved-customer-list", `${base}customers`,
      () => admin.page.getByRole("button", { name: "保存客户", exact: true }).click());
    await expect(
      admin.page.getByRole("cell", { name: "合成验收客户", exact: true }),
    ).toBeVisible();
    const customerList = await (await admin.context.request.get(`${base}customers`)).json();
    const customer = customerList.items.find(
      (item: { customer_name: string }) => item.customer_name === "合成验收客户",
    );
    expect(customer.project_prefix).toMatch(/^C\d{4}$/);

    await pmo.page.goto("/requirements/new");
    const sourceText =
      "需求ID：REQ-SYNTH-001\n项目名称：合成语料需求\n客户：合成验收客户\n业务类型：文本标注\n计价方式：计件\n密级标记：内部合成数据\n需求人数：3人";
    await pmo.page.getByLabel("原始需求文字", { exact: true }).fill(sourceText);
    await pmo.page.getByRole("button", { name: "识别并填充" }).click();
    await expect(pmo.page.getByLabel("需求 ID", { exact: true })).toHaveValue("REQ-SYNTH-001");
    await expect(pmo.page.getByLabel("需求名称", { exact: true })).toHaveValue("合成语料需求");
    await expect(pmo.page.getByText(`${customer.customer_code} · 合成验收客户`, { exact: true })).toBeVisible();
    await readAfter(pmo.page, "created-requirement", /^\/api\/v1\/annotation-projects\/requirements\/\d+$/,
      () => pmo.page.getByRole("button", { name: "创建需求", exact: true }).click());
    await expect(pmo.page).toHaveURL(/\/requirements\/\d+$/);
    const originalSource = pmo.page.getByRole("tab", { name: "原始需求", exact: true });
    await expect(originalSource).toHaveAttribute("aria-selected", "false");
    await originalSource.click();
    await expect(originalSource).toHaveAttribute("aria-selected", "true");
    await expect(pmo.page.getByText(sourceText, { exact: true })).toBeVisible();
    await expect(pmo.page.getByText(/需求 ID REQ-SYNTH-001/)).toBeVisible();
    await expect(pmo.page.getByRole("region", { name: "需求概况", exact: true }).getByText("计件", { exact: true })).toBeVisible();
    await pmo.page.getByRole("button", { name: "编辑需求", exact: true }).click();
    await choose(pmo.page, "计价方式", "包月");
    await readAfter(pmo.page, "saved-requirement", /^\/api\/v1\/annotation-projects\/requirements\/\d+$/,
      () => pmo.page.getByRole("button", { name: "保存需求", exact: true }).click());
    await expect(pmo.page.getByRole("region", { name: "需求概况", exact: true }).getByText("包月", { exact: true })).toBeVisible();
    await expect(originalSource).toHaveAttribute("aria-selected", "false");
    await originalSource.click();
    await expect(originalSource).toHaveAttribute("aria-selected", "true");
    await expect(pmo.page.getByText(sourceText, { exact: true })).toBeVisible();
    await readAfter(pmo.page, "requirement-list", `${base}requirements`, () => pmo.page.goto("/requirements"));
    await expect(pmo.page.getByRole("row", { name: /合成语料需求/ })).toContainText("REQ-SYNTH-001");

    await pmo.page.goto("/requirements/new");
    const applicationSource = "项目名称：合成立项申请需求\n客户：合成验收客户\n业务类型：文本标注\n计价方式：计件";
    await pmo.page.getByLabel("原始需求文字", { exact: true }).fill(applicationSource);
    await pmo.page.getByRole("button", { name: "识别并填充" }).click();
    await expect(pmo.page.getByLabel("需求名称", { exact: true })).toHaveValue("合成立项申请需求");
    await expect(pmo.page.getByText(`${customer.customer_code} · 合成验收客户`, { exact: true })).toBeVisible();
    await readAfter(pmo.page, "application-requirement", /^\/api\/v1\/annotation-projects\/requirements\/\d+$/,
      () => pmo.page.getByRole("button", { name: "创建需求", exact: true }).click());
    await expect(pmo.page).toHaveURL(/\/requirements\/\d+$/);
    const applicationRequirementId = Number(new URL(pmo.page.url()).pathname.split("/").pop());
    const generatedRequirement = await (await pmo.context.request.get(`${base}requirements/${applicationRequirementId}`)).json();
    expect(generatedRequirement.requirement_code).toMatch(/^REQ-\d+$/);
    await readAfter(pmo.page, "submitted-requirement", `${base}requirements/${applicationRequirementId}`,
      () => pmo.page.getByRole("button", { name: "提交校验" }).click());
    await expect(pmo.page.getByRole("button", { name: "提交校验" })).toHaveCount(0);

    await readAfter(pm1.page, "application-candidates", `${base}applications/candidates`, () => pm1.page.goto("/applications"));
    await expect(pm1.page.getByRole("tab", { name: "可申请的项目" })).toBeVisible();
    await expect(pm1.page.getByRole("tab", { name: "待审核" })).toBeVisible();
    await expect(pm1.page.getByRole("tab", { name: "申请通过项目" })).toBeVisible();
    await expect(pm1.page.getByRole("row", { name: /合成立项申请需求/ })).toBeVisible();
    await readAfter(pm1.page, "claimable-requirement", `${base}requirements/${applicationRequirementId}`,
      () => pm1.page.getByRole("row", { name: /合成立项申请需求/ }).getByRole("button", { name: "查看并申请" }).click());
    await expect(pm1.page).toHaveURL(new RegExp(`/requirements/${applicationRequirementId}$`));
    await expect(pm1.page.getByRole("button", { name: "发起立项申请" })).toBeVisible();
    await expect(pm1.page.getByText(applicationSource, { exact: true })).toHaveCount(0);
    await readAfter(pm1.page, "claimed-application", /^\/api\/v1\/annotation-projects\/applications\/\d+$/,
      () => pm1.page.getByRole("button", { name: "发起立项申请" }).click());
    await expect(pm1.page).toHaveURL(/\/applications\/\d+$/);
    const applicationId = Number(new URL(pm1.page.url()).pathname.split("/").pop());
    const roleOptions = await pm1.context.request.get(`${base}applications/${applicationId}/people-options?search=ROLE-E2E`);
    expect(roleOptions.status()).toBe(200);
    const rolePerson = (await roleOptions.json()).items[0];
    expect(rolePerson.label).toBe("合成角色人员 · ROLE-E2E");
    const application = await (await pm1.context.request.get(`${base}applications/${applicationId}`)).json();
    expect(application.requirement_id).toBe(applicationRequirementId);
    expect(application.status).toBe("EDITING");
    await expect(pm1.page.getByLabel("项目名称", { exact: true })).toHaveValue("合成立项申请需求");
    await expect(pm1.page.getByLabel("任务类型", { exact: true })).toHaveValue("文本标注");
    await pm1.page.getByLabel("项目名称", { exact: true }).fill("合成申请调整项目");
    await pm1.page.getByLabel("起始日期", { exact: true }).fill("2026-10-01");
    await choose(pm1.page, "密级", "L2");
    await expect(pm1.page.getByLabel("风险等级", { exact: true })).toHaveCount(0);
    await expect(pm1.page.getByLabel("创建用途", { exact: true })).toHaveCount(0);
    for (const label of ["PA", "QA 负责人", "代理 PM", "带教 PM"]) {
      const selector = pm1.page.getByRole("combobox", { name: label, exact: true });
      await selector.click({ timeout: 10_000 });
      await selector.fill("ROLE-E2E", { timeout: 10_000 });
      const listId = await selector.getAttribute("aria-controls");
      expect(listId).toBeTruthy();
      await pm1.page.locator(".ant-select-dropdown")
        .filter({ has: pm1.page.locator(`[id="${listId}"]`) })
        .locator(".ant-select-item-option-content")
        .filter({ hasText: "合成角色人员 · ROLE-E2E" }).click({ timeout: 10_000 });
    }
    await readAfter(pm1.page, "submitted-application", `${base}applications/${applicationId}`,
      () => pm1.page.getByRole("button", { name: "提交审核" }).click());
    await expect(pm1.page.getByRole("button", { name: "提交审核" })).toHaveCount(0);
    const submittedApplication = await (await pm1.context.request.get(`${base}applications/${applicationId}`)).json();
    expect(submittedApplication.status).toBe("SUBMITTED");
    for (const role of ["pa", "qa_lead", "deputy_pm", "mentor_pm"]) {
      if (role === "pa" || role === "qa_lead") expect(submittedApplication.snapshot[`${role}_ids`]).toEqual([rolePerson.id]);
      else expect(submittedApplication.snapshot[`${role}_id`]).toBe(rolePerson.id);
      expect(submittedApplication.snapshot[role]).toBe("合成角色人员");
    }
    expect(submittedApplication.snapshot.project_name).toBe("合成申请调整项目");
    const sourceAfterApplication = await (await pmo.context.request.get(`${base}requirements/${applicationRequirementId}`)).json();
    expect(sourceAfterApplication.name).toBe("合成立项申请需求");
    await readAfter(pm1.page, "application-candidates-return", `${base}applications/candidates`, () => pm1.page.goto("/applications"));
    await readAfter(pm1.page, "submitted-application-list", `${base}applications`,
      () => pm1.page.getByRole("tab", { name: "待审核" }).click());
    await expect(pm1.page.getByRole("row", { name: /合成申请调整项目/ })).toBeVisible();

    async function createProject(name: string, pm: string, parent?: string) {
      await pmo.page.goto("/projects/new");
      await choose(pmo.page, "来源需求", "合成语料需求");
      await pmo.page.getByLabel("用途", { exact: true }).fill("集成验收试标");
      await pmo.page.getByLabel("项目名称", { exact: true }).fill(name);
      await choose(pmo.page, "项目 PM", pm);
      if (parent) {
        const selector = pmo.page.getByRole("combobox", { name: "父项目", exact: true });
        await selector.click();
        const searched = pmo.page.waitForResponse(response => {
          const url = new URL(response.url());
          return response.request().method() === "GET" && url.pathname === `${base}options/parents`
            && url.searchParams.get("search") === parent;
        });
        await selector.fill(parent);
        expect((await searched).status()).toBe(200);
        await pmo.page.locator(".ant-select-dropdown:visible .ant-select-item-option-content")
          .filter({ hasText: parent }).click();
      }
      await readAfter(pmo.page, "created-project", /^\/api\/v1\/annotation-projects\/projects\/\d+$/,
        () => pmo.page.getByRole("button", { name: "创建项目", exact: true }).click());
      await expect(pmo.page).toHaveURL(/\/projects\/\d+$/);
      await expect(
        pmo.page.getByRole("button", { name: "更多操作", exact: true }),
      ).toBeVisible();
      const id = Number(new URL(pmo.page.url()).pathname.split("/").pop());
      const response = await pmo.context.request.get(`${base}projects/${id}`);
      expect(response.status()).toBe(200);
      const project = await response.json();
      return { ...project, id: project.project_id };
    }
    const parent = await createProject("合成父项目", "合成PM二");
    const child = await createProject("合成子项目", "合成PM一", parent.project_code);
    expect(child.project_code).toMatch(new RegExp(`^${customer.project_prefix}\\d{8}\\d{4,}$`));
    expect(child.project_code).not.toBe(parent.project_code);
    expect(child.status).toBe("WAITING_TRIAL");

    const projectsLoaded = pm1.page.waitForResponse(response =>
      new URL(response.url()).pathname === `${base}projects` && response.request().method() === "GET"
    );
    await pm1.page.goto("/projects");
    const projectsResponse = await projectsLoaded;
    expect(projectsResponse.status()).toBe(200);
    expect(await projectsResponse.finished()).toBeNull();
    await expect(pm1.page.getByRole("row", { name: /合成子项目/ })).toBeVisible();
    await expect(pm1.page.getByRole("row", { name: /合成父项目/ })).toHaveCount(0);
    // Shared runner fixtures legitimately contain other PM-owned QUOTING rows.
    // Isolate this case's project before asserting the status intersection.
    const searched = pm1.page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === `${base}projects` && url.searchParams.get("search") === child.project_code;
    });
    await pm1.page.getByRole("searchbox", { name: "搜索项目" }).fill(child.project_code);
    await pm1.page.getByRole("searchbox", { name: "搜索项目" }).press("Enter");
    expect((await (await searched).json()).count).toBe(1);
    await pm1.page.getByRole("button", { name: "筛选" }).click();
    const filtered = pm1.page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === `${base}projects` && url.searchParams.get("search") === child.project_code
        && url.searchParams.get("status") === "QUOTING";
    });
    await choose(pm1.page, "项目状态", "报价中");
    expect((await (await filtered).json()).count).toBe(0);
    await expect(pm1.page.getByText("没有符合条件的项目")).toBeVisible();
    const clearStartedAt = Date.now();
    const isClearedList = (request: Request) => {
      const url = new URL(request.url());
      return request.method() === "GET" && url.pathname === `${base}projects`
        && !url.searchParams.get("search") && !url.searchParams.has("status")
        && url.searchParams.get("offset") === "0" && url.searchParams.get("limit") === "20";
    };
    const logClear = (phase: string, request: Request, error?: string) => {
      if (!isClearedList(request)) return;
      console.log("clear-filter evidence", JSON.stringify({
        phase, elapsed_ms: Date.now() - clearStartedAt, method: request.method(),
        path: `${base}projects`, search_empty: true, status_absent: true, offset: 0, limit: 20,
        ...(error ? { network_error: /^[\w:]+$/.test(error) ? error : "request failed" } : {}),
      }));
    };
    const clearRequestStarted = (request: Request) => logClear("request-start", request);
    const clearRequestFinished = (request: Request) => logClear("request-finished", request);
    const clearRequestFailed = (request: Request) => logClear("request-failed", request, request.failure()?.errorText);
    pm1.page.on("request", clearRequestStarted);
    pm1.page.on("requestfinished", clearRequestFinished);
    pm1.page.on("requestfailed", clearRequestFailed);
    // Arm before the actual UI action; a direct API read cannot certify this reload.
    const cleared = pm1.page.waitForResponse(response => isClearedList(response.request()));
    try {
      await pm1.page.getByRole("button", { name: "清除条件" }).click();
      const response = await cleared;
      expect(response.status()).toBe(200);
      expect(await response.finished()).toBeNull();
      const body = await response.json();
      const ids = body.items.map((item: { project_id: number }) => item.project_id);
      console.log("clear-filter evidence", JSON.stringify({
        phase: "response-body", elapsed_ms: Date.now() - clearStartedAt, status: response.status(),
        count: body.count, child_included: ids.includes(child.id), parent_excluded: !ids.includes(parent.id),
      }));
      expect(ids).toContain(child.id);
      expect(ids).not.toContain(parent.id);
    } finally {
      pm1.page.off("request", clearRequestStarted);
      pm1.page.off("requestfinished", clearRequestFinished);
      pm1.page.off("requestfailed", clearRequestFailed);
    }
    await expect(pm1.page.getByRole("row", { name: /合成子项目/ })).toBeVisible();
    await pm1.page.getByRole("button", { name: "列配置" }).click();
    await pm1.page.getByRole("checkbox", { name: "风险等级" }).uncheck();
    await pm1.page.getByRole("button", { name: "应用配置" }).click();
    await expect(pm1.page.getByRole("columnheader", { name: "风险等级" })).toHaveCount(0);
    await readAfter(pm1.page, "persisted-project-columns", `${base}projects`, () => pm1.page.reload());
    await expect(pm1.page.getByRole("columnheader", { name: "项目阶段" })).toBeVisible();
    await expect(pm1.page.getByRole("columnheader", { name: "风险等级" })).toHaveCount(0);
    await expect(pm1.page.getByRole("columnheader", { name: "项目阶段" })).toBeVisible();

    await readAfter(pm1.page, "pm-child-detail", `${base}projects/${child.id}`, () => pm1.page.goto(`/projects/${child.id}`));
    await expect(pm1.page.locator("#page-title")).toContainText("合成子项目");
    await expect(
      pm1.page.getByText(parent.project_code, { exact: false }).first(),
    ).toBeVisible();
    await readAfter(pm1.page, "pm-child-reload", `${base}projects/${child.id}`, () => pm1.page.reload());
    await expect(pm1.page.locator("#page-title")).toContainText("合成子项目");
    expect(
      (await pm1.context.request.get(`${base}projects/${parent.id}`)).status(),
    ).toBe(404);
    expect(
      (
        await pm1.context.request.get(`${base}projects/${parent.id}/history`)
      ).status(),
    ).toBe(404);
    expect(
      (await pm1.context.request.get(`${base}options/people`)).status(),
    ).toBe(403);
    const scoped = await (
      await pm1.context.request.get(`${base}projects?search=${encodeURIComponent("合成子项目")}`)
    ).json();
    expect(scoped.count).toBe(1);
    expect(
      scoped.items.map((item: { project_id: number }) => item.project_id),
    ).toEqual([child.id]);
    // Actual authenticated write without CSRF must be rejected by Django.
    expect(
      (
        await pm1.context.request.patch(`${base}projects/${child.id}`, {
          data: {
            version: child.version,
            remarks: "missing csrf must not persist",
          },
        })
      ).status(),
    ).toBe(403);
    const csrf = (await pm1.context.cookies()).find(
      (cookie) => cookie.name === "erp_csrftoken",
    )!;
    // Current LEGACY PM editing includes basics; granular exact-action denial
    // is exercised separately by the granular and scoped layout workflows.
    const basics = await pm1.context.request.patch(`${base}projects/${child.id}`, {
          headers: {
            "X-CSRFToken": csrf.value,
            Origin: `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`,
          },
          data: { version: child.version, terminal: "PM当前基础资料" },
        });
    expect(basics.status()).toBe(200);
    expect((await basics.json()).terminal).toBe("PM当前基础资料");
    await readAfter(pm1.page, "pm-basics-reload", `${base}projects/${child.id}`, () => pm1.page.reload());
    await pm1.page
      .getByRole("button", { name: "编辑资料", exact: true })
      .click();
    await expect(pm1.page.getByLabel("项目名称", { exact: true })).toBeVisible();
    await expect(
      pm1.page.getByRole("button", { name: "改派 PM", exact: true }),
    ).toHaveCount(0);
    await pm1.page
      .getByLabel("备注", { exact: true })
      .fill("PM一浏览器填写备注");
    await pm1.page
      .getByLabel("管理文档", { exact: true })
      .fill("https://example.invalid/synthetic");
    await pm1.page
      .getByLabel("关键进展", { exact: true })
      .fill("合成试标准备完成");
    const updated = pm1.page.waitForResponse(
      (response) =>
        response.url().endsWith(`/projects/${child.id}`) &&
        response.request().method() === "PATCH",
    );
    await readAfter(pm1.page, "saved-project-progress", `${base}projects/${child.id}`,
      () => pm1.page.getByRole("button", { name: "保存项目", exact: true }).click());
    expect((await updated).status()).toBe(200);
    await expect(pm1.page.getByLabel("关键进展", { exact: true })).toHaveCount(
      0,
    );
    await pm1.page.getByRole("tab", { name: "生命周期与风险", exact: true }).click();
    await expect(
      pm1.page.getByText("合成试标准备完成", { exact: true }).first(),
    ).toBeVisible();
    await pm1.page.screenshot({
      path: info.outputPath("pm-child-summary.png"),
      fullPage: true,
    });

    // No view_project capability: the route rejects before mounting a detail loader.
    await readAfter(outsider.page, "outsider-route-capabilities", `${base}capabilities`,
      () => outsider.page.goto(`/projects/${child.id}`));
    await expect(
      outsider.page.getByText("对象不存在或当前账号无权访问", { exact: true }),
    ).toBeVisible();
    await expect(
      outsider.page.getByText("合成子项目", { exact: true }),
    ).toHaveCount(0);
    expect(
      (
        await outsider.context.request.get(`${base}projects/${child.id}`)
      ).status(),
    ).toBe(403);

    await readAfter(pmo.page, "pmo-project-reload", `${base}projects/${child.id}`, () => pmo.page.reload());
    await pmo.page.getByRole("button", { name: "更多操作" }).click();
    await pmo.page
      .getByRole("menuitem", { name: "改派 PM", exact: true })
      .click();
    await choose(pmo.page, "新 PM", "合成PM二");
    await pmo.page.getByLabel("改派原因", { exact: true }).fill("合成轮岗验收");
    const reassigned = pmo.page.waitForResponse(
      (response) =>
        response.url().endsWith(`/projects/${child.id}/reassign`) &&
        response.request().method() === "POST",
    );
    await readAfter(pmo.page, "reassigned-project", `${base}projects/${child.id}`,
      () => pmo.page.getByRole("button", { name: "确认改派", exact: true }).click());
    expect((await reassigned).status()).toBe(200);
    await expect(pmo.page.getByLabel("改派原因", { exact: true })).toHaveCount(
      0,
    );
    await readAfter(pmo.page, "reassignment-history", `${base}projects/${child.id}/history`,
      () => openHistory(pmo.page));
    await expect(
      pmo.page.getByText("合成轮岗验收", { exact: true }).first(),
    ).toBeVisible();
    for (const suffix of ["", "/history"]) {
      expect(
        (
          await pm1.context.request.get(`${base}projects/${child.id}${suffix}`)
        ).status(),
      ).toBe(404);
    }
    // History navigation remounts ProjectDetail; its initial object read denies first.
    await readAfter(pm1.page, "former-pm-object-denied", `${base}projects/${child.id}`,
      () => openHistory(pm1.page), 404);
    await expect(pm1.page.getByText(/当前无权访问或记录不存在/)).toBeVisible();
    await expect(
      pm1.page.getByText("合成试标准备完成", { exact: true }),
    ).toHaveCount(0);
    await readAfter(pm2.page, "new-pm-project", `${base}projects/${child.id}`, () => pm2.page.goto(`/projects/${child.id}`));
    await readAfter(pm2.page, "new-pm-project-reload", `${base}projects/${child.id}`, () => pm2.page.reload());
    await expect(pm2.page.locator("#page-title")).toContainText("合成子项目");
    await pm2.page.getByRole("tab", { name: "生命周期与风险", exact: true }).click();
    await expect(
      pm2.page.getByText("合成试标准备完成", { exact: true }).first(),
    ).toBeVisible();
    expect(
      (
        await pm2.context.request.get(`${base}projects/${child.id}/history`)
      ).status(),
    ).toBe(200);

    await pmo.page.getByRole("button", { name: "更多操作" }).click();
    await pmo.page
      .getByRole("menuitem", { name: "作废项目", exact: true })
      .click();
    await pmo.page.getByLabel("作废原因", { exact: true }).fill("合成验收完成");
    const voided = pmo.page.waitForResponse(
      (response) =>
        response.url().endsWith(`/projects/${child.id}/void`) &&
        response.request().method() === "POST",
    );
    await readAfter(pmo.page, "voided-project-history", `${base}projects/${child.id}/history`, () =>
      readAfter(pmo.page, "voided-project", `${base}projects/${child.id}`,
        () => pmo.page.getByRole("button", { name: "确认作废", exact: true }).click()));
    expect((await voided).status()).toBe(200);
    await expect(
      pmo.page.getByText("已作废", { exact: true }).first(),
    ).toBeVisible();
    await expect(
      pmo.page.getByText(child.project_code, { exact: false }).first(),
    ).toBeVisible();
    await expect(
      pmo.page.getByText("创建申请快照", { exact: true }),
    ).toBeVisible();
    await expect(
      pmo.page.getByRole("button", { name: "更新项目进展", exact: true }),
    ).toHaveCount(0);
    const history = await (
      await pmo.context.request.get(`${base}projects/${child.id}/history`)
    ).json();
    expect(
      history.operations.map(
        (operation: { action: string }) => operation.action,
      ),
    ).toEqual(
      expect.arrayContaining([
        "project.created",
        "project.updated",
        "project.reassigned",
        "project.voided",
      ]),
    );
    expect(history.application.snapshot.project_name).toBe("合成子项目");
    await pmo.page.screenshot({
      path: info.outputPath("pmo-voided-history.png"),
      fullPage: true,
    });

    // A real session loss during a loaded business page clears business UI on 401.
    await pm2.context.clearCookies();
    await readAfter(pm2.page, "lost-session-object", `${base}projects/${child.id}`,
      () => openHistory(pm2.page), 401);
    await expect(
      pm2.page.getByRole("button", { name: "使用飞书登录", exact: true }),
    ).toBeVisible();
    await expect(pm2.page.getByText("合成子项目", { exact: true })).toHaveCount(
      0,
    );
  } finally {
    await Promise.allSettled(
      [admin, pmo, pm1, pm2, outsider].map(({ context }) => context.close()),
    );
  }
});

test("personnel administrator creates a real internal person using the browser form", async ({
  browser,
}, info) => {
  const admin = await asRole(browser, "admin");
  try {
    await admin.page.goto("/people");
    await admin.page
      .getByRole("button", { name: "新建人员", exact: true })
      .click();
    await admin.page.getByLabel("员工编号", { exact: true }).fill("SYNTH-NEW");
    await admin.page.getByLabel("姓名", { exact: true }).fill("合成新增人员");
    const savedPerson = admin.page.waitForResponse(response =>
      response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/hr/people",
    );
    await readAfter(admin.page, "saved-person-list", "/api/v1/hr/people", async () => {
      await admin.page.getByRole("button", { name: "保存人员", exact: true }).click();
      expect((await savedPerson).status()).toBe(200);
    });
    await expect(admin.page.getByRole("dialog", { name: "新建人员", exact: true })).toHaveCount(0);
    async function searchCreatedPerson() {
      const searched = admin.page.waitForResponse(response => {
        const url = new URL(response.url());
        return response.request().method() === "GET" && url.pathname === "/api/v1/hr/people"
          && url.searchParams.get("search") === "SYNTH-NEW";
      });
      const search = admin.page.getByRole("searchbox", { name: "搜索人员", exact: true });
      await search.fill("SYNTH-NEW");
      await search.press("Enter");
      expect((await searched).status()).toBe(200);
    }
    await searchCreatedPerson();
    await expect(
      admin.page.getByRole("cell", { name: "合成新增人员", exact: true }),
    ).toBeVisible();
    await admin.page.reload();
    await searchCreatedPerson();
    await expect(
      admin.page.getByRole("cell", { name: /SYNTH-NEW/ }),
    ).toBeVisible();
    await admin.page.screenshot({
      path: info.outputPath("people-created.png"),
      fullPage: true,
    });
  } finally {
    await admin.context.close();
  }
});

test("PM starts an editing application from a separate available requirement", async ({ browser }) => {
  test.setTimeout(90_000);
  const admin = await asRole(browser, "admin");
  const pmo = await asRole(browser, "pmo");
  const pm = await asRole(browser, "pm1");
  pmo.page.setDefaultTimeout(15_000);
  const source = "只给 PMO 的客户原文：合成立项申请需求";
  try {
    await admin.page.goto("/customers");
    await admin.page.getByRole("button", { name: "新建客户", exact: true }).click();
    await admin.page.getByLabel("客户名称", { exact: true }).fill("合成申请客户");
    await admin.page.getByLabel("客户全名", { exact: true }).fill("合成申请客户有限公司");
    await admin.page.getByLabel("纳税人识别号", { exact: true }).fill("SYNTHETIC-APPLICATION");
    await admin.page.getByRole("button", { name: "保存客户", exact: true }).click();
    await expect(admin.page.getByRole("cell", { name: "合成申请客户", exact: true })).toBeVisible();

    await pmo.page.goto("/requirements/new");
    await choose(pmo.page, "客户", "合成申请客户");
    await pmo.page.getByLabel("原始需求文字", { exact: true }).fill(source);
    await pmo.page.getByLabel("需求名称", { exact: true }).fill("合成申请需求");
    await pmo.page.getByLabel("业务类型", { exact: true }).fill("文本标注");
    await test.step("计价方式只提供四种下拉选项", async () => {
      const pricing = pmo.page.getByLabel("计价方式", { exact: true });
      await expect(pricing).toHaveAttribute("role", "combobox");
      await pricing.click();
      const pricingOptions = pmo.page.locator(".ant-select-dropdown:visible .ant-select-item-option-content");
      await expect(pricingOptions).toHaveText(["包时", "包天", "包月", "计件"]);
      await pricingOptions.filter({ hasText: "计件" }).click();
      const select = pmo.page.locator(".ant-select").filter({ has: pricing });
      await select.hover();
      await select.locator(".ant-select-clear").click();
    });
    await pmo.page.getByRole("button", { name: "创建需求", exact: true }).click();
    await expect(pmo.page).toHaveURL(/\/requirements\/\d+$/);
    const requirementId = Number(new URL(pmo.page.url()).pathname.split("/").pop());
    expect((await (await pmo.context.request.get(`${base}requirements/${requirementId}`)).json()).pricing_method).toBe("");
    const originalSource = pmo.page.getByRole("tab", { name: "原始需求", exact: true });
    await expect(originalSource).toHaveAttribute("aria-selected", "false");
    await originalSource.click();
    await expect(originalSource).toHaveAttribute("aria-selected", "true");
    await expect(pmo.page.getByText(source, { exact: true })).toBeVisible();
    const submitted = pmo.page.waitForResponse((response) =>
      response.url().endsWith(`/requirements/${requirementId}/submit`) &&
      response.request().method() === "POST",
    );
    await pmo.page.getByRole("button", { name: "提交校验", exact: true }).click();
    expect((await submitted).status()).toBe(200);
    expect((await (await pmo.context.request.get(`${base}requirements/${requirementId}`)).json()).status).toBe("AVAILABLE");

    await pm.page.goto("/requirements");
    await pm.page.getByRole("button", { name: "合成申请需求", exact: true }).click();
    await expect(pm.page).toHaveURL(new RegExp(`/requirements/${requirementId}$`));
    await expect(pm.page.locator("#page-title")).toContainText("合成申请需求");
    await expect(pm.page.getByText(source, { exact: true })).toHaveCount(0);
    await expect(pm.page.getByText("原始需求文字", { exact: true })).toHaveCount(0);
    await expect(pm.page.getByRole("tab", { name: "原始需求", exact: true })).toHaveCount(0);
    await expect(pm.page.getByRole("button", { name: "编辑需求" })).toHaveCount(0);
    await expect(pm.page.getByRole("button", { name: "提交校验" })).toHaveCount(0);
    const claimed = pm.page.waitForResponse((response) =>
      response.url().endsWith(`/requirements/${requirementId}/claim`) &&
      response.request().method() === "POST",
    );
    await pm.page.getByRole("button", { name: "发起立项申请", exact: true }).click();
    expect((await claimed).status()).toBe(200);
    await expect(pm.page).toHaveURL(/\/applications\/\d+$/);
    await expect(pm.page.getByText("草稿", { exact: true })).toBeVisible();
  } finally {
    await Promise.allSettled([admin, pmo, pm].map(({ context }) => context.close()));
  }
});
