import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import {
  test,
  expect,
  type Browser,
  type BrowserContext,
  type Page,
  type Locator,
} from "@playwright/test";
import type { components } from "../../../packages/api-client/src/generated/schema";

type Submission = components["schemas"]["AttendanceSubmissionOut"];
type Effective = components["schemas"]["AttendanceEffectivePage"];
type RowPage = components["schemas"]["AttendanceRowPage"];
const identities = JSON.parse(
  readFileSync(process.env.PROJECT_E2E_FIXTURES!, "utf8"),
);
const base = "/api/v1/annotation-projects/attendance";
const origin = `http://127.0.0.1:${process.env.PROJECT_E2E_FRONTEND_PORT}`;
const project = identities.attendance_project;

function clock(now: string) {
  const database = process.env.POSTGRES_DB!;
  if (
    !/^erp_e2e_[0-9a-f]{32}$/.test(database) ||
    dirname(project.clock_path) !==
      dirname(process.env.PROJECT_E2E_FIXTURES!) ||
    !project.clock_path.endsWith("attendance-clock.json")
  )
    throw new Error("Exact owned attendance clock required");
  writeFileSync(project.clock_path, JSON.stringify({ now }), {
    encoding: "utf8",
  });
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
async function write(context: BrowserContext, path: string, data: unknown) {
  const csrf = (await context.cookies()).find(
    (cookie) => cookie.name === "erp_csrftoken",
  )!;
  const response = await context.request.post(path, {
    data,
    headers: { "X-CSRFToken": csrf.value, Origin: origin },
  });
  expect(response.status()).toBe(200);
  return response.json();
}
async function grant(
  admin: BrowserContext,
  personId: number,
  codes: string[],
  scope: "self" | "all",
) {
  const save = async (change: Record<string, unknown>) => {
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
  const role = await save({
    kind: "role",
    name: `合成出勤独立授权-${personId}-${Date.now()}`,
    permission_codes: codes,
    is_active: true,
    reason: "隔离出勤验收明确授权",
  });
  await save({
    kind: "binding",
    role_id: role.id,
    target_type: "person",
    person_id: personId,
    is_active: true,
    scopes: codes.map((permission_code) => ({ permission_code, scope })),
    reason: "隔离出勤验收明确数据范围",
  });
}
async function post(
  page: Page,
  path: string,
  action: () => Promise<unknown>,
): Promise<Submission> {
  const pending = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === path,
  );
  await action();
  const response = await pending;
  expect(response.status()).toBe(200);
  await response.finished();
  return response.json();
}
async function facts(
  context: BrowserContext,
  month: string,
): Promise<Effective> {
  const response = await context.request.get(
    `${base}/projects/${project.id}/effective?month=${month}`,
  );
  expect(response.status()).toBe(200);
  return response.json();
}
async function select(page: Page, month: string) {
  await page.goto("/attendance/projects");
  await page
    .getByLabel("出勤项目", { exact: true })
    .selectOption(String(project.id));
  await page.getByLabel("统计月", { exact: true }).fill(month);
  await expect(
    page.getByRole("button", { name: "提报出勤", exact: true }),
  ).toBeVisible();
}
async function fillRoster(modal: Locator, invalidSecond = false) {
  for (const [index, name] of [project.pm_name, project.pa_name].entries()) {
    await modal
      .getByLabel(`${name} 员工类型`, { exact: true })
      .selectOption("线上");
    await modal
      .getByLabel(`${name} 工资天数`, { exact: true })
      .fill(invalidSecond && index === 1 ? "invalid" : "21");
    await modal.getByLabel(`${name} 出勤天数`, { exact: true }).fill("20");
  }
  if (invalidSecond)
    await modal.getByLabel("确认异常行保留原有效值", { exact: true }).check();
}

test("real browser attendance online/full roster/edit/HR approval/rejection and retained months", async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const contexts: BrowserContext[] = [];
  const role = async (name: string) => {
    const value = await session(browser, name);
    contexts.push(value);
    return value;
  };
  try {
    clock("2026-10-03T23:59:59+08:00");
    const admin = await role("permission_admin");
    await grant(
      admin,
      identities.pm1.person_id,
      [
        "annotation.view_monthly_attendance",
        "annotation.submit_monthly_attendance",
      ],
      "self",
    );
    await grant(
      admin,
      identities.output_pa.person_id,
      [
        "annotation.view_monthly_attendance",
        "annotation.submit_monthly_attendance",
      ],
      "self",
    );
    await grant(
      admin,
      identities.attendance_hr.person_id,
      ["annotation.review_monthly_attendance"],
      "all",
    );
    await grant(
      admin,
      identities.output_fact_only.person_id,
      ["annotation.view_monthly_attendance"],
      "all",
    );
    const pm = await role("pm1"),
      pa = await role("output_pa"),
      hr = await role("attendance_hr"),
      pmo = await role("pmo"),
      reader = await role("output_fact_only"),
      outsider = await role("pm2");
    expect(
      (
        await outsider.request.get(
          `${base}/projects/${project.id}/effective?month=2026-09`,
        )
      ).status(),
    ).toBe(403);
    expect(
      (
        await hr.request.get(
          `${base}/projects/${project.id}/effective?month=2026-09`,
        )
      ).status(),
    ).toBe(403);
    expect((await pmo.request.get(`${base}/capabilities`)).status()).toBe(200);
    const pmoCaps = await (
      await pmo.request.get(`${base}/capabilities`)
    ).json();
    expect(pmoCaps.can_review).toBe(false);
    const page = await pm.newPage();
    await select(page, "2026-09");
    await page.getByRole("button", { name: "提报出勤", exact: true }).click();
    const modal = page.getByRole("dialog", {
      name: "提报项目出勤",
      exact: true,
    });
    await modal.getByLabel("飞书出勤表格链接").fill(project.table_url);
    const online = await post(page, `${base}/submissions`, () =>
      modal.getByRole("button", { name: "读取并提报", exact: true }).click(),
    );
    expect(online.late).toBe(false);
    expect(online.approval_status).toBe("NOT_REQUIRED");
    await expect.poll(async () => (await facts(pm, "2026-09")).count).toBe(2);
    const before = await facts(pm, "2026-09");
    expect(
      before.items.every(
        (row) =>
          row.values.performance_amount == null &&
          row.values.extra_amount == null,
      ),
    ).toBe(true);
    expect((await facts(pa, "2026-09")).count).toBe(2);
    await page.getByRole("button", { name: "刷新数据", exact: true }).click();
    await expect(
      page.getByRole("tab", { name: "当前有效数据", exact: true }),
    ).toBeVisible();
    await page.getByRole("button", { name: "提报出勤", exact: true }).click();
    await modal.getByText("手动填写", { exact: true }).click();
    await expect(
      modal.getByText(/合成出勤兼职：临时外部兼职不支持提报/),
    ).toBeVisible();
    await fillRoster(modal, true);
    // 390px modal stays on screen; the grid itself scrolls horizontally.
    await page.setViewportSize({ width: 390, height: 844 });
    const captures = resolve("../../.data/attendance-ui");
    mkdirSync(captures, { recursive: true });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    const bounds = await modal.boundingBox();
    expect(
      Boolean(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 390),
    ).toBe(true);
    expect(
      Boolean(bounds && bounds.y >= 0 && bounds.y + bounds.height <= 844),
    ).toBe(true);
    expect(
      await modal
        .locator(".ant-table-content")
        .evaluate((node) => node.scrollWidth > node.clientWidth),
    ).toBe(true);
    const mobileSubmit = modal.getByRole("button", {
      name: "提报全员数据",
      exact: true,
    });
    await mobileSubmit.scrollIntoViewIfNeeded();
    const submitBounds = await mobileSubmit.boundingBox();
    expect(
      Boolean(
        submitBounds &&
          submitBounds.y >= 0 &&
          submitBounds.y + submitBounds.height <= 844,
      ),
    ).toBe(true);
    await page.screenshot({
      path: resolve(captures, "attendance-mobile.png"),
      fullPage: true,
    });
    const manual = await post(page, `${base}/submissions`, () =>
      modal.getByRole("button", { name: "提报全员数据", exact: true }).click(),
    );
    expect(manual.read_status).toBe("PARTIAL");
    expect(manual.valid_count).toBe(1);
    expect(manual.error_count).toBe(1);
    const partial = await facts(pm, "2026-09");
    expect(
      partial.items.find((row) => row.employee_no === "SYNTH-OUTPUT_PA")
        ?.row_id ===
        before.items.find((row) => row.employee_no === "SYNTH-OUTPUT_PA")
          ?.row_id,
    ).toBe(true);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.getByRole("button", { name: "刷新数据", exact: true }).click();
    const pmRow = page.getByRole("row").filter({
      has: page.getByRole("cell", { name: "SYNTH-PM1", exact: true }),
    });
    await expect(
      pmRow.getByRole("button", { name: /^修\s*改$/ }),
    ).toBeVisible();
    await pmRow.getByRole("button", { name: /^修\s*改$/ }).click();
    const editor = page.getByRole("dialog", {
      name: "修改人员出勤",
      exact: true,
    });
    await expect(editor.getByLabel("工号", { exact: true })).toBeDisabled();
    await editor.getByLabel("工资天数", { exact: true }).fill("22");
    const ontimeEdit = await post(
      page,
      `${base}/rows/${partial.items.find((row) => row.employee_no === "SYNTH-PM1")!.row_id}/edit`,
      () =>
        editor.getByRole("button", { name: "提交修改", exact: true }).click(),
    );
    expect(ontimeEdit.approval_status).toBe("NOT_REQUIRED");
    const ontime = await facts(pm, "2026-09");
    clock("2026-10-04T00:00:00+08:00");
    await page.getByRole("button", { name: "刷新数据", exact: true }).click();
    await pmRow.getByRole("button", { name: /^修\s*改$/ }).click();
    await editor.getByLabel("工资天数", { exact: true }).fill("23");
    const late = await post(
      page,
      `${base}/rows/${ontime.items.find((row) => row.employee_no === "SYNTH-PM1")!.row_id}/edit`,
      () =>
        editor.getByRole("button", { name: "提交修改", exact: true }).click(),
    );
    expect(late.approval_status).toBe("PENDING_REVIEW");
    expect(late.late).toBe(true);
    expect(late.todo_id !== null).toBe(true);
    expect(
      (await facts(pm, "2026-09")).items.find(
        (row) => row.employee_no === "SYNTH-PM1",
      )?.row_id ===
        ontime.items.find((row) => row.employee_no === "SYNTH-PM1")?.row_id,
    ).toBe(true);
    await page.getByRole("button", { name: "提报出勤", exact: true }).click();
    await modal.getByText("手动填写", { exact: true }).click();
    await fillRoster(modal);
    const conflict = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        new URL(response.url()).pathname === `${base}/submissions`,
    );
    await modal
      .getByRole("button", { name: "提报全员数据", exact: true })
      .click();
    expect((await conflict).status()).toBe(409);
    expect(
      (await modal
        .getByLabel(`${project.pm_name} 工资天数`, { exact: true })
        .inputValue()) === "21",
    ).toBe(true);
    await page.keyboard.press("Escape");
    await expect(modal).toHaveCount(0);
    const hrPage = await hr.newPage();
    await hrPage.goto(`/todos/${late.todo_id}`);
    await expect(
      hrPage.getByRole("button", { name: "查看项目出勤", exact: true }),
    ).toHaveCount(0);
    await expect(hrPage.getByText("2026-09", { exact: true })).toBeVisible();
    const approved = await post(
      hrPage,
      `${base}/submissions/${late.id}/review`,
      () =>
        hrPage.getByRole("button", { name: "通过出勤", exact: true }).click(),
    );
    expect(approved.approval_status).toBe("APPROVED");
    await expect
      .poll(async () =>
        (await facts(pm, "2026-09")).items.some(
          (row) => row.submission_id === late.id,
        ),
      )
      .toBe(true);
    await page.getByRole("button", { name: "刷新数据", exact: true }).click();
    await pmRow.getByRole("button", { name: /^修\s*改$/ }).click();
    await editor.getByLabel("工资天数", { exact: true }).fill("24");
    const approvedFacts = await facts(pm, "2026-09");
    const rejectIntent = await post(
      page,
      `${base}/rows/${approvedFacts.items.find((row) => row.employee_no === "SYNTH-PM1")!.row_id}/edit`,
      () =>
        editor.getByRole("button", { name: "提交修改", exact: true }).click(),
    );
    await hrPage.goto(`/todos/${rejectIntent.todo_id}`);
    await hrPage.getByRole("button", { name: "驳回出勤", exact: true }).click();
    await expect(
      hrPage.getByText("请填写驳回原因", { exact: true }),
    ).toBeVisible();
    await hrPage
      .getByLabel("出勤处理原因", { exact: true })
      .fill("合成考勤需核对");
    const rejected = await post(
      hrPage,
      `${base}/submissions/${rejectIntent.id}/review`,
      () =>
        hrPage.getByRole("button", { name: "驳回出勤", exact: true }).click(),
    );
    expect(rejected.approval_status).toBe("REJECTED");
    await page.goto(`/attendance/submissions/${rejectIntent.id}`);
    const headerLayer = page.locator('.attendance-submission-detail > [data-sticky-layer="pinned"]:has(> .erp-detail-header)');
    await expect(headerLayer).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
    await expect(headerLayer.locator(".erp-detail-header")).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
    await expect(
      page.getByText("合成考勤需核对", { exact: true }),
    ).toBeVisible();
    await page.getByRole("button", { name: "修改行", exact: true }).click();
    await editor.getByLabel("工资天数", { exact: true }).fill("25");
    const candidate = await (
      await pm.request.get(`${base}/submissions/${rejectIntent.id}/rows`)
    ).json();
    const resubmitted = await post(
      page,
      `${base}/rows/${candidate.items[0].id}/edit`,
      () =>
        editor.getByRole("button", { name: "提交修改", exact: true }).click(),
    );
    expect(
      resubmitted.id !== rejectIntent.id &&
        resubmitted.todo_id !== rejectIntent.todo_id,
    ).toBe(true);
    await hrPage.goto(`/todos/${resubmitted.todo_id}`);
    await post(hrPage, `${base}/submissions/${resubmitted.id}/review`, () =>
      hrPage.getByRole("button", { name: "通过出勤", exact: true }).click(),
    );
    const readPage = await reader.newPage();
    await select(readPage, "2026-09");
    await expect(
      readPage.getByRole("button", { name: "提报出勤", exact: true }),
    ).toBeDisabled();
    // PA has the same explicit self project scope, and a new month keeps prior facts.
    const september = await facts(pm, "2026-09");
    const paPage = await pa.newPage();
    await select(paPage, "2026-10");
    await paPage.getByRole("button", { name: "提报出勤", exact: true }).click();
    const paModal = paPage.getByRole("dialog", {
      name: "提报项目出勤",
      exact: true,
    });
    await paModal.getByText("手动填写", { exact: true }).click();
    await fillRoster(paModal);
    const october = await post(paPage, `${base}/submissions`, () =>
      paModal
        .getByRole("button", { name: "提报全员数据", exact: true })
        .click(),
    );
    expect(
      october.actor_id === identities.output_pa.user_id &&
        october.approval_status === "NOT_REQUIRED",
    ).toBe(true);
    expect((await facts(pa, "2026-10")).count).toBe(2);
    expect(
      (await facts(pm, "2026-09")).items.every((row) =>
        september.items.some((old) => old.row_id === row.row_id),
      ),
    ).toBe(true);
    // A submit-only actor sees safe initiated Todo metadata, with a nullable full request.
    await grant(
      admin,
      identities.output_source_only.person_id,
      ["annotation.submit_monthly_attendance"],
      "all",
    );
    const submitter = await role("output_source_only");
    const submitPage = await submitter.newPage();
    await select(submitPage, "2026-09");
    await expect(
      submitPage.getByRole("tab", { name: "当前有效数据", exact: true }),
    ).toHaveCount(0);
    await submitPage
      .getByRole("button", { name: "提报出勤", exact: true })
      .click();
    const submitModal = submitPage.getByRole("dialog", {
      name: "提报项目出勤",
      exact: true,
    });
    await submitModal.getByText("手动填写", { exact: true }).click();
    await fillRoster(submitModal);
    const submitOnly = await post(submitPage, `${base}/submissions`, () =>
      submitModal
        .getByRole("button", { name: "提报全员数据", exact: true })
        .click(),
    );
    expect(submitOnly.approval_status).toBe("PENDING_REVIEW");
    await submitPage.goto(`/todos/${submitOnly.todo_id}`);
    await expect(
      submitPage.getByText(/完整提报需要出勤读取权限/),
    ).toBeVisible();
    const safeDetail = await (
      await submitter.request.get(
        `/api/v1/approvals/todos/${submitOnly.todo_id}`,
      )
    ).json();
    expect(
      safeDetail.attendance_request === null && safeDetail.can_review === false,
    ).toBe(true);
    expect(
      (
        await submitter.request.get(`${base}/submissions/${submitOnly.id}`)
      ).status(),
    ).toBe(403);
    expect(
      (await facts(pm, "2026-09")).items.every((row) =>
        september.items.some((old) => old.row_id === row.row_id),
      ),
    ).toBe(true);
    clock("2026-11-04T00:00:00+08:00");
    await select(page, "2026-09");
    await expect(page.getByText(/历史月份仅供查看/)).toBeVisible();
    await expect(
      page.getByRole("button", { name: "提报出勤", exact: true }),
    ).toBeDisabled();
    expect((await facts(pm, "2026-09")).count).toBe(2);
    expect(
      (await facts(pm, "2026-09")).items.every(
        (row) => !row.can_edit && row.edit_reason === "month_not_editable",
      ),
    ).toBe(true);
    await page.screenshot({
      path: resolve(captures, "attendance-history-desktop.png"),
      fullPage: true,
    });
  } finally {
    writeFileSync(project.clock_path, "{}", { encoding: "utf8" });
    await Promise.all(contexts.map((context) => context.close()));
  }
});

