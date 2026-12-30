import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthChangeDetail } from "./MonthChangeDetail";
const api = vi.hoisted(() => ({
  change: vi.fn(),
  preview: vi.fn(),
  confirm: vi.fn(),
  review: vi.fn(),
  retry: vi.fn(),
  cancel: vi.fn(),
}));
vi.mock("./api", () => ({ monthApi: api }));
const change = {
  id: 1,
  month_id: 4,
  owner_pm_id: 3,
  owner_pm_name: "王PM",
  month: "2026-10",
  actor_name: "李PA",
  kind: "ONLINE",
  status: "PREVIEW",
  submitted_at: "2026-11-03T12:00:00Z",
  late: false,
  version: 2,
  source_url: "",
  preview_token: "preview-a",
  valid_count: 1,
  error_count: 1,
  error_code: "",
  rows: [
    {
      id: 8,
      ordinal: 2,
      target_kind: "PROJECT",
      target_id: 12,
      target_name: "项目甲",
      person_id: 5,
      employee_no: "E1",
      name: "员工甲",
      action: "UPSERT",
      errors: [],
      values: { attendance_days: "5" },
    },
    {
      id: 9,
      ordinal: 3,
      target_kind: "DEPARTMENT",
      target_name: "部门乙",
      employee_no: "E2",
      name: "员工乙",
      action: "UPSERT",
      errors: ["required:attendance_days"],
      values: null,
      raw_values: { attendance_days: "错误天数", project_name: "部门乙" },
    },
  ],
  missing_records: [],
  can_confirm: true,
  can_review: false,
  can_retry: false,
  review_reason: "",
  reviewed_at: null,
};
beforeEach(() => {
  vi.clearAllMocks();
  api.change.mockResolvedValue(change);
  api.confirm.mockResolvedValue({
    ...change,
    status: "APPLIED",
    can_confirm: false,
  });
});
it("identifies mismatched header columns and links to the blank template", async () => {
  api.change.mockResolvedValue({
    ...change, status: "FAILED", error_code: "missing_attendance_columns",
    header_error_columns: ["C", "E", "I"], rows: [], valid_count: 0, error_count: 0,
    can_confirm: false, can_retry: true,
  });
  render(<AppProviders><MonthChangeDetail id={1} writable navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("第 3 行 C、E、I 列与模板不符")).toBeVisible();
  expect(screen.getByRole("link", { name: "下载模板" })).toHaveAttribute("href", "/attendance-month-template.xlsx");
  expect(screen.getByRole("button", { name: "重试读取" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "确认覆盖" })).not.toBeInTheDocument();
});
it("blocks duplicate imports and groups original sheet rows by target and employee", async () => {
  const rows = [4, 6, 12, 16, 24, 29].map((ordinal) => ({
    ...change.rows[0], id: ordinal, ordinal,
    target_id: [6, 12, 29].includes(ordinal) ? 13 : 12,
    errors: ordinal === 24 ? ["unknown_employee_no"] : ["duplicate_employee"],
  }));
  api.change.mockResolvedValue({
    ...change, status: "FAILED", error_code: "duplicate_employee", can_confirm: false,
    can_retry: true, valid_count: 0, error_count: rows.length, rows,
  });
  const navigate = vi.fn();
  render(<AppProviders><MonthChangeDetail id={1} writable navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("出勤重复，整表未提交")).toBeVisible();
  expect(screen.getByText("校验未通过")).toBeVisible();
  expect(screen.getByText(/第 4、16 行/)).toBeVisible();
  expect(screen.getByText(/第 6、12、29 行/)).toBeVisible();
  expect(screen.getByText("员工编号在人员主库中不存在或不唯一")).toBeVisible();
  expect(screen.queryByRole("button", { name: "确认覆盖" })).not.toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "重试读取" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回出勤提报" }));
  expect(navigate).toHaveBeenCalledWith("/attendance");
  expect(api.confirm).not.toHaveBeenCalled();
});
it("does not offer a stale duplicate preview for confirmation or skipping", async () => {
  api.change.mockResolvedValue({
    ...change, can_cancel: true, error_count: 2,
    rows: [4, 7].map((ordinal) => ({
      ...change.rows[0], id: ordinal, ordinal, errors: ["duplicate_employee"],
    })),
  });
  render(<AppProviders><MonthChangeDetail id={1} writable navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText(/第 4、7 行/)).toBeVisible();
  expect(screen.getByRole("button", { name: "取消本次提报" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "确认覆盖" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "刷新差异预览" })).not.toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
});
it("identifies formula errors by source row and field in a failed import", async () => {
  api.change.mockResolvedValue({
    ...change, status: "FAILED", error_code: "no_valid_rows", can_confirm: false,
    valid_count: 0, rows: [{ ...change.rows[0], ordinal: 21, errors: ["formula_error:employee_no"] }],
  });
  render(<AppProviders><MonthChangeDetail id={1} writable navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("公式计算失败：员工编号")).toBeVisible();
  expect(screen.getByText("21")).toBeVisible();
});
it("refreshes time-dependent confirmation permission on focus", async () => {
  render(<AppProviders><MonthChangeDetail id={1} writable navigate={() => {}} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "确认覆盖" })).toBeVisible();
  api.change.mockResolvedValue({ ...change, can_confirm: false });
  fireEvent(window, new Event("focus"));
  await waitFor(() => expect(screen.queryByRole("button", { name: "确认覆盖" })).not.toBeInTheDocument());
});
it("shows actor separately and blocks invalid complete tables", async () => {
  render(
    <AppProviders>
      <MonthChangeDetail id={1} writable navigate={() => {}} />
    </AppProviders>,
  );
  await screen.findByText("李PA");
  expect(screen.getByRole("heading", { name: "校验与变更预览" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "新增 1" })).toBeVisible();
  expect(screen.getByText("实际操作人")).toBeVisible();
  expect(screen.getByText("原值：错误天数")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "确认覆盖" }));
  expect(api.confirm).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "确认覆盖" })).toBeDisabled();
  expect(screen.queryByRole("checkbox", { name: "保留异常行记录，仅提交有效变更" })).not.toBeInTheDocument();
});
it("does not offer confirmation in a read-only detail", async () => {
  render(
    <AppProviders>
      <MonthChangeDetail id={1} writable={false} navigate={() => {}} />
    </AppProviders>,
  );
  await screen.findByText("李PA");
  expect(
    screen.queryByRole("button", { name: "确认覆盖" }),
  ).not.toBeInTheDocument();
});

