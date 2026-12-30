import { expect, test, type Page } from "@playwright/test";
import { EMPTY_CAPABILITIES } from "../../../apps/web-admin/src/features/projects/permissions";

// Use the smoke config's own Vite origin (or its explicit E2E_BASE_URL override).
// No business request may fall through this file's exact method/path allowlist.
const prefix = "/api/v1/annotation-projects/attendance";
const values = {
  employee_type: "线上",
  wage_days: "20",
  attendance_days: "15",
  performance_amount: null,
  extra_amount: null,
  remarks: "项目执行",
};
const totals = {
  project_days: "15",
  department_days: "5",
  total_days: "20",
  missing_count: 0,
};
function changeFixture(review = false, owner = 3) {
  return {
    id: 21,
    month_id: 11,
    owner_pm_id: owner,
    owner_pm_name: owner === 4 ? "合成乙PM" : "合成甲PM",
    month: review ? "2026-10" : "2026-11",
    is_replaced: false,
    actor_id: 7,
    actor_name: "合成操作人",
    kind: "ONLINE",
    status: review ? "PENDING_REVIEW" : "PREVIEW",
    submitted_at: review ? "2026-11-03T16:00:00Z" : "2026-11-03T15:59:59Z",
    late: review,
    version: 2,
    source_url: "https://synthetic.feishu.cn/sheets/local?sheet=one",
    preview_token: "synthetic-preview-v2",
    valid_count: review ? 3 : 2,
    error_count: 0,
    error_code: "",
    can_confirm: !review,
    can_review: review,
    can_retry: false,
    can_cancel: !review,
    review_reason: "",
    reviewed_at: null,
    rows: [
      {
        id: 51,
        ordinal: 2,
        target_kind: "PROJECT",
        target_id: 12,
        target_name: "合成项目甲",
        person_id: 5,
        employee_no: "SYNTH-E5",
        name: "合成员工甲",
        action: "UPSERT",
        errors: [],
        values,
        raw_values: {
          ...values,
          employee_no: "SYNTH-E5",
          name: "合成员工甲",
          project_manager: "源表负责人原值",
          project_code: "SYNTH-P12",
          project_name: "合成项目甲",
        },
        expected_effective_id: null,
        expected_effective_version: null,
      },
      {
        id: 52,
        ordinal: 3,
        target_kind: "DEPARTMENT",
        target_id: 13,
        target_name: "合成交付线",
        person_id: 5,
        employee_no: "SYNTH-E5",
        name: "合成员工甲",
        action: "UPSERT",
        errors: [],
        values: { ...values, attendance_days: "5", remarks: "部门专项工作" },
        raw_values: null,
        expected_effective_id: null,
        expected_effective_version: null,
      },
      ...(review
        ? [
            {
              id: 53,
              ordinal: 4,
              target_kind: "PROJECT",
              target_id: 12,
              target_name: "合成项目甲",
              person_id: 6,
              employee_no: "SYNTH-E6",
              name: "合成员工乙",
              action: "REMOVE",
              errors: [],
              values: { ...values, attendance_days: "3" },
              raw_values: null,
              expected_effective_id: 88,
              expected_effective_version: 4,
            },
          ]
        : []),
    ],
    missing_records: review
      ? []
      : [
          {
            id: 88,
            version: 4,
            target_kind: "PROJECT",
            target_id: 12,
            target_name: "合成项目甲",
            person_id: 6,
            employee_no: "SYNTH-E6",
            name: "合成员工乙",
            values: { ...values, attendance_days: "3" },
          },
        ],
  };
}
async function installFixtures(page: Page, mode: "PM" | "PA" | "HR") {
  const writes: { path: string; body: Record<string, unknown> }[] = [],
    unexpected: string[] = [],
    errors: string[] = [];
  let change = changeFixture(mode === "HR");
  const migrated = {
    ...changeFixture(), id: 20, kind: "MIGRATION", status: "APPLIED", valid_count: 1,
    rows: [change.rows[0]], missing_records: [], can_confirm: false, can_review: false,
    can_cancel: false, source_url: "", preview_token: "",
  };
  const projectName = mode === "PA" ? "PA唯一授权项目" : "合成项目甲 · 多语言数据质检与标注交付";
  const effectiveTargets = [
    { target_type: "PROJECT", target_id: 12, code: "SYNTH-P12", name: projectName },
    ...(mode === "PA" ? [] : [{ target_type: "DEPARTMENT", target_id: 13, code: "SYNTH-D13", name: "合成交付线" }]),
  ];
  const effectiveRows = changeFixture().rows.filter((row) => mode !== "PA" || row.target_kind === "PROJECT").map((row) => ({
    id: row.id, version: 1, target_type: row.target_kind, target_id: row.target_id,
    target_name: row.target_kind === "PROJECT" ? projectName : row.target_name,
    person_id: row.person_id, employee_no: row.employee_no, name: row.name, values: row.values,
    row_id: row.id, submitted_at: "2026-11-03T08:00:00Z", effective_at: "2026-11-03T08:02:00Z", can_edit: true,
  }));
  function monthRecord(owner: number, month: string) {
    return { id: 11, owner_pm_id: owner, owner_pm_name: owner === 4 ? "合成乙PM" : "合成甲PM", month, version: 1,
      effective_count: effectiveRows.length, latest_status: mode === "PA" ? "" : "APPLIED", latest_change_id: mode === "PA" ? null : 21,
      totals: mode === "PA" ? { ...totals, department_days: null, total_days: totals.project_days } : totals };
  }
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const request = route.request(),
        url = new URL(request.url()),
        path = url.pathname,
        method = request.method();
      if (method !== "GET") {
        const body = request.postDataJSON() as Record<string, unknown>;
        if (method === "POST" && path === prefix + "/month-changes/21/cancel") {
          writes.push({ path, body });
          change = {
            ...change,
            status: "CANCELLED",
            version: 3,
            can_confirm: false,
            can_cancel: false,
          };
          return route.fulfill({
            json: { id: 21, status: "CANCELLED", version: 3 },
          });
        }
        if (method === "POST" && path === prefix + "/month-changes") {
          writes.push({ path, body });
          change = {
            ...changeFixture(false, Number(body.owner_pm_id)),
            month: String(body.month),
          };
          return route.fulfill({ json: change });
        }
        if (method === "POST" && path === prefix + "/months") {
          writes.push({ path, body });
          return route.fulfill({ json: monthRecord(Number(body.owner_pm_id), String(body.month)) });
        }
        if (method === "POST" && path === prefix + "/months/11/fill") {
          writes.push({ path, body });
          change = {
            ...changeFixture(false),
            kind: "ROSTER",
            status: "APPLIED",
            can_confirm: false,
            can_review: false,
            can_cancel: false,
            missing_records: [],
          };
          return route.fulfill({ json: change });
        }
        if (
          method === "POST" &&
          [
            prefix + "/month-changes/21/confirm",
            prefix + "/month-changes/21/review",
          ].includes(path)
        ) {
          writes.push({ path, body });
          change = {
            ...change,
            status: "APPLIED",
            version: 3,
            can_confirm: false,
            can_review: false,
            can_cancel: false,
            missing_records: [],
          };
          return route.fulfill({ json: change });
        }
        unexpected.push(`${method} ${path}`);
        return route.fulfill({
          status: 405,
          json: { detail: "合成验证禁止未配置业务写入" },
        });
      }
      const owner = Number(url.searchParams.get("owner_pm_id") || 3);
      const base: Record<string, unknown> = {
        "/api/v1/iam/session": {
          authenticated: true,
          configured: true,
          sso_enabled: true,
          user: {
            id: mode === "HR" ? 9 : 7,
            employee_no: "SYNTH-SESSION",
            display_name: `合成${mode}`,
            permissions: [],
          },
        },
        "/api/v1/annotation-projects/capabilities": {
          ...EMPTY_CAPABILITIES,
          person_id: mode === "PA" ? 8 : 3,
          operations:
            mode === "HR"
              ? { "annotation.review_monthly_attendance": true }
              : {
                  "annotation.view_monthly_attendance": true,
                  "annotation.submit_monthly_attendance": true,
                },
        },
        "/api/v1/approvals/todos/count": { count: mode === "HR" ? 1 : 0 },
        "/api/v1/annotation-projects/notifications/unread-count": { unread_count: 0 },
        [prefix + "/test-clock"]: {
          enabled: false, active: false, can_manage: false, mode: "DISABLED",
          revision: 0, timezone: "Asia/Shanghai", expires_at: null,
          real_now: "2026-11-03T15:59:59Z", business_now: "2026-11-03T15:59:59Z",
        },
        [prefix + "/months/capabilities"]: {
          can_read: mode !== "HR",
          can_submit: mode !== "HR",
          can_manage_scope: false,
          can_view_summary: false,
          can_reconcile_duplicates: false,
          default_owner_pm_id: mode === "PA" ? 8 : 3,
          selectable_months: ["2026-11", "2026-10"],
          template_headers: ["员工编号*", "成员*", "员工类型\n（线上/线下）*", "出勤总天数*", "提成/绩效\n（特殊项目，非人事核算）", "项目负责人*", "项目编号*", "所在项目*", "其他额外发放金额\n（如有，请在I列备注）", "备注"],
        },
        [prefix + "/months/owners"]: {
          total: mode === "PA" ? 2 : 1,
          items: [
            { id: 3, name: "合成甲PM", employee_no: "SYNTH-PM3", code: "SYNTH-PM3" },
            ...(mode === "PA"
              ? [{ id: 4, name: "合成乙PM", employee_no: "SYNTH-PM4", code: "SYNTH-PM4" }]
              : []),
          ],
        },
        [prefix + "/months"]: { total: 1, items: [monthRecord(owner, String(url.searchParams.get("month")))] },
        [prefix + "/months/11/effective-targets"]: { total: effectiveTargets.length, items: effectiveTargets },
        [prefix + "/months/11/effective"]: { total: effectiveRows.length, items: effectiveRows },
        [prefix + "/months/targets"]: { total: effectiveTargets.length, items: effectiveTargets },
        [prefix + "/months/11/changes"]: { total: 1, items: [migrated] },
        [prefix + "/month-changes/20"]: migrated,
        [prefix + "/month-changes/21"]: change,
        [prefix + "/months/roster"]: {
          owner_pm_id: owner, month: "2026-11", target_type: "PROJECT", target_id: 12,
          items: [
            {
              person_id: 5,
              person_key: "person:5",
              employee_no: "SYNTH-E5",
              name: "合成员工甲",
              eligible: true,
              reason: "",
              roles: ["ANNOTATOR"],
            },
          ],
        },
        "/api/v1/approvals/todos/71": {
          id: 71,
          type: "PM_MONTH_ATTENDANCE",
          status: change.status === "APPLIED" ? "APPROVED" : "PENDING",
          title: "合成甲PM 2026-10 月度出勤审批",
          project_id: null,
          application_id: 0,
          customer_name: "",
          initiator_id: 7,
          initiator_name: "合成操作人",
          initiator_department_name: "合成部门",
          created_at: change.submitted_at,
          handled_at: null,
          round: 1,
          routing_mode: "LEGACY",
          assignment_version: 0,
          can_reassign: false,
          can_review: change.can_review,
          attendance_month_change_id: 21,
          attendance_month_change: change,
          submitted_snapshot: { owner_pm_name: "合成甲PM", month: "2026-10" },
        },
      };
      const ownerId = String(mode === "PA" ? 4 : 3);
      const queries: Record<string, Record<string, string>> = {
        [prefix + "/months/owners"]: { month: "2026-11", offset: "0", limit: "100" },
        [prefix + "/months"]: { month: "2026-11", owner_pm_id: ownerId, offset: "0", limit: "20" },
        [prefix + "/months/targets"]: { month: "2026-11", owner_pm_id: ownerId },
        [prefix + "/months/roster"]: { month: "2026-11", owner_pm_id: ownerId, target_type: "PROJECT", target_id: "12" },
        [prefix + "/months/11/effective"]: { offset: "0", limit: "20", search: "", target_type: "" },
        [prefix + "/months/11/changes"]: { offset: "0", limit: "20" },
      };
      const query = queries[path] ?? {};
      const matches = Object.hasOwn(base, path) && [...url.searchParams.keys()].every((key) => Object.hasOwn(query, key))
        && Object.entries(query).every(([key, value]) => (url.searchParams.get(key) ?? "") === value && url.searchParams.getAll(key).length <= 1);
      if (!matches) unexpected.push(`${method} ${path}${url.search}`);
      return route.fulfill({ status: matches ? 200 : 404, json: matches ? base[path] : { detail: "未配置的合成接口" } });
    },
  );
  return { writes, unexpected, errors };
}

