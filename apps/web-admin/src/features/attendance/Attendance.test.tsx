import {
  fireEvent,
  render,
  screen,
  waitFor,
  act,
} from "@testing-library/react";
import { expect, it, vi, beforeEach } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import {
  EMPTY_CAPABILITIES,
  PERMISSIONS_CHANGED_EVENT,
} from "../projects/permissions";
import { buildNavigation, findNavigationLabel } from "../../app/navigation";
import { buildBreadcrumbs } from "../../app/breadcrumbs";
import {
  permissionInfo,
  type CatalogPermission,
} from "../permissions/permissionCatalog";
import { AttendanceSubmit } from "./AttendanceSubmit";
import { AttendanceTodo } from "./AttendanceTodo";
import { AttendanceRowEditor } from "./AttendanceRowEditor";
import { AttendanceDetail } from "./AttendanceDetail";
import { LegacyAttendancePage as AttendancePage } from "./AttendancePage";
import type { Schema } from "../projects/api";
const {
  submit,
  reviewRows,
  review,
  edit,
  capabilities,
  projects,
  rosterApi,
  effective,
  history,
  detail,
  rows,
} = vi.hoisted(() => ({
  submit: vi.fn(),
  reviewRows: vi.fn(),
  review: vi.fn(),
  edit: vi.fn(),
  capabilities: vi.fn(),
  projects: vi.fn(),
  rosterApi: vi.fn(),
  effective: vi.fn(),
  history: vi.fn(),
  detail: vi.fn(),
  rows: vi.fn(),
}));
vi.mock("./api", () => ({
  attendanceApi: {
    submit,
    reviewRows,
    review,
    edit,
    capabilities,
    projects,
    roster: rosterApi,
    effective,
    history,
    detail,
    rows,
  },
}));
const roster = {
  month: "2026-09",
  project_id: 12,
  project_code: "SYNTH",
  project_name: "合成项目",
  pm_name: "合成PM",
  pa_name: "合成PA",
  can_read: false,
  can_submit: true,
  items: [
    {
      person_key: "person:1",
      employee_no: "E1",
      name: "合成甲",
      roles: ["PM"],
      eligible: true,
      reason: "",
      person_id: 1,
    },
    {
      person_key: "person:2",
      employee_no: "E2",
      name: "合成乙",
      roles: ["QA", "ANNOTATOR"],
      eligible: true,
      reason: "",
      person_id: 2,
    },
    {
      person_key: "external:3",
      employee_no: "",
      name: "合成兼职",
      roles: ["ANNOTATOR"],
      eligible: false,
      reason: "temporary_external_excluded",
      person_id: null,
    },
  ],
} satisfies Schema["AttendanceRosterOut"];
const task = {
  id: 9,
  type: "PROJECT_MONTHLY_ATTENDANCE",
  title: "合成出勤审核",
  application_id: 0,
  attendance_submission_id: 5,
  project_id: 12,
  can_review: false,
  created_at: "2026-10-04T01:00:00Z",
  handled_at: null,
  customer_name: "合成客户",
  initiator_id: 1,
  initiator_name: "合成PM",
  initiator_department_name: "合成部门",
  round: 1,
  status: "PENDING",
  submitted_snapshot: { month: "2026-09", project_code: "SYNTH" },
  routing_mode: "LEGACY", assignment_version: 0, can_reassign: false,
  attendance_request: null,
} satisfies Schema["AttendanceTodoDetail"];
beforeEach(() => {
  vi.clearAllMocks();
  capabilities.mockResolvedValue({
    can_read: true,
    can_submit: true,
    can_review: false,
    selectable_months: ["2026-10", "2026-09"],
  });
  projects.mockResolvedValue({
    count: 1,
    items: [
      {
        project_id: 12,
        project_code: "SYNTH",
        project_name: "合成项目",
        can_read: true,
        can_submit: true,
      },
    ],
  });
  rosterApi.mockResolvedValue({ ...roster, can_read: true });
  effective.mockResolvedValue({ count: 0, items: [] });
  history.mockResolvedValue({ count: 0, items: [] });
});
it("places independent attendance read/submit under combined entry and keeps reviewer-only out of project navigation", () => {
  const navigation = buildNavigation({
    capabilities: {
      ...EMPTY_CAPABILITIES,
      operations: { "annotation.submit_monthly_attendance": true },
    },
    canReadAudit: false,
  });
  const management = navigation.find((item) => item.key === "project-center")?.children?.find(item => item.key === "project-management")?.children || [];
  // Decoration does not change which business destinations this permission grants.
  expect(management.map(({ key, label }) => ({ key, label }))).toEqual([
    { key: "/output-attendance", label: "产出出勤" },
  ]);
  expect(findNavigationLabel(navigation, "/attendance/submissions/5")).toBe(
    "产出出勤",
  );
  expect(
    buildBreadcrumbs("/attendance/submissions/5", "MMOS", navigation).map(
      (item) => item.label,
    ),
  ).toEqual(["MMOS", "产出出勤", "提报详情"]);
  expect(
    JSON.stringify(
      buildNavigation({
        capabilities: {
          ...EMPTY_CAPABILITIES,
          operations: { "annotation.review_monthly_attendance": true },
        },
        canReadAudit: false,
      }),
    ),
  ).not.toContain("/attendance");
});
const effectiveRow = {
  id: 7,
  row_id: 31,
  person_key: "person:1",
  employee_no: "E1",
  name: "合成甲",
  role: "PM",
  values: {
    employee_type: "线上",
    wage_days: "20",
    attendance_days: "19",
    performance_amount: null,
    extra_amount: null,
    remarks: null,
  },
  submission_id: 5,
  submitted_at: "2026-10-03T10:00:00Z",
  effective_at: "2026-10-03T10:01:00Z",
  source_kind: "ONLINE",
  source_snapshot: { project_code: "SYNTH", project_name: "合成项目" },
  actor_id: 1,
  actor_name: "合成PM",
  version: 3,
  can_edit: true,
  edit_reason: "",
} satisfies Schema["AttendanceEffectiveRow"];
const candidate = {
  id: 31,
  ordinal: 1,
  person_key: "person:1",
  employee_no: "E1",
  name: "合成甲",
  role: "PM",
  values: {
    employee_type: "线上",
    wage_days: null,
    attendance_days: "19",
    performance_amount: null,
    extra_amount: null,
    remarks: null,
  },
  raw_values: {
    employee_type: "线上",
    wage_days: "invalid",
    attendance_days: "19",
  },
  errors: ["invalid_number:wage_days"],
  updated: false,
  effective_at: null,
  replaces_id: 7,
  source_record_key: "syntheticAttendanceOne",
  version: 3,
  can_edit: true,
  edit_reason: "",
} satisfies Schema["AttendanceRowOut"];
const request = {
  id: 5,
  project_id: 12,
  month: "2026-09",
  actor_id: 1,
  actor_name: "合成PM",
  submitted_at: "2026-10-04T01:00:00Z",
  source_kind: "ONLINE",
  source_snapshot: {
    project_code: "SYNTH",
    project_name: "合成项目",
    url: "https://synthetic.feishu.cn/base/app?view=view",
  },
  read_status: "PARTIAL",
  approval_status: "PENDING_REVIEW",
  late: true,
  valid_count: 1,
  error_count: 1,
  missing_columns: ["提成/绩效（特殊项目，非人事核算）"],
  error_code: "",
  finished_at: "2026-10-04T01:01:00Z",
  version: 3,
  kind: "WHOLE",
  reviewer_id: null,
  reviewer_name: "",
  reviewed_at: null,
  review_reason: "",
  todo_id: 9,
  can_view_submission: false,
  roster_snapshot: [],
  row_count: 1,
  rows: [candidate],
} satisfies Schema["AttendanceDetail"];
it("HR reviewer inspects immutable candidates and requires a rejection reason without granting fact navigation", async () => {
  reviewRows.mockResolvedValue({ count: 1, items: [candidate] });
  review.mockRejectedValue(new Error("审核版本已变化"));
  render(
    <AppProviders>
      <AttendanceTodo
        task={{ ...task, can_review: true, attendance_request: request }}
        navigate={vi.fn()}
        reload={vi.fn()}
        deny={vi.fn()}
      />
    </AppProviders>,
  );
  expect(
    screen.queryByRole("button", { name: "查看项目出勤" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByLabelText("统计月")).not.toBeInTheDocument();
  expect(await screen.findByText("数字无效：工资天数")).toBeInTheDocument();
  expect(screen.getAllByText("—").length > 0).toBe(true);
  expect(screen.getByText("替换原行 #7")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "驳回出勤" }));
  await screen.findByText("请填写驳回原因");
  expect(review).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("出勤处理原因"), {
    target: { value: "请核对考勤" },
  });
  fireEvent.click(screen.getByRole("button", { name: "驳回出勤" }));
  await screen.findByText("审核版本已变化");
  expect(review).toHaveBeenCalledWith(5, {
    version: 3,
    decision: "RETURN",
    reason: "请核对考勤",
    idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/),
  });
  expect(reviewRows).toHaveBeenCalledWith(5, 0, false, expect.any(AbortSignal));
});
it("shows rejected history reason and enables new candidate edit without exposing raw unknown fields", async () => {
  detail.mockResolvedValue({
    ...request,
    can_view_submission: true,
    approval_status: "REJECTED",
    review_reason: "请核对考勤",
    reviewer_id: 2,
    reviewer_name: "合成HR",
    reviewed_at: "2026-10-04T02:00:00Z",
  });
  rows.mockResolvedValue({ count: 1, items: [candidate] });
  render(
    <AppProviders>
      <AttendanceDetail id={5} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("请核对考勤");
  expect(screen.getByText("已驳回")).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "修改行" })).toBeEnabled();
});
it("keeps old effective values and renders denied edit reason in Chinese", async () => {
  effective.mockResolvedValue({
    count: 1,
    items: [
      { ...effectiveRow, can_edit: false, edit_reason: "month_not_editable" },
    ],
  });
  render(
    <AppProviders>
      <AttendancePage
        path="/attendance/projects"
        capabilities={{
          ...EMPTY_CAPABILITIES,
          operations: { "annotation.view_monthly_attendance": true },
        }}
      />
    </AppProviders>,
  );
  const editButton = await screen.findByRole("button", { name: /^修\s*改$/ });
  expect(editButton).toBeDisabled();
  expect(editButton).toHaveAttribute("title", "仅当前月或上个月可修改");
  expect(screen.getAllByText("—").length > 0).toBe(true);
});
it("single edit preserves identity and sends only changed whitelist fields with candidate row id and server version", async () => {
  edit.mockRejectedValue(new Error("已有重叠申请"));
  render(
    <AppProviders>
      <AttendanceRowEditor
        row={effectiveRow}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  expect(screen.getByLabelText("工号")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("额外金额"), {
    target: { value: "0" },
  });
  fireEvent.click(screen.getByRole("button", { name: "提交修改" }));
  await screen.findByText("额外金额须填写备注");
  expect(edit).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("备注"), {
    target: { value: "合成更正" },
  });
  fireEvent.click(screen.getByRole("button", { name: "提交修改" }));
  await screen.findByText("已有重叠申请");
  expect(edit.mock.calls[0][0]).toBe(31);
  expect(edit.mock.calls[0][1]).toMatchObject({
    version: 3,
    values: {
      extra_amount: "0",
      remarks: "合成更正",
    },
  });
  expect(Object.keys(edit.mock.calls[0][1].values).sort()).toEqual([
    "extra_amount",
    "remarks",
  ]);
});
it("permits a remarks-only edit of a sparse effective row without inventing absent employee type or days", async () => {
  edit.mockRejectedValue(new Error("合成请求失败"));
  const sparse = {
    ...effectiveRow,
    values: { remarks: "原备注" },
  } satisfies Schema["AttendanceEffectiveRow"];
  render(
    <AppProviders>
      <AttendanceRowEditor row={sparse} onSaved={vi.fn()} onDenied={vi.fn()} />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("备注"), {
    target: { value: "合成更正" },
  });
  fireEvent.click(screen.getByRole("button", { name: "提交修改" }));
  await waitFor(() => expect(edit.mock.calls.length > 0).toBe(true));
  expect(Object.keys(edit.mock.calls[0][1].values)).toEqual(["remarks"]);
  expect(edit.mock.calls[0][1].values.remarks === "合成更正").toBe(true);
  expect(screen.queryByText("员工类型须为线上或线下")).not.toBeInTheDocument();
});
it("corrects invalid sparse history without sending missing optional amounts or remarks as clears", async () => {
  edit.mockRejectedValue(new Error("合成请求失败"));
  const sparse = {
    ...candidate,
    values: { employee_type: "线上", wage_days: null, attendance_days: "19" },
  } satisfies Schema["AttendanceRowOut"];
  render(
    <AppProviders>
      <AttendanceRowEditor row={sparse} onSaved={vi.fn()} onDenied={vi.fn()} />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("工资天数"), {
    target: { value: "22" },
  });
  fireEvent.click(screen.getByRole("button", { name: "提交修改" }));
  await waitFor(() => expect(edit.mock.calls.length > 0).toBe(true));
  expect(Object.keys(edit.mock.calls[0][1].values)).toEqual(["wage_days"]);
  expect(edit.mock.calls[0][1].values.wage_days === "22").toBe(true);
});
it("submits an extra-only edit when sparse history leaves retained remarks unknown", async () => {
  edit.mockRejectedValue(new Error("合成请求失败"));
  render(
    <AppProviders>
      <AttendanceRowEditor
        row={{ ...candidate, values: { extra_amount: "7" } }}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("额外金额"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "提交修改" }));
  await waitFor(() => expect(edit).toHaveBeenCalled());
  expect(edit.mock.calls[0][1].values).toEqual({ extra_amount: "0" });
});
it.each([null, ""])("blocks extra amount when current remarks are explicitly %s", async (remarks) => {
  render(
    <AppProviders>
      <AttendanceRowEditor
        row={{ ...effectiveRow, values: { extra_amount: "7", remarks } }}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("额外金额"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "提交修改" }));
  await screen.findByText("额外金额须填写备注");
  expect(edit).not.toHaveBeenCalled();
});
it("sends an explicit optional clear but removes changes reverted to an existing value", async () => {
  edit.mockRejectedValue(new Error("合成请求失败"));
  render(
    <AppProviders>
      <AttendanceRowEditor
        row={{
          ...effectiveRow,
          values: { remarks: "原备注", performance_amount: "5" },
        }}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("备注"), {
    target: { value: "更正" },
  });
  fireEvent.change(screen.getByLabelText("备注"), {
    target: { value: "原备注" },
  });
  fireEvent.change(screen.getByLabelText("提成绩效"), {
    target: { value: "" },
  });
  fireEvent.click(screen.getByRole("button", { name: "提交修改" }));
  await waitFor(() => expect(edit.mock.calls.length > 0).toBe(true));
  expect(Object.keys(edit.mock.calls[0][1].values)).toEqual([
    "performance_amount",
  ]);
  expect(edit.mock.calls[0][1].values.performance_amount === "").toBe(true);
});
it("allows reading retained older month but disables new submissions", async () => {
  render(
    <AppProviders>
      <AttendancePage
        path="/attendance/projects"
        capabilities={{
          ...EMPTY_CAPABILITIES,
          operations: {
            "annotation.view_monthly_attendance": true,
            "annotation.submit_monthly_attendance": true,
          },
        }}
      />
    </AppProviders>,
  );
  fireEvent.change(await screen.findByLabelText("统计月"), {
    target: { value: "2026-08" },
  });
  await screen.findByText(/历史月份只读/);
  expect(screen.getByRole("button", { name: "提报出勤" })).toBeDisabled();
  await waitFor(() =>
    expect(effective).toHaveBeenCalledWith(
      12,
      "2026-08",
      0,
      expect.any(AbortSignal),
    ),
  );
});
it("excludes attendance wage read/submit/review from project permission group", () => {
  for (const action of ["view", "submit", "review"]) {
    const permission = {
      code: `annotation.${action}_monthly_attendance`,
      module: "annotation",
      object: "monthly_attendance",
      action,
      name: "出勤",
      deprecated: false,
      integration_status: "integrated",
      scope_description: "按归属 PM 与出勤责任限定", supported_scopes: ["self", "all"],
    } satisfies CatalogPermission;
    expect(permissionInfo(permission).category).toBe("hr");
  }
});
it("retains online URL after server conflict and prevents repeated pending submits", async () => {
  submit.mockRejectedValue(new Error("本月有重叠的待审批提交"));
  render(
    <AppProviders>
      <AttendanceSubmit roster={roster} onSaved={vi.fn()} onDenied={vi.fn()} />
    </AppProviders>,
  );
  const url = "https://synthetic.feishu.cn/base/app?view=view";
  fireEvent.change(screen.getByLabelText("飞书出勤表格链接"), {
    target: { value: url },
  });
  fireEvent.click(screen.getByRole("button", { name: "读取并提报" }));
  await screen.findByText("本月有重叠的待审批提交");
  expect(screen.getByLabelText("飞书出勤表格链接")).toHaveValue(url);
  let resolve!: (value: Schema["AttendanceSubmissionOut"]) => void;
  submit.mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const retry = screen.getByRole("button", { name: /读取并提报/ });
  await waitFor(() => expect(retry).not.toBeDisabled());
  fireEvent.click(retry);
  fireEvent.click(retry);
  await waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
  await act(async () => {
    resolve({
      id: 5,
      project_id: 12,
      month: "2026-09",
      actor_id: 1,
      actor_name: "合成PM",
      submitted_at: "2026-10-04T01:00:00Z",
      source_kind: "ONLINE",
      source_snapshot: {},
      read_status: "QUEUED",
      approval_status: "PENDING_REVIEW",
      late: true,
      valid_count: 0,
      error_count: 0,
      missing_columns: [],
      error_code: "",
      finished_at: null,
      version: 1,
      kind: "WHOLE",
      reviewer_id: null,
      reviewer_name: "",
      reviewed_at: null,
      review_reason: "",
      todo_id: null,
    });
  });
});
it("keeps full roster including invalid rows and requires explicit role choices without enabling excluded people", async () => {
  submit.mockRejectedValue(new Error("合成保存失败"));
  render(
    <AppProviders>
      <AttendanceSubmit roster={roster} onSaved={vi.fn()} onDenied={vi.fn()} />
    </AppProviders>,
  );
  fireEvent.click(screen.getByText("手动填写"));
  expect(screen.getByText(/合成兼职/)).toBeInTheDocument();
  expect(screen.getByLabelText("合成乙 项目角色")).toHaveValue("");
  fireEvent.change(screen.getByLabelText("合成甲 员工类型"), {
    target: { value: "线上" },
  });
  fireEvent.change(screen.getByLabelText("合成甲 工资天数"), {
    target: { value: "20" },
  });
  fireEvent.change(screen.getByLabelText("合成甲 出勤天数"), {
    target: { value: "19" },
  });
  fireEvent.click(screen.getByLabelText("确认异常行保留原有效值"));
  fireEvent.click(screen.getByRole("button", { name: "提报全员数据" }));
  await screen.findByText("合成保存失败");
  expect(screen.getByLabelText("合成甲 工资天数")).toHaveValue("20");
  expect(submit.mock.calls[0][0].rows).toHaveLength(2);
  expect(submit.mock.calls[0][0].rows[1]).toMatchObject({
    person_key: "person:2",
    role: "",
    wage_days: "",
  });
});
it("renders safe nullable attendance Todo metadata with no wage data or project fact link", () => {
  render(
    <AppProviders>
      <AttendanceTodo
        task={task}
        navigate={vi.fn()}
        reload={vi.fn()}
        deny={vi.fn()}
      />
    </AppProviders>,
  );
  expect(screen.getByText("2026-09")).toBeInTheDocument();
  expect(screen.queryByText("待处理")).toBeInTheDocument();
  expect(screen.getByText(/无明细查看权限/)).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "查看项目出勤" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "通过出勤" }),
  ).not.toBeInTheDocument();
});
it("clears submitted data on permissions event and ignores stale save completion", async () => {
  let resolve!: (value: unknown) => void;
  submit.mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const saved = vi.fn();
  const view = render(
    <AppProviders>
      <AttendanceSubmit roster={roster} onSaved={saved} onDenied={vi.fn()} />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("飞书出勤表格链接"), {
    target: { value: "https://synthetic.feishu.cn/base/app?view=view" },
  });
  fireEvent.click(screen.getByRole("button", { name: "读取并提报" }));
  await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByLabelText("飞书出勤表格链接")).not.toBeInTheDocument();
  view.unmount();
  await act(async () => resolve({}));
  expect(saved).not.toHaveBeenCalled();
});