test("sparse attendance edits keep missing facts absent and retain current optional values when correcting history", async ({
  browser,
}) => {
  test.setTimeout(90_000);
  const contexts: BrowserContext[] = [];
  const original = readFileSync(project.protocol_path, "utf8");
  if (
    !/^erp_e2e_[0-9a-f]{32}$/.test(process.env.POSTGRES_DB!) ||
    dirname(project.protocol_path) !==
      dirname(process.env.PROJECT_E2E_FIXTURES!) ||
    !project.protocol_path.endsWith("attendance-protocol.json")
  )
    throw new Error("Exact owned attendance protocol required");
  const changeSource = (invalid = false) => {
    const body = JSON.parse(original);
    const headers = invalid
      ? ["员工编号", "成员", "员工类型（线上/线下）", "工资天数", "出勤总天数"]
      : ["员工编号", "成员", "备注"];
    const records = body.records.map(
      (
        row: { record_id: string; fields: Record<string, string> },
        index: number,
      ) => ({
        record_id: row.record_id,
        fields: Object.fromEntries(
          headers.map((header) => [
            header,
            header === "备注"
              ? "合成初始备注"
              : header === "工资天数" && index === 0
                ? "invalid"
                : row.fields[header],
          ]),
        ),
      }),
    );
    writeFileSync(
      project.protocol_path,
      JSON.stringify({ ...body, headers, records }),
      { encoding: "utf8" },
    );
  };
  const submitOnline = async (page: Page) => {
    await page.getByRole("button", { name: "提报出勤", exact: true }).click();
    const modal = page.getByRole("dialog", {
      name: "提报项目出勤",
      exact: true,
    });
    await modal.getByLabel("飞书出勤表格链接").fill(project.table_url);
    return post(page, `${base}/submissions`, () =>
      modal.getByRole("button", { name: "读取并提报", exact: true }).click(),
    );
  };
  const editOnly = async (page: Page, rowId: number, keys: string[]) => {
    const path = `${base}/rows/${rowId}/edit`;
    const request = page.waitForRequest(
      (request) =>
        request.method() === "POST" && new URL(request.url()).pathname === path,
    );
    const submission = await post(page, path, () =>
      page
        .getByRole("dialog", { name: "修改人员出勤", exact: true })
        .getByRole("button", { name: "提交修改", exact: true })
        .click(),
    );
    expect(
      Object.keys((await request).postDataJSON().values)
        .sort()
        .join(",") === keys.sort().join(","),
    ).toBe(true);
    return submission;
  };
  try {
    clock("2026-11-03T23:59:59+08:00");
    const admin = await session(browser, "permission_admin");
    contexts.push(admin);
    await grant(
      admin,
      identities.pm1.person_id,
      [
        "annotation.view_monthly_attendance",
        "annotation.submit_monthly_attendance",
      ],
      "self",
    );
    const pm = await session(browser, "pm1");
    contexts.push(pm);
    const page = await pm.newPage();
    changeSource();
    await select(page, "2026-11");
    await submitOnline(page);
    await expect.poll(async () => (await facts(pm, "2026-11")).count).toBe(2);
    let current = (await facts(pm, "2026-11")).items.find(
      (row) => row.employee_no === "SYNTH-PM1",
    )!;
    expect(
      ["employee_type", "wage_days", "attendance_days"].every(
        (field) => !(field in current.values),
      ),
    ).toBe(true);
    await page.getByRole("button", { name: "刷新数据", exact: true }).click();
    const pmRow = page.getByRole("row").filter({
      has: page.getByRole("cell", { name: "SYNTH-PM1", exact: true }),
    });
    await pmRow.getByRole("button", { name: /^修\s*改$/ }).click();
    const editor = page.getByRole("dialog", {
      name: "修改人员出勤",
      exact: true,
    });
    await editor.getByLabel("备注", { exact: true }).fill("合成单改备注");
    await editOnly(page, current.row_id, ["remarks"]);
    current = (await facts(pm, "2026-11")).items.find(
      (row) => row.employee_no === "SYNTH-PM1",
    )!;
    expect(
      current.values.remarks === "合成单改备注" &&
        ["employee_type", "wage_days", "attendance_days"].every(
          (field) => !(field in current.values),
        ),
    ).toBe(true);
    // Establish nonempty current facts before a later sparse invalid online candidate.
    await page.getByRole("button", { name: "刷新数据", exact: true }).click();
    await pmRow.getByRole("button", { name: /^修\s*改$/ }).click();
    await editor.getByLabel("员工类型", { exact: true }).selectOption("线上");
    await editor.getByLabel("工资天数", { exact: true }).fill("20");
    await editor.getByLabel("出勤天数", { exact: true }).fill("19");
    await editor.getByLabel("提成绩效", { exact: true }).fill("17");
    await editor.getByLabel("额外金额", { exact: true }).fill("3");
    await editor.getByLabel("备注", { exact: true }).fill("合成保留说明");
    await editOnly(page, current.row_id, [
      "employee_type",
      "wage_days",
      "attendance_days",
      "performance_amount",
      "extra_amount",
      "remarks",
    ]);
    const retained = (await facts(pm, "2026-11")).items.find(
      (row) => row.employee_no === "SYNTH-PM1",
    )!;
    expect(
      retained.values.performance_amount === "17" &&
        retained.values.extra_amount === "3" &&
        retained.values.remarks === "合成保留说明",
    ).toBe(true);
    changeSource(true);
    await select(page, "2026-11");
    const invalid = await submitOnline(page);
    await expect
      .poll(
        async () =>
          (
            await (
              await pm.request.get(`${base}/submissions/${invalid.id}`)
            ).json()
          ).read_status,
      )
      .toBe("PARTIAL");
    const candidates: RowPage = await (
      await pm.request.get(`${base}/submissions/${invalid.id}/rows`)
    ).json();
    const candidate = candidates.items.find(
      (row) => row.employee_no === "SYNTH-PM1",
    )!;
    expect(
      candidate.errors.includes("invalid_number:wage_days") &&
        ["performance_amount", "extra_amount", "remarks"].every(
          (field) => !(field in candidate.values),
        ),
    ).toBe(true);
    await page.goto(`/attendance/submissions/${invalid.id}`);
    await page
      .getByRole("row")
      .filter({
        has: page.getByRole("cell", { name: "SYNTH-PM1", exact: true }),
      })
      .getByRole("button", { name: "修改行", exact: true })
      .click();
    await editor.getByLabel("工资天数", { exact: true }).fill("22");
    await editOnly(page, candidate.id, ["wage_days"]);
    const corrected = (await facts(pm, "2026-11")).items.find(
      (row) => row.employee_no === "SYNTH-PM1",
    )!;
    expect(
      corrected.values.wage_days === "22" &&
        ["performance_amount", "extra_amount", "remarks"].every(
          (field) => corrected.values[field] === retained.values[field],
        ),
    ).toBe(true);
  } finally {
    writeFileSync(project.protocol_path, original, { encoding: "utf8" });
    writeFileSync(project.clock_path, "{}", { encoding: "utf8" });
    await Promise.all(contexts.map((context) => context.close()));
  }
});