for (const width of [1440, 390])
  test(`PM mixed project and department preview replaces missing rows only after confirmation at ${width}px`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    const fixture = await installFixtures(page, "PM");
    await page.goto("/attendance");
    await expect(
      page.getByRole("button", { name: "提报出勤", exact: true }),
    ).toBeVisible();
    await expect(
      page.getByText("合成项目甲 · 多语言数据质检与标注交付", { exact: true }),
    ).toBeVisible();
    await page.screenshot({
      animations: "disabled",
      path: testInfo.outputPath(`pm-month-${width}.png`),
      fullPage: true,
    });
    await page.getByRole("button", { name: "提报出勤", exact: true }).click();
    await expect(
      page.getByRole("dialog", { name: "提报出勤", exact: true }),
    ).toBeVisible();
    await expect(
      page.getByLabel("飞书出勤表格链接", { exact: true }),
    ).toBeVisible();
    await expect(page.locator(".ant-modal")).not.toHaveClass(/ant-zoom-(appear|enter)/);
    await expect(page.locator(".ant-modal")).toHaveCSS("opacity", "1");
    await page.screenshot({
      animations: "disabled",
      path: testInfo.outputPath(`pm-source-${width}.png`),
      fullPage: true,
    });
    await page
      .getByLabel("飞书出勤表格链接", { exact: true })
      .fill("https://synthetic.feishu.cn/sheets/local?sheet=one");
    await page
      .getByRole("button", { name: "读取并预览出勤表", exact: true })
      .click();
    await expect(page).toHaveURL((url) => url.pathname === "/attendance/month-changes/21" && url.searchParams.get("month") === "2026-11" && url.searchParams.get("owner") === "3");
    await expect(page.getByText("合成交付线", { exact: true })).toBeVisible();
    await expect(page.getByText("实际操作人", { exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "合成员工乙", exact: true })).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "移除 1", exact: true })).toBeVisible();
    const confirm = page.getByRole("button", { name: "确认覆盖", exact: true });
    await expect(confirm).toBeEnabled();
    await page.screenshot({
      animations: "disabled",
      path: testInfo.outputPath(`pm-preview-${width}.png`),
      fullPage: true,
    });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    ).toBe(true);
    await confirm.click();
    const replacement = page.locator(".ant-popconfirm:visible");
    await expect(replacement.getByText("覆盖本月完整出勤表？")).toBeVisible();
    expect(fixture.writes.map((item) => item.path)).toEqual([prefix + "/month-changes"]);
    await replacement.getByRole("button", { name: "确认覆盖", exact: true }).click();
    await expect(page.getByText("已生效", { exact: true })).toBeVisible();
    expect(fixture.writes).toHaveLength(2);
    expect(fixture.writes[0].body).toMatchObject({
      owner_pm_id: 3,
      month: "2026-11",
    });
    expect(fixture.writes[1].body).toMatchObject({
      version: 2,
      preview_token: "synthetic-preview-v2",
      remove_effective_rows: [{ id: 88, version: 4 }],
      exclude_errors: false,
    });
    expect(fixture.unexpected).toEqual([]);
    expect(fixture.errors).toEqual([]);
  });

