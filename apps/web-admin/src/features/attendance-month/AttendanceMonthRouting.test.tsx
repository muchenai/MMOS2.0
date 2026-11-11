import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import AttendancePage from "../attendance/AttendancePage";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
const api = vi.hoisted(() => ({
  capabilities: vi.fn(),
  owners: vi.fn(),
  months: vi.fn(),
}));
vi.mock("./api", () => ({ monthApi: api }));
vi.mock("../attendance/AttendanceDetail", () => ({
  AttendanceDetail: ({ readOnly }: { readOnly?: boolean }) => (
    <p>{readOnly ? "历史详情只读" : "旧详情可写"}</p>
  ),
  AttendanceSummary: () => null,
  AttendanceRows: () => null,
}));
const caps = {
  enabled: true,
  ready: false,
  readiness_message: "请处理旧记录归属冲突",
  can_read: true,
  can_submit: true,
  can_manage_scope: false,
  can_view_summary: false,
  can_reconcile_duplicates: false,
  default_owner_pm_id: 3,
  selectable_months: ["2026-11", "2026-10"],
};
beforeEach(() => {
  vi.clearAllMocks();
  api.capabilities.mockResolvedValue(caps);
  api.owners.mockResolvedValue({ items: [{ id: 3, name: "王PM" }], total: 1 });
  api.months.mockResolvedValue({ items: [], total: 0 });
});
it("blocks new write tabs behind migration readiness", async () => {
  render(
    <AppProviders>
      <AttendancePage capabilities={EMPTY_CAPABILITIES} />
    </AppProviders>,
  );
  await screen.findByText("请处理旧记录归属冲突");
  expect(screen.queryByText("在线整表")).not.toBeInTheDocument();
  expect(screen.queryByText("按对象填补")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "提交出勤" }),
  ).not.toBeInTheDocument();
});
it("keeps direct old submission links read only after cutover", async () => {
  render(
    <AppProviders>
      <AttendancePage
        capabilities={EMPTY_CAPABILITIES}
        path="/attendance/submissions/7"
      />
    </AppProviders>,
  );
  expect(await screen.findByText("历史详情只读")).toBeVisible();
  expect(screen.queryByText("旧详情可写")).not.toBeInTheDocument();
});
it("revalidates editable months after focus without resetting the selected month", async () => {
  api.capabilities.mockResolvedValue({ ...caps, ready: true });
  render(<AppProviders><AttendancePage capabilities={EMPTY_CAPABILITIES} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "提报出勤" })).toBeVisible();
  api.capabilities.mockResolvedValue({ ...caps, ready: true, selectable_months: ["2026-12"] });
  fireEvent(window, new Event("focus"));
  await waitFor(() => expect(screen.queryByRole("button", { name: "提报出勤" })).not.toBeInTheDocument());
  expect(screen.getByLabelText("出勤月份")).toHaveValue("2026-11");
});
