import { Suspense, useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AppRoutes } from "../../app/AppRoutes";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import AttendanceMonthPage from "./AttendanceMonthPage";

const api = vi.hoisted(() => ({ capabilities: vi.fn(), owners: vi.fn(), months: vi.fn(), create: vi.fn(), change: vi.fn(), scopes: vi.fn() }));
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
  window.history.replaceState(null, "", "/attendance");
  vi.resetAllMocks();
  api.capabilities.mockResolvedValue(caps);
  api.owners.mockResolvedValue({ items: [{ id: 3, name: "归属 PM 甲" }, { id: 4, name: "归属 PM 乙" }], total: 2 });
  api.months.mockResolvedValue({ items: [], total: 0 });
});

function showPage(path = "/attendance") {
  return render(<AppProviders><AttendanceMonthPage path={path} navigate={vi.fn()} /></AppProviders>);
}

it("opens the PM workspace and permits submission even with obsolete false feature flags", async () => {
  api.capabilities.mockResolvedValue({ ...caps, enabled: false, ready: false, readiness_message: "旧版迁移提示" });
  showPage();
  await screen.findByText("本月尚无生效出勤", {}, { timeout: 5000 });
  const submit = screen.getByRole("button", { name: "提报出勤" });
  expect(submit).toBeEnabled();
  fireEvent.click(submit);
  api.create.mockResolvedValue({ id: 21 });
  const input = await screen.findByRole("textbox", { name: "飞书出勤表格链接" });
  expect(input).toBeEnabled();
  fireEvent.change(input, { target: { value: "https://example.feishu.cn/sheets/doc?sheet=sheet" } });
  fireEvent.click(screen.getByRole("button", { name: "读取并预览出勤表" }));
  await waitFor(() => expect(api.create).toHaveBeenCalledWith(expect.objectContaining({ owner_pm_id: 3, month: "2026-11" })));
  expect(screen.queryByText("旧版迁移提示")).not.toBeInTheDocument();
});

function BookmarkRoute({ onNavigate }: { onNavigate: (destination: string, options?: { replace?: boolean }) => void }) {
  const [path, setPath] = useState(window.location.pathname);
  return <AppRoutes path={path} user={{ id: 1, display_name: "测试账号", employee_no: "E1", permissions: [] }}
    capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.view_monthly_attendance": true } }}
    capabilitiesFailed={false} canReadAudit={false} navigate={(destination, options) => {
      onNavigate(destination, options);
      window.history.replaceState(window.history.state, "", destination);
      setPath(window.location.pathname);
    }} />;
}

it.each([
  ["/attendance/projects/99/month/2026-09?owner=4&tab=history#list", "/attendance?owner=4&tab=history&month=2026-09#list", 4, "2026-09"],
  ["/attendance/projects/99/month/2026-13?owner=4&month=2026-10", "/attendance?owner=4&month=2026-10", 4, "2026-10"],
  ["/attendance/submissions/99?month=2026-10&owner=4", "/attendance?month=2026-10&owner=4", 4, "2026-10"],
  ["/attendance/submissions", "/attendance", 3, "2026-11"],
  ["/attendance/batches/99?month=2026-00", "/attendance", 3, "2026-11"],
  ["/attendance/batches", "/attendance", 3, "2026-11"],
] as const)("opens the authorized month workspace from bookmark %s", async (bookmark, destination, owner, month) => {
  window.history.replaceState(null, "", bookmark);
  const navigate = vi.fn();
  render(<AppProviders><Suspense fallback={null}><BookmarkRoute onNavigate={navigate} /></Suspense></AppProviders>);
  await waitFor(() => expect(api.months).toHaveBeenCalledWith(owner, month, 0, expect.any(AbortSignal)));
  expect(navigate).toHaveBeenCalledWith(destination, { replace: true });
  expect(window.location.pathname).toBe("/attendance");
  expect(api.change).not.toHaveBeenCalled();
  expect(screen.getByLabelText("出勤月份")).toHaveValue(month);
});

it("uses the modern change ID and server action permissions on a detail link", async () => {
  api.change.mockResolvedValue({ id: 7, kind: "MIGRATION", status: "APPLIED", rows: [], missing_records: [] });
  showPage("/attendance/month-changes/7");
  expect(await screen.findByText("历史迁入")).toBeVisible();
  expect(api.change).toHaveBeenCalledWith(7, expect.any(AbortSignal));
  expect(api.owners).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "确认覆盖" })).not.toBeInTheDocument();
});

it("keeps the scope-only account in its permitted view and prevents month detail reads", async () => {
  api.capabilities.mockResolvedValue({ ...caps, can_read: false, can_submit: false, can_manage_scope: true });
  api.scopes.mockResolvedValue({ items: [], total: 0 });
  const view = showPage();
  expect(await screen.findByRole("button", { name: "新增责任范围" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "提报出勤" })).not.toBeInTheDocument();
  expect(api.owners).not.toHaveBeenCalled();
  view.rerender(<AppProviders><AttendanceMonthPage path="/attendance/month-changes/7" navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("对象不存在或当前账号无权访问")).toBeVisible();
  expect(api.change).not.toHaveBeenCalled();
});

it("keeps a linked project filter while choosing between its possible PM months", async () => {
  window.history.replaceState(null, "", "/attendance?month=2026-10&target_type=PROJECT&target_id=12");
  showPage();
  expect(await screen.findByText("请选择归属 PM")).toBeVisible();
  expect(api.months).not.toHaveBeenCalled();
  for (const [id, name] of [[4, "归属 PM 乙"], [3, "归属 PM 甲"]] as const) {
    fireEvent.mouseDown(screen.getByRole("combobox", { name: "归属 PM" }));
    fireEvent.click(await screen.findByText(name, { selector: ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option-content" }));
    await waitFor(() => expect(api.months).toHaveBeenCalledWith(id, "2026-10", 0, expect.any(AbortSignal)));
    const query = new URLSearchParams(window.location.search);
    expect(query.get("target_type")).toBe("PROJECT");
    expect(query.get("target_id")).toBe("12");
  }
});

it("waits for an authorized PM selection when a link names an unavailable PM", async () => {
  window.history.replaceState(null, "", "/attendance?owner=99&month=2026-10");
  showPage();
  expect(await screen.findByText("请选择归属 PM")).toBeVisible();
  expect(screen.getByRole("button", { name: "提报出勤" })).toBeDisabled();
  expect(api.months).not.toHaveBeenCalled();
});

it("revalidates editable months after focus without resetting the selected month", async () => {
  showPage();
  await waitFor(() => expect(screen.getByRole("button", { name: "提报出勤" })).toBeEnabled());
  api.capabilities.mockResolvedValue({ ...caps, selectable_months: ["2026-12"] });
  fireEvent(window, new Event("focus"));
  await waitFor(() => expect(screen.getByRole("button", { name: "提报出勤" })).toBeDisabled());
  expect(screen.getByLabelText("出勤月份")).toHaveValue("2026-11");
});