it("shows confirmed removals explicitly and exposes only one whole-change HR decision", async () => {
  api.change.mockResolvedValue({
    ...change,
    status: "PENDING_REVIEW",
    can_confirm: false,
    can_review: true,
    error_count: 0,
    rows: [
      change.rows[0],
      {
        ...change.rows[0],
        id: 10,
        action: "REMOVE",
        expected_effective_id: 88,
        expected_effective_version: 4,
      },
    ],
  });
  api.review.mockResolvedValue({
    ...change,
    status: "APPLIED",
    can_confirm: false,
    can_review: false,
  });
  render(
    <AppProviders>
      <MonthChangeDetail id={1} writable navigate={() => {}} />
    </AppProviders>,
  );
  expect(await screen.findByText("已确认移除")).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "确认覆盖" }),
  ).not.toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "通过本次变更" })).toHaveLength(
    1,
  );
  fireEvent.click(screen.getByRole("button", { name: "通过本次变更" }));
  await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
  expect(api.review).toHaveBeenCalledWith(
    1,
    expect.objectContaining({ version: 2, decision: "APPROVE" }),
  );
});
it("cancels an unconfirmed source intent without confirming or reviewing any effective change", async () => {
  api.change.mockResolvedValue({ ...change, can_cancel: true });
  api.cancel.mockResolvedValue({ id: 1, status: "CANCELLED", version: 3 });
  const navigate = vi.fn();
  render(
    <AppProviders>
      <MonthChangeDetail id={1} writable navigate={navigate} />
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "取消本次提报" }));
  await waitFor(() =>
    expect(api.cancel).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        version: 2,
        idempotency_key: expect.any(String),
      }),
    ),
  );
  expect(api.confirm).not.toHaveBeenCalled();
  expect(api.review).not.toHaveBeenCalled();
  expect(navigate).toHaveBeenCalledWith("/attendance");
});
