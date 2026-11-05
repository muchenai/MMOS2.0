import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AttendanceMonthWorkspace } from "./AttendanceMonthWorkspace";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
const api = vi.hoisted(() => ({
  owners: vi.fn(),
  months: vi.fn(),
  targets: vi.fn(),
  summary: vi.fn(),
  effective: vi.fn(),
  create: vi.fn(),
  scopes: vi.fn(),
}));
vi.mock("./api", () => ({ monthApi: api }));
const caps = {
  enabled: true,
  ready: true,
  readiness_message: "",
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
  api.owners.mockResolvedValue({
    items: [
      { id: 3, name: "王PM", employee_no: "PM3" },
      { id: 4, name: "赵PM", employee_no: "PM4" },
    ],
    total: 2,
  });
  api.months.mockResolvedValue({ items: [], total: 0 });
  api.targets.mockResolvedValue({ items: [], total: 0 });
  api.summary.mockResolvedValue({ items: [], total: 0, scope: "OWNER" });
});
it("opens scope configuration independently without requesting month read or submit data", async () => {
  api.scopes.mockResolvedValue({ items: [], total: 0 });
  render(
    <AppProviders>
      <AttendanceMonthWorkspace
        capabilities={{
          ...caps,
          can_read: false,
          can_submit: false,
          can_manage_scope: true,
        }}
        navigate={() => {}}
      />
    </AppProviders>,
  );
  expect(
    await screen.findByRole("button", { name: "新增责任范围" }),
  ).toBeVisible();
  expect(api.scopes).toHaveBeenCalled();
  expect(api.owners).not.toHaveBeenCalled();
  expect(api.months).not.toHaveBeenCalled();
  expect(api.effective).not.toHaveBeenCalled();
  expect(api.summary).not.toHaveBeenCalled();
});
it("allows submit-only users to create a month change without fetching effective facts or summaries", async () => {
  const navigate = vi.fn();
  api.create.mockResolvedValue({ id: 21 });
  api.months.mockResolvedValue({
    total: 1,
    items: [
      {
        id: 11,
        owner_pm_id: 3,
        owner_pm_name: "王PM",
        month: "2026-11",
        version: 1,
        effective_count: null,
        totals: null,
      },
    ],
  });
  render(
    <AppProviders>
      <AttendanceMonthWorkspace
        capabilities={{ ...caps, can_read: false }}
        navigate={navigate}
      />
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "在线整表" }));
  fireEvent.change(screen.getByLabelText("飞书出勤表格链接"), {
    target: { value: "https://example.feishu.cn/sheets/doc?sheet=one" },
  });
  fireEvent.click(screen.getByRole("button", { name: "读取并预览出勤表" }));
  await waitFor(() =>
    expect(api.create).toHaveBeenCalledWith(
      expect.objectContaining({ owner_pm_id: 3, month: "2026-11" }),
    ),
  );
  expect(navigate).toHaveBeenCalledWith("/attendance/month-changes/21");
  expect(api.effective).not.toHaveBeenCalled();
  expect(api.summary).not.toHaveBeenCalled();
  expect(
    screen.queryByRole("tab", { name: "本 PM 人员小计" }),
  ).not.toBeInTheDocument();
});
it("defaults to the current owner and only presents authorized PM choices", async () => {
  render(
    <AppProviders>
      <AttendanceMonthWorkspace capabilities={caps} navigate={() => {}} />
    </AppProviders>,
  );
  const select = await screen.findByLabelText("归属 PM");
  await waitFor(() =>
    expect(api.months).toHaveBeenCalledWith(
      3,
      "2026-11",
      0,
      expect.any(AbortSignal),
    ),
  );
  fireEvent.mouseDown(select);
  fireEvent.click(
    await screen.findByText("赵PM", {
      selector: ".ant-select-item-option-content",
    }),
  );
  await waitFor(() =>
    expect(api.months).toHaveBeenLastCalledWith(
      4,
      "2026-11",
      0,
      expect.any(AbortSignal),
    ),
  );
  expect(screen.queryByText("全量人员月度汇总")).not.toBeInTheDocument();
  expect(api.summary).not.toHaveBeenCalled();
});
it("hides stale PM responses after permission loss", async () => {
  let resolve!: (value: unknown) => void;
  api.owners
    .mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    )
    .mockResolvedValue({ items: [], total: 0 });
  render(
    <AppProviders>
      <AttendanceMonthWorkspace capabilities={caps} navigate={() => {}} />
    </AppProviders>,
  );
  await waitFor(() => expect(api.owners).toHaveBeenCalledTimes(1));
  await act(async () =>
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)),
  );
  await act(async () =>
    resolve({ items: [{ id: 99, name: "已撤权PM" }], total: 1 }),
  );
  expect(screen.queryByText("已撤权PM")).not.toBeInTheDocument();
  expect(api.months).not.toHaveBeenCalledWith(
    99,
    expect.anything(),
    expect.anything(),
    expect.anything(),
  );
});