test("PA chooses an authorized owner and sees only the delegated target", async ({
  page,
}, testInfo) => {
  const fixture = await installFixtures(page, "PA");
  await page.goto("/attendance");
  await page.getByLabel("归属 PM", { exact: true }).click();
  await page
    .locator(".ant-select-dropdown:visible .ant-select-item-option-content")
    .filter({ hasText: /^合成乙PM$/ })
    .click();
  await page.getByRole("button", { name: "提报出勤", exact: true }).click();
  await page.getByRole("radio", { name: "手工填报", exact: true }).click();
  await page.getByLabel("填补归集对象", { exact: true }).click();
  await expect(
    page
      .locator(".ant-select-dropdown:visible .ant-select-item-option-content")
      .filter({ hasText: "PA唯一授权项目" }),
  ).toBeVisible();
  await expect(
    page.locator(
      ".ant-select-dropdown:visible .ant-select-item-option-content",
    ),
  ).toHaveCount(1);
  await page
    .locator(".ant-select-dropdown:visible .ant-select-item-option-content")
    .filter({ hasText: "PA唯一授权项目" })
    .click();
  await page.screenshot({
    animations: "disabled",
    path: testInfo.outputPath("pa-delegated-owner.png"),
    fullPage: true,
  });
  expect(fixture.writes).toHaveLength(0);
  expect(fixture.unexpected).toEqual([]);
  expect(fixture.errors).toEqual([]);
});

