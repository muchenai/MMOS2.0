import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { fillDateInput } from "../../test/dateInput";
import { AttendanceMonthWorkspace } from "./AttendanceMonthWorkspace";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
const api = vi.hoisted(() => ({
  owners: vi.fn(),
  months: vi.fn(),
  targets: vi.fn(),
  summary: vi.fn(),
  effective: vi.fn(),
  effectiveTargets: vi.fn(),
  create: vi.fn(),
  scopes: vi.fn(),
  history: vi.fn(),
}));
vi.mock("./api", () => ({ monthApi: api }));
const caps = {
  can_read: true,
  can_submit: true,
  can_manage_scope: false,
  can_view_summary: false,
  can_reconcile_duplicates: false,
  default_owner_pm_id: 3,
  selectable_months: ["2026-11", "2026-10"],
  template_headers: [],
};
beforeEach(() => {
  sessionStorage.clear();
  window.history.replaceState({}, "", "/attendance");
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
  api.history.mockResolvedValue({ items: [], total: 0 });
});
/** The header button renders disabled until an owner PM is resolved, so wait before clicking. */
async function openSubmit() {
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "提报出勤" })).toBeEnabled(),
  );
  fireEvent.click(screen.getByRole("button", { name: "提报出勤" }));
}
it("switches the month detail filters and table header with the active month tab", async () => {
  api.months.mockResolvedValue({ items: [{ id: 11, totals: null }], total: 1 });
  api.effective.mockResolvedValue({ items: [], total: 0 });
  api.effectiveTargets.mockResolvedValue({ items: [], total: 0 });
  render(<AppProviders><AttendanceMonthWorkspace capabilities={caps} navigate={vi.fn()} /></AppProviders>);
  const search = await screen.findByLabelText("搜索出勤明细");
  expect(screen.getByLabelText("出勤月份").closest("[data-sticky-layer]")).toContainElement(screen.getByLabelText("归属 PM"));
  expect(screen.getByRole("tablist").closest("[data-sticky-layer]")).toContainElement(screen.getByLabelText("月表内容"));
  expect(search.closest("[data-sticky-layer]")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "提报记录" }));
  const heading = await screen.findByRole("columnheader", { name: "提交编号" });
  expect(heading.closest(".ant-table-sticky-holder")).toBeInTheDocument();
  expect(search).not.toBeInTheDocument();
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
  let complete!: (value: { id: number }) => void;
  api.create.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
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
  await openSubmit();
  expect(
    await screen.findByRole("dialog", { name: "提报出勤" }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("radio", { name: "飞书表格导入" }));
  fireEvent.change(screen.getByLabelText("飞书出勤表格链接"), {
    target: { value: "https://example.feishu.cn/sheets/doc?sheet=one" },
  });
  fireEvent.click(screen.getByRole("button", { name: "读取并预览出勤表" }));
  await waitFor(() =>
    expect(api.create).toHaveBeenCalledWith(
      expect.objectContaining({ owner_pm_id: 3, month: "2026-11" }),
    ),
  );
  expect(
    screen.queryByRole("button", { name: "关闭" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("radio", { name: "手工填报" })).toBeDisabled();
  expect(screen.getByRole("button", { name: /正在读取出勤表/ })).toBeDisabled();
  await act(async () => complete({ id: 21 }));
  expect(navigate).toHaveBeenCalledWith("/attendance/month-changes/21?owner=3&month=2026-11");
  expect(api.effective).not.toHaveBeenCalled();
  expect(api.summary).not.toHaveBeenCalled();
  expect(
    screen.queryByRole("tab", { name: "本 PM 人员汇总" }),
  ).not.toBeInTheDocument();
});
it("keeps the submit denial visible after the permission refresh closes the dialog", async () => {
  const navigate = vi.fn();
  api.create.mockRejectedValueOnce(new ApiError(403, "无权访问"));
  render(<AppProviders><AttendanceMonthWorkspace capabilities={caps} navigate={navigate} /></AppProviders>);
  await openSubmit();
  fireEvent.change(await screen.findByLabelText("飞书出勤表格链接"), {
    target: { value: "https://example.feishu.cn/sheets/doc?sheet=one" },
  });
  fireEvent.click(screen.getByRole("button", { name: "读取并预览出勤表" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  await waitFor(() => expect(api.owners).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(screen.getByText("无权为所选 PM 提报本月完整出勤表，请核对提报范围。")).toBeVisible());
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});
it("keeps management in a first-level view and binds submission to the selected month", async () => {
  render(
    <AppProviders>
      <AttendanceMonthWorkspace
        capabilities={{ ...caps, can_manage_scope: true }}
        navigate={() => {}}
      />
    </AppProviders>,
  );
  const views = await screen.findByRole("radiogroup", { name: "出勤视图" });
  expect(
    within(views)
      .getAllByRole("radio")
      .map((item) => item.closest("label")?.textContent),
  ).toEqual(["PM 月度出勤", "责任范围配置"]);
  expect(within(views).getByRole("radio", { name: "PM 月度出勤" })).toBeChecked();
  expect(screen.queryByRole("button", { name: "出勤管理" })).not.toBeInTheDocument();
  await openSubmit();
  const dialog = await screen.findByRole("dialog", { name: "提报出勤" });
  expect(
    within(dialog)
      .getAllByRole("radio")
      .map((item) => item.closest("label")?.textContent),
  ).toEqual(["飞书表格导入", "手工填报"]);
  fireEvent.click(screen.getByRole("button", { name: "关闭" }));
  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
  fillDateInput(screen.getByLabelText("出勤月份"), "2026-10");
  await waitFor(() =>
    expect(api.months).toHaveBeenLastCalledWith(
      3,
      "2026-10",
      0,
      expect.any(AbortSignal),
    ),
  );
});
it("keeps the chosen view in the URL and reopens it from a link", async () => {
  api.scopes.mockResolvedValue({ items: [], total: 0 });
  const { unmount } = render(
    <AppProviders>
      <AttendanceMonthWorkspace
        capabilities={{ ...caps, can_manage_scope: true }}
        navigate={() => {}}
      />
    </AppProviders>,
  );
  const views = await screen.findByRole("radiogroup", { name: "出勤视图" });
  fireEvent.click(within(views).getByRole("radio", { name: "责任范围配置" }));
  expect(await screen.findByRole("button", { name: "新增责任范围" })).toBeVisible();
  expect(new URLSearchParams(window.location.search).get("view")).toBe("scope");
  // Submission belongs to the month view only.
  expect(screen.queryByRole("button", { name: "提报出勤" })).not.toBeInTheDocument();
  unmount();
  api.scopes.mockClear();
  render(
    <AppProviders>
      <AttendanceMonthWorkspace
        capabilities={{ ...caps, can_manage_scope: true }}
        navigate={() => {}}
      />
    </AppProviders>,
  );
  expect(await screen.findByRole("button", { name: "新增责任范围" })).toBeVisible();
  expect(screen.getByRole("radio", { name: "责任范围配置" })).toBeChecked();
  expect(api.scopes).toHaveBeenCalled();
});
it("hides the view switch when only the month view is available", async () => {
  render(
    <AppProviders>
      <AttendanceMonthWorkspace capabilities={caps} navigate={() => {}} />
    </AppProviders>,
  );
  await screen.findByLabelText("归属 PM");
  expect(
    screen.queryByRole("radiogroup", { name: "出勤视图" }),
  ).not.toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "提报出勤" })).toHaveLength(1);
});
it("keeps submit visible but disabled with its reason for a closed month", async () => {
  window.history.replaceState({}, "", "/attendance?month=2026-08");
  render(
    <AppProviders>
      <AttendanceMonthWorkspace capabilities={caps} navigate={() => {}} />
    </AppProviders>,
  );
  await waitFor(() =>
    expect(api.months).toHaveBeenCalledWith(3, "2026-08", 0, expect.any(AbortSignal)),
  );
  const button = screen.getByRole("button", { name: "提报出勤" });
  expect(button).toBeDisabled();
  fireEvent.mouseEnter(button.closest(".attendance-disabled-action")!);
  expect(
    await screen.findByText("该月份不可提报（可提报：2026-11、2026-10）"),
  ).toBeInTheDocument();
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
  expect(screen.queryByText("全量人员汇总")).not.toBeInTheDocument();
  expect(api.summary).not.toHaveBeenCalled();
});
it("opens project metric links across PM switches and clears the linked filter on month change", async () => {
  window.history.replaceState(null, "", "/attendance?month=2026-10&target_type=PROJECT&target_id=7");
  api.months.mockResolvedValue({ items: [{ id: 11, totals: null }], total: 1 });
  api.effective.mockResolvedValue({ items: [], total: 0 });
  api.effectiveTargets.mockResolvedValue({ items: [{ target_type: "PROJECT", target_id: 7, name: "项目甲" }] });
  render(<AppProviders><AttendanceMonthWorkspace capabilities={{ ...caps, default_owner_pm_id: null }} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("请选择归属 PM")).toBeVisible();
  expect(api.effective).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByLabelText("归属 PM"));
  fireEvent.click(await screen.findByText("赵PM", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(api.effective).toHaveBeenCalledWith(11, 0, expect.any(AbortSignal), { search: "", target_type: "PROJECT", target_id: 7 }));
  api.effective.mockClear();
  fireEvent.mouseDown(screen.getByLabelText("归属 PM"));
  fireEvent.click(await screen.findByText("王PM", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(api.effective).toHaveBeenLastCalledWith(11, 0, expect.any(AbortSignal), { search: "", target_type: "PROJECT", target_id: 7 }));
  api.effective.mockClear();
  fillDateInput(screen.getByLabelText("出勤月份"), "2026-11");
  await waitFor(() => expect(api.effective).toHaveBeenLastCalledWith(11, 0, expect.any(AbortSignal), { search: "", target_type: "" }));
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

it("keeps another selected PM across months and never substitutes an unavailable PM", async () => {
 render(<AppProviders><AttendanceMonthWorkspace capabilities={caps} navigate={() => {}} /></AppProviders>);
 fireEvent.mouseDown(await screen.findByLabelText("归属 PM"));
 fireEvent.click(await screen.findByText("赵PM", {selector: ".ant-select-item-option-content"}));
 fillDateInput(screen.getByLabelText("出勤月份"), "2026-10");
 await waitFor(() => expect(api.months).toHaveBeenCalledWith(4, "2026-10", 0, expect.any(AbortSignal)));
 api.owners.mockResolvedValue({items: [{id: 3, name: "王PM", employee_no: "PM3"}], total: 1});
 api.months.mockClear();
 fillDateInput(screen.getByLabelText("出勤月份"), "2026-09");
 expect(await screen.findByText("请选择归属 PM")).toBeVisible();
 expect(api.months).not.toHaveBeenCalled();
});

it("restores persisted month, PM and effective table filters on bare /attendance return while explicit URL overrides", async () => {
  api.months.mockResolvedValue({ items: [{ id: 11, totals: null }], total: 1 });
  api.effective.mockResolvedValue({ items: [], total: 45 });
  api.effectiveTargets.mockResolvedValue({ items: [], total: 0 });
  const renderWorkspace = () => (
    <AppProviders>
      <PilotNavigationProvider path="/attendance" userId={7}>
        <AttendanceMonthWorkspace capabilities={caps} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderWorkspace());
  await screen.findByLabelText("搜索出勤明细");

  fireEvent.mouseDown(screen.getByLabelText("归属 PM"));
  fireEvent.click(await screen.findByText("赵PM", { selector: ".ant-select-item-option-content" }));
  const search = await screen.findByLabelText("搜索出勤明细");
  fireEvent.change(search, { target: { value: "员工甲" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter", keyCode: 13 });
  await waitFor(() =>
    expect(api.effective).toHaveBeenLastCalledWith(
      11,
      0,
      expect.any(AbortSignal),
      expect.objectContaining({ search: "员工甲" }),
    ),
  );
  view.unmount();

  // Simulate returning to bare /attendance from /outputs tab.
  window.history.replaceState({}, "", "/attendance");
  api.months.mockClear();
  api.effective.mockClear();
  const restored = render(renderWorkspace());
  await waitFor(() =>
    expect(api.months).toHaveBeenCalledWith(4, "2026-11", 0, expect.any(AbortSignal)),
  );
  await waitFor(() =>
    expect(api.effective).toHaveBeenCalledWith(
      11,
      0,
      expect.any(AbortSignal),
      expect.objectContaining({ search: "员工甲" }),
    ),
  );
  expect(new URLSearchParams(window.location.search).get("owner")).toBe("4");
  expect(new URLSearchParams(window.location.search).get("search")).toBe("员工甲");

  // Clear button resets effective filters cleanly.
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() =>
    expect(api.effective).toHaveBeenLastCalledWith(
      11,
      0,
      expect.any(AbortSignal),
      { search: "", target_type: "" },
    ),
  );
  restored.unmount();

  // Explicit URL params override cached state.
  window.history.replaceState({}, "", "/attendance?month=2026-08");
  api.months.mockClear();
  render(renderWorkspace());
  await waitFor(() =>
    expect(api.months).toHaveBeenCalledWith(3, "2026-08", 0, expect.any(AbortSignal)),
  );
});
