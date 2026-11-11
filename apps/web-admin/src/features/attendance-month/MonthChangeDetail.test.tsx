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
it("refreshes time-dependent confirmation permission on focus", async () => {
  render(<AppProviders><MonthChangeDetail id={1} writable navigate={() => {}} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "确认本次变更" })).toBeVisible();
  api.change.mockResolvedValue({ ...change, can_confirm: false });
  fireEvent(window, new Event("focus"));
  await waitFor(() => expect(screen.queryByRole("button", { name: "确认本次变更" })).not.toBeInTheDocument());
});
it("shows actor separately and requires explicit exclusion before confirming valid rows", async () => {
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
  fireEvent.click(screen.getByRole("button", { name: "确认本次变更" }));
  expect(api.confirm).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("checkbox", { name: "保留异常行记录，仅提交有效变更" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "确认本次变更" }));
  await waitFor(() =>
    expect(api.confirm).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        version: 2,
        preview_token: "preview-a",
        exclude_errors: true,
        remove_effective_rows: [],
      }),
    ),
  );
});
it("does not offer confirmation while migration is not ready", async () => {
  render(
    <AppProviders>
      <MonthChangeDetail id={1} writable={false} navigate={() => {}} />
    </AppProviders>,
  );
  await screen.findByText("李PA");
  expect(
    screen.queryByRole("button", { name: "确认本次变更" }),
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
    screen.queryByRole("button", { name: "确认本次变更" }),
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