test("PM traces a migrated attendance record from the month history", async ({ page }) => {
  const fixture = await installFixtures(page, "PM");
  await page.goto("/attendance?owner=3&month=2026-11");
  await page.getByRole("tab", { name: "提报记录", exact: true }).click();
  const record = page.getByRole("row").filter({ has: page.getByRole("cell", { name: "历史迁入", exact: true }) });
  await expect(record.getByRole("cell", { name: "已生效", exact: true })).toBeVisible();
  await record.getByRole("button", { name: "查看详情", exact: true }).click();
  await expect(page).toHaveURL((url) => url.pathname === "/attendance/month-changes/20");
  await expect(page.getByText("历史迁入", { exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "合成员工甲", exact: true })).toBeVisible();
  expect(fixture.writes).toEqual([]);
  expect(fixture.unexpected).toEqual([]);
  expect(fixture.errors).toEqual([]);
});

test("manual attendance previews selected people before sending the change", async ({
  page,
}, testInfo) => {
  const fixture = await installFixtures(page, "PM");
  await page.goto("/attendance");
  await page.getByRole("button", { name: "提报出勤", exact: true }).click();
  await page.getByRole("radio", { name: "手工填报", exact: true }).click();
  await page.getByLabel("填补归集对象", { exact: true }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: /^项目 · / }).click();
  await page
    .getByRole("button", { name: "载入对象人员名单", exact: true })
    .click();
  await page
    .getByRole("checkbox", { name: "填补 合成员工甲", exact: true })
    .check();
  await page.getByLabel("合成员工甲 员工类型", { exact: true }).fill("线上");
  await page.getByLabel("合成员工甲 工资天数", { exact: true }).fill("20");
  await page.getByLabel("合成员工甲 出勤天数", { exact: true }).fill("5");
  await page.getByRole("button", { name: "预览所选人员", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "确认填报内容", exact: true }),
  ).toBeVisible();
  expect(fixture.writes.map((write) => write.path)).toEqual([
    prefix + "/months",
  ]);
  await page.screenshot({
    animations: "disabled",
    path: testInfo.outputPath("manual-confirm.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "确认提交出勤", exact: true }).click();
  await expect(page.getByText("本次出勤已生效", { exact: true })).toBeVisible();
  expect(fixture.writes[1].body).toMatchObject({
    target_kind: "PROJECT",
    target_id: 12,
    rows: [expect.objectContaining({ person_id: 5, attendance_days: "5" })],
  });
  expect(fixture.unexpected).toEqual([]);
  expect(fixture.errors).toEqual([]);
});

test("review-only HR decides the frozen project, department and removal change once", async ({
  page,
}, testInfo) => {
  const fixture = await installFixtures(page, "HR");
  await page.goto("/todos/71");
  await expect(
    page.getByRole("heading", {
      name: "合成甲PM 2026-10 月度出勤审批",
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByText("合成交付线", { exact: true })).toBeVisible();
  await expect(page.getByLabel("出勤天数", { exact: true })).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "提交修改", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "确认本次变更", exact: true }),
  ).toHaveCount(0);
  await page
    .getByLabel("人事核对意见", { exact: true })
    .fill("已核对新增、部门出勤和移除记录");
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
  await page.screenshot({
    animations: "disabled",
    path: testInfo.outputPath("hr-whole-change-review.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "通过本次变更", exact: true }).click();
  await expect(page.getByText("已生效", { exact: true })).toBeVisible();
  expect(fixture.writes).toHaveLength(1);
  expect(fixture.writes[0]).toMatchObject({
    path: prefix + "/month-changes/21/review",
    body: {
      version: 2,
      decision: "APPROVE",
      reason: "已核对新增、部门出勤和移除记录",
    },
  });
  expect(fixture.unexpected).toEqual([]);
  expect(fixture.errors).toEqual([]);
});
test("an unconfirmed source can be cancelled without publishing effective changes", async ({
  page,
}) => {
  const fixture = await installFixtures(page, "PM");
  await page.goto("/attendance/month-changes/21?owner=3&month=2026-11");
  await page.getByRole("button", { name: "取消本次提报", exact: true }).click();
  await expect(page).toHaveURL((url) => url.pathname === "/attendance" && url.searchParams.get("owner") === "3" && url.searchParams.get("month") === "2026-11");
  await expect(page.getByText("PM 月度出勤", { exact: true })).toBeVisible();
  expect(fixture.writes).toHaveLength(1);
  expect(fixture.writes[0]).toMatchObject({
    path: prefix + "/month-changes/21/cancel",
    body: { version: 2 },
  });
  expect(fixture.unexpected).toEqual([]);
  expect(fixture.errors).toEqual([]);
});