it("prefills saved effective attendance without reading the online sheet", () => {
  const initial = { ...roster, can_read: true, items: roster.items.map((item, index) => ({ ...item, effective_values: index === 0 ? { [item.roles[0]]: { wage_days: "21", employee_type: "线下", attendance_days: "20" } } : {} })) };
  render(<AppProviders><AttendanceSubmit roster={initial} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByText("手动填写"));
  expect(screen.getByLabelText("合成甲 工资天数")).toHaveValue("21");
  expect(screen.getByLabelText("合成甲 员工类型")).toHaveValue("线下");
  expect(submit).not.toHaveBeenCalled();
});

it("renders nullable historical effective values while preserving zero and eight days", () => {
  const initial = { ...roster, can_read: true, items: roster.items.map((item, index) => ({ ...item, effective_values: index === 0 ? { [item.roles[0]]: { wage_days: "0", employee_type: "线下", attendance_days: "8", performance_amount: null, extra_amount: null, remarks: null } } : {} })) };
  render(<AppProviders><AttendanceSubmit roster={initial} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByText("手动填写"));
  expect(screen.getByLabelText("合成甲 工资天数")).toHaveValue("0");
  expect(screen.getByLabelText("合成甲 出勤天数")).toHaveValue("8");
  expect(screen.getByLabelText("合成甲 额外金额")).toHaveValue("");
  expect(screen.getByLabelText("合成甲 备注")).toHaveValue("");
});
