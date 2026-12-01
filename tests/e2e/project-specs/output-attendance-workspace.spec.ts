import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import {
  expect,
  test,
  type Browser,
  type BrowserContext,
  type Locator,
  type Page,
} from "@playwright/test";

const identities = JSON.parse(
  readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"),
);
const base = "/api/v1/annotation-projects/";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
test.use({ actionTimeout: 15_000, screenshot: "only-on-failure" });

async function chooseVisibleOption(
  page: Page,
  control: Locator,
  value: string,
) {
  await control.click();
  await expect(control).toHaveAttribute("aria-controls", /^[A-Za-z0-9_:-]+$/);
  const listId = await control.getAttribute("aria-controls");
  expect(listId).toMatch(/^[A-Za-z0-9_:-]+$/);
  const popup = page
    .locator(".ant-select-dropdown:visible")
    .filter({ has: page.locator(`[id="${listId}"]`) });
  await expect(popup).toBeVisible();
  const option = popup
    .locator(".ant-select-item-option")
    .filter({ has: page.getByText(value, { exact: true }) });
  for (let index = 0; index < 8; index++) {
    if (await option.count()) {
      await option.click();
      await expect(popup).toHaveCount(0);
      return;
    }
    await popup
      .locator(".ant-select-dropdown-list-holder")
      .evaluate((element) => {
        element.scrollTop += 180;
      });
    await page.evaluate(
      () =>
        new Promise<void>((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
        ),
    );
  }
  await expect(option, `Dropdown option ${value}`).toBeVisible();
}

async function session(browser: Browser, role: string) {
  const context = await browser.newContext({
    storageState: identities[role].storage,
  });
  await context.route("**/*", (route) =>
    new URL(route.request().url()).hostname === "127.0.0.1"
      ? route.continue()
      : route.abort(),
  );
  expect((await context.request.get("/api/v1/iam/session")).status()).toBe(200);
  return context;
}
async function closeContexts(contexts: BrowserContext[]) {
  // A timed-out browser may already be closed; cleanup must preserve the original failure.
  const results = await Promise.allSettled(
    contexts.map((context) => context.close()),
  );
  for (const result of results) {
    if (
      result.status === "rejected" &&
      !/has been closed/.test(String(result.reason))
    )
      throw result.reason;
  }
}
async function write(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(
    (cookie) => cookie.name === "erp_csrftoken",
  )!;
  const response = await context.request.post(path, {
    data,
    headers: { "X-CSRFToken": csrf.value, Origin: origin },
  });
  expect(response.status(), await response.text()).toBe(200);
  return response.json();
}
async function grant(
  admin: BrowserContext,
  person: number,
  codes: string[],
  scope = "self",
) {
  const configure = async (change: Record<string, unknown>) => {
    const preview = await write(
      admin,
      "/api/v1/iam/authorization/preview",
      change,
    );
    return write(admin, "/api/v1/iam/authorization/save", {
      ...change,
      preview_token: preview.preview_token,
    });
  };
  const role = await configure({
    kind: "role",
    name: `合成作业页授权-${person}-${Date.now()}`,
    permission_codes: codes,
    is_active: true,
    reason: "隔离页面验收",
  });
  await configure({
    kind: "binding",
    role_id: role.id,
    target_type: "person",
    person_id: person,
    is_active: true,
    scopes: codes.map((permission_code) => ({ permission_code, scope })),
    reason: "隔离明确数据范围",
  });
}
function protocol(project: { protocol_path: string }) {
  return JSON.parse(readFileSync(project.protocol_path, "utf8"));
}
function ownedClock(now: string) {
  const path = identities.attendance_project.clock_path;
  if (
    !/^erp_e2e_[0-9a-f]{32}$/.test(process.env.POSTGRES_DB!) ||
    dirname(path) !== dirname(process.env.PROJECT_E2E_FIXTURES!) ||
    !path.endsWith("attendance-clock.json")
  )
    throw new Error("Runner-owned clock required");
  writeFileSync(path, JSON.stringify({ now }), "utf8");
}
const captures = resolve("../../.data/output-attendance-workspace-ui");

async function expectMobileTableUsable(page: Page, scope?: Locator) {
  const container = (scope || page).locator(".ant-table-container").first();
  await expect(container).toBeVisible();
  const dimensions = await container.evaluate((element) => ({
    width: element.clientWidth,
    stickyWidth: Array.from(
      element.querySelectorAll("thead tr:first-child th"),
    ).reduce(
      (total, cell) =>
        total +
        (getComputedStyle(cell).position === "sticky"
          ? cell.getBoundingClientRect().width
          : 0),
      0,
    ),
  }));
  expect(
    dimensions.stickyWidth,
    "Sticky columns must leave readable room for horizontal table content",
  ).toBeLessThanOrEqual(dimensions.width - 120);
}

test("workspace binds explicit aliases, syncs once and retains legacy detail links", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin"),
    pm = await session(browser, "pm1");
  const project = identities.output_workspace_project;
  const initial = protocol(project);
  const aliases: Record<string, string> = {
    产出量: "实际产量",
    有效产出量: "有效产量",
    项目结算工时: "结算工时",
    项目角色: "职务",
  };
  try {
    await grant(admin, identities.pm1.person_id, [
      "annotation.view_project_output_configuration",
      "annotation.manage_project_output_configuration",
      "annotation.view_project_output",
      "annotation.sync_project_output",
    ]);
    writeFileSync(
      project.protocol_path,
      JSON.stringify({
        ...initial,
        fail: false,
        hidden: [],
        forbidden: [],
        record_reads: 0,
        headers: initial.headers.map((key: string) => aliases[key] || key),
        records: initial.records.map(
          (row: { record_id: string; fields: Record<string, unknown> }) => ({
            ...row,
            fields: Object.fromEntries(
              Object.entries({ ...row.fields, 项目标识: project.code }).map(
                ([key, value]) => [aliases[key] || key, value],
              ),
            ),
          }),
        ),
      }),
      "utf8",
    );
    const page = await pm.newPage();
    await page.goto("/output-attendance");
    await page.getByLabel("产出项目搜索", { exact: true }).fill(project.code);
    await page.getByLabel("产出项目搜索", { exact: true }).press("Enter");
    const row = page.getByRole("row").filter({ hasText: project.code });
    await expect(row.getByText("未配置", { exact: true })).toBeVisible();
    await row.getByRole("button", { name: "配置来源", exact: true }).click();
    const binding = page.getByRole("dialog", {
      name: "产出来源配置",
      exact: true,
    });
    await binding
      .getByLabel("飞书产出表格链接", { exact: true })
      .fill(project.table_url);
    await binding
      .getByRole("button", { name: "预览字段", exact: true })
      .click();
    // The UI requires a deliberate selection for each suggested alias.
    for (const [target, source] of Object.entries(aliases)) {
      await chooseVisibleOption(
        page,
        binding.getByLabel(`字段映射：${target}`, { exact: true }),
        source,
      );
    }
    await binding.getByLabel("确认使用以上字段映射", { exact: true }).check();
    mkdirSync(captures, { recursive: true });
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-mapping-desktop.png`,
      ),
      fullPage: true,
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect
      .poll(
        async () => {
          const bounds = await binding.boundingBox();
          return Boolean(
            bounds &&
              bounds.x >= 0 &&
              bounds.y >= 0 &&
              bounds.x + bounds.width <= 390 &&
              bounds.y + bounds.height <= 844,
          );
        },
        {
          message:
            "Expanded mapping dialog must remain within the mobile viewport",
        },
      )
      .toBe(true);
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-mapping-mobile.png`,
      ),
      fullPage: true,
    });
    await page.setViewportSize({ width: 1280, height: 900 });
    const saved = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        response.url().endsWith(`/projects/${project.id}/output-config`),
    );
    await binding
      .getByRole("button", { name: "保存产出配置", exact: true })
      .click();
    expect((await saved).status()).toBe(200);
    await expect(binding).toHaveCount(0);
    expect(protocol(project).record_reads).toBe(0);
    const config = await (
      await pm.request.get(`${base}projects/${project.id}/output-config`)
    ).json();
    expect(config.field_mapping).toEqual(aliases);
    await row.getByRole("button", { name: "同步产出", exact: true }).click();
    const sync = page.getByRole("dialog", { name: "同步产出", exact: true });
    await expect(sync.getByLabel("结束日期", { exact: true })).toHaveValue(
      project.today,
    );
    const sent = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().endsWith(`/projects/${project.id}/output-sync-requests`),
    );
    await sync.getByRole("button", { name: "开始同步", exact: true }).click();
    const response = await sent;
    expect(response.status()).toBe(200);
    const intent = response.request().postDataJSON(),
      accepted = await response.json();
    await expect
      .poll(
        async () =>
          (
            await (
              await pm.request.get(`${base}output-jobs/${accepted.id}`)
            ).json()
          ).job.status,
      )
      .toBe("PARTIAL");
    const reads = protocol(project).record_reads;
    expect(
      (
        await write(
          pm,
          `${base}projects/${project.id}/output-sync-requests`,
          intent,
        )
      ).id,
    ).toBe(accepted.id);
    expect(protocol(project).record_reads).toBe(reads);
    await expect(sync).toHaveCount(0);
    const workspace = await (
      await pm.request.get(`${base}output-workspace?search=${project.code}`)
    ).json();
    expect(workspace.items[0].summary.totals.output_quantity).toBe("17.000000");
    await page.goto(`/outputs/projects/${project.id}`);
    await page
      .getByRole("button", { name: "合成外部人员", exact: true })
      .click();
    await expect(page).toHaveURL(/\/outputs\/projects\/\d+\/people\//);
    await expect(page.getByText("项目汇总", { exact: true })).toHaveCount(0);
    await expect(
      page.getByRole("button", { name: "全部字段", exact: true }).first(),
    ).toBeVisible();
    mkdirSync(captures, { recursive: true });
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-person-desktop.png`,
      ),
      fullPage: true,
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectMobileTableUsable(page);
    await page
      .getByRole("button", { name: "全部字段", exact: true })
      .first()
      .click({ trial: true });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/output-attendance");
    await expect(page.getByRole("table")).toBeVisible();
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-workspace-desktop.png`,
      ),
      fullPage: true,
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(
      page.getByRole("tab", { name: "产出收集", exact: true }),
    ).toBeVisible();
    await page.getByLabel("产出项目搜索", { exact: true }).fill(project.code);
    await page.getByLabel("产出项目搜索", { exact: true }).press("Enter");
    await expect(row).toBeVisible();
    await expectMobileTableUsable(page);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-workspace-mobile.png`,
      ),
      fullPage: true,
    });
    await row
      .getByText(workspace.items[0].project_name, {
        exact: true,
      })
      .click({ trial: true });
    await row
      .getByRole("button", { name: "配置来源", exact: true })
      .click({ trial: true });
  } finally {
    writeFileSync(project.protocol_path, JSON.stringify(initial), "utf8");
    await closeContexts([admin, pm]);
  }
});

async function chooseSubmissionMonth(page: Page, modal: Locator, month: string) {
  const rosterResponse = page.waitForResponse(response => response.request().method() === "GET"
    && new URL(response.url()).pathname.endsWith("/roster")
    && new URL(response.url()).searchParams.get("month") === month);
  const input = modal.getByLabel("提报月份", { exact: true });
  await input.click();
  await page.locator(".ant-picker-dropdown:visible").getByTitle(month, { exact: true }).click();
  await expect(input).toHaveValue(month);
  const loaded = await rosterResponse;
  expect(loaded.status()).toBe(200);
  expect((await loaded.json()).month).toBe(month);
}

test("attendance workspace submits online and roster entries with separate effective history", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const admin = await session(browser, "permission_admin"),
    pm = await session(browser, "pm1"),
    submitter = await session(browser, "output_source_only");
  const project = identities.attendance_workspace_project;
  const initialProtocol = protocol(project);
  try {
    writeFileSync(
      project.protocol_path,
      JSON.stringify({
        ...initialProtocol,
        fail: false,
        records: initialProtocol.records.map(
          (row: { fields: Record<string, unknown> }) => ({
            ...row,
            fields: {
              ...row.fields,
              项目编号: project.code,
              所在项目: project.name,
            },
          }),
        ),
      }),
      "utf8",
    );
    ownedClock("2026-10-03T20:00:00+08:00");
    await grant(admin, identities.pm1.person_id, [
      "annotation.view_monthly_attendance",
      "annotation.submit_monthly_attendance",
    ]);
    await grant(
      admin,
      identities.output_source_only.person_id,
      ["annotation.submit_monthly_attendance"],
      "all",
    );
    const page = await pm.newPage();
    await page.goto("/attendance");
    await page.getByRole("tab", { name: "出勤提报", exact: true }).click();
    await page.getByRole("button", { name: "提报出勤", exact: true }).click();
    const modal = page.getByRole("dialog", { name: "提报出勤", exact: true });
    // Without a project context the dialog opens on the multi-project import.
    await expect(
      modal.getByRole("radio", { name: "多项目整表导入（飞书）", exact: true }),
    ).toBeChecked();
    await modal.getByText("单项目 · 飞书表格导入", { exact: true }).click();
    await modal.getByLabel("提报项目", { exact: true }).click();
    await modal.getByLabel("提报项目", { exact: true }).fill(project.code);
    await page
      .locator(".ant-select-dropdown:visible .ant-select-item-option")
      .filter({ hasText: project.name })
      .click();
    await chooseSubmissionMonth(page, modal, "2026-09");
    await modal
      .getByLabel("飞书出勤表格链接", { exact: true })
      .fill(project.table_url);
    const onlineResponse = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().endsWith("/attendance/submissions"),
    );
    await modal
      .getByRole("button", { name: "读取并提报", exact: true })
      .click();
    const online = await (await onlineResponse).json();
    expect(online.project_id).toBe(project.id);
    expect(online.month).toBe("2026-09");
    expect(online.approval_status).toBe("NOT_REQUIRED");
    await expect(modal).toHaveCount(0);
    const submissions = async () =>
      (
        await (
          await pm.request.get(
            `${base}attendance/submissions?project_id=${project.id}&month=2026-09`,
          )
        ).json()
      ).items;
    await expect
      .poll(
        async () =>
          (await submissions()).find((s: { id: number }) => s.id === online.id)
            ?.effective_status,
      )
      .toBe("ALL_EFFECTIVE");
    await page.getByRole("button", { name: "提报出勤", exact: true }).click();
    await modal.getByText("单项目 · 飞书表格导入", { exact: true }).click();
    await modal.getByLabel("提报项目", { exact: true }).click();
    await modal.getByLabel("提报项目", { exact: true }).fill(project.code);
    await page
      .locator(".ant-select-dropdown:visible .ant-select-item-option")
      .filter({ hasText: project.name })
      .click();
    await chooseSubmissionMonth(page, modal, "2026-09");
    // Switching to manual entry keeps the chosen project and month.
    await modal.getByText("单项目 · 手工填报", { exact: true }).click();
    for (const name of [project.pm_name, project.pa_name]) {
      await modal
        .getByLabel(`${name} 员工类型`, { exact: true })
        .selectOption("线上");
      await modal.getByLabel(`${name} 工资天数`, { exact: true }).fill("21");
      await modal.getByLabel(`${name} 出勤天数`, { exact: true }).fill("0");
    }
    const manualResponse = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().endsWith("/attendance/submissions"),
    );
    await modal
      .getByRole("button", { name: "提报全员数据", exact: true })
      .click();
    const manual = await (await manualResponse).json();
    expect(manual.id).not.toBe(online.id);
    expect(manual.project_id).toBe(project.id);
    expect(manual.month).toBe("2026-09");
    await expect.poll(async () => {
      const row = (await submissions()).find((s: { id: number }) => s.id === manual.id);
      return row?.read_status;
    }).toBe("SUCCEEDED");
    await expect
      .poll(
        async () =>
          (await submissions()).find((s: { id: number }) => s.id === online.id)
            ?.effective_status,
      )
      .toBe("REPLACED");
    expect(
      (await submissions()).find((s: { id: number }) => s.id === manual.id)
        .effective_status,
    ).toBe("ALL_EFFECTIVE");
    await page.getByLabel("出勤记录搜索", { exact: true }).fill(project.code);
    await page.getByLabel("出勤记录搜索", { exact: true }).press("Enter");
    await expect(page.locator(".oa-scroll-table").getByRole("table")).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    await expectMobileTableUsable(page, page.locator(".oa-scroll-table"));
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-attendance-workspace-mobile.png`,
      ),
      fullPage: true,
    });
    await page
      .getByRole("row")
      .filter({ hasText: project.name })
      .first()
      .getByRole("button", { name: "查看详情", exact: true })
      .click({ trial: true });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto(`/attendance/submissions/${manual.id}`);
    await expect(
      page.getByRole("cell", { name: project.pm_name, exact: true }).first(),
    ).toBeVisible();
    mkdirSync(captures, { recursive: true });
    await page.screenshot({
      path: resolve(
        captures,
        `${process.env.PROJECT_E2E_MODE}-attendance-detail.png`,
      ),
      fullPage: true,
    });
    const onlyPage = await submitter.newPage();
    const historyReads: string[] = [];
    onlyPage.on("request", (request) => {
      if (
        request.method() === "GET" &&
        new URL(request.url()).pathname === `${base}attendance/submissions`
      )
        historyReads.push(request.url());
    });
    await onlyPage.goto("/attendance");
    await onlyPage.getByRole("tab", { name: "出勤提报", exact: true }).click();
    await onlyPage
      .getByRole("button", { name: "提报出勤", exact: true })
      .click();
    await expect(
      onlyPage.getByRole("dialog", { name: "提报出勤", exact: true }),
    ).toBeVisible();
    expect(historyReads).toEqual([]);
    expect(
      (await submitter.request.get(`${base}attendance/submissions`)).status(),
    ).toBe(403);
  } finally {
    writeFileSync(
      project.protocol_path,
      JSON.stringify(initialProtocol),
      "utf8",
    );
    ownedClock("2026-10-03T23:59:59+08:00");
    await closeContexts([admin, pm, submitter]);
  }
});
