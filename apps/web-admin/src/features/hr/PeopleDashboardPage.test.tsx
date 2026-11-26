import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { peopleDashboardApi } from "./peopleDashboardApi";
import { PeopleDashboardPage } from "./PeopleDashboardPage";

const chart = vi.hoisted(() => ({ select: undefined as undefined | ((name: string, index: number, series?: string) => void) }));
vi.mock("../operations/OperatingChart", () => ({
  OperatingChart: ({ title, onSelect }: { title: string; onSelect?: (name: string, index: number, series?: string) => void }) => {
    if (title === "入离职趋势") chart.select = onSelect;
    return <div role="img" aria-label={title} />;
  },
}));
vi.mock("./peopleDashboardApi", () => ({
  peopleDashboardApi: {
    read: vi.fn(),
    details: vi.fn(),
  },
}));

const summary = {
  period: { date_from: "2026-11-01", date_to: "2026-11-25", available_until: "2026-11-25", timezone: "Asia/Shanghai" },
  computed_at: "2026-11-25T10:00:00+08:00",
  data_state: "INCOMPLETE",
  source_status: "NEEDS_CONFIRMATION",
  source_fields: { hire_date: "hr.Person.hire_date" },
  source_field_status: { hire_date: "NEEDS_CONFIRMATION" },
  cards: {
    active: { people_count: 148, event_count: 0 },
    hire: { people_count: 22, event_count: 23 },
    leave: { people_count: 7, event_count: 7 },
  },
  dimension: "department",
  structure: [
    { key: "department:1", label: "研发", people_count: 100, ratio: 0.8, state: "VALID" },
    { key: "department:2", label: "测试", people_count: 20, ratio: 0.16, state: "VALID" },
    { key: "unfilled", label: "未填写部门", people_count: 5, ratio: 0.04, state: "UNFILLED" },
  ],
  trend: [
    { period_start: "2026-11-01", period_end: "2026-11-01", hire_people: 1, leave_people: 0 },
    { period_start: "2026-11-02", period_end: "2026-11-02", hire_people: 0, leave_people: 1 },
  ],
  issues: [{ code: "hire_date_missing", count: 2, message: "部分人员缺少可核实的入职日期" }],
};

const details = {
  count: 1,
  people_count: 1,
  data_state: "INCOMPLETE",
  issues: summary.issues,
  items: [{
    person_id: 2, employee_no: "E2", name: "李四", event_type: "LEAVE", business_date: "2026-11-20", period: "2026-11",
    on_duty_days: 20, department_id: 1, department_name: "研发", position_id: 2, position_name: "工程师",
    employment_type: "FULL_TIME", source_type: "RESIGNATION", source_id: 12, source_version: 1, validity: "VALID",
  }],
};

beforeEach(() => {
  vi.mocked(peopleDashboardApi.read).mockReset().mockResolvedValue(summary as never);
  vi.mocked(peopleDashboardApi.details).mockReset().mockResolvedValue(details as never);
  chart.select = undefined;
});

const mount = () => render(<AppProviders><PeopleDashboardPage /></AppProviders>);

it("shows the period, headline cards and a folded data notice without loading details", async () => {
  mount();
  const active = await screen.findByRole("region", { name: "在职人数" });
  expect(within(active).getByText("148")).toBeVisible();
  expect(within(active).getByText("统计时点 2026-11-25")).toBeVisible();
  expect(within(screen.getByRole("region", { name: "当期入职" })).getByText("人次 23")).toBeVisible();
  expect(screen.getByRole("textbox", { name: "开始日期" })).toHaveValue("2026-11-01");
  expect(screen.getByRole("textbox", { name: "结束日期" })).toHaveValue("2026-11-25");
  expect(peopleDashboardApi.read).toHaveBeenCalledWith(expect.objectContaining({ preset: "month", granularity: "day", dimension: "department" }), expect.anything());
  expect(screen.getByText("数据有 2 项待核实，相关记录未计入有效统计")).toBeVisible();
  expect(screen.queryByText(/部分人员缺少可核实的入职日期/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  expect(screen.getByText("部分人员缺少可核实的入职日期（涉及 2 条记录）")).toBeVisible();
  expect(peopleDashboardApi.details).not.toHaveBeenCalled();
});

it("opens a card's details in a drawer with Chinese event and source labels", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: /查看离职明细/ }));
  const drawer = await screen.findByRole("dialog");
  expect(within(drawer).getByText("离职明细")).toBeVisible();
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenCalledWith(expect.objectContaining({ event_type: "leave", offset: 0, limit: 20 }), expect.anything()));
  expect(await within(drawer).findByText("李四")).toBeVisible();
  const row = within(drawer).getByRole("row", { name: /李四/ });
  expect(within(drawer).getByRole("columnheader", { name: "离职日期" })).toBeInTheDocument();
  expect(within(row).getByText("离职办理")).toBeVisible();
  expect(within(row).queryByText("RESIGNATION")).not.toBeInTheDocument();
  expect(within(drawer).getByText("共 1 条 · 1 人")).toBeVisible();
});

it("drills a trend point into that period's leave details", async () => {
  mount();
  await screen.findByRole("region", { name: "入离职趋势" });
  chart.select?.("11-02", 1, "离职");
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenCalledWith(expect.objectContaining({
    event_type: "leave", preset: "custom", date_from: "2026-11-02", date_to: "2026-11-02",
  }), expect.anything()));
  expect(within(await screen.findByRole("dialog")).getByText("2026-11-02")).toBeVisible();
});

it("keeps unverified groups out of the ranked structure and lists every group on demand", async () => {
  mount();
  const legend = await screen.findByRole("list", { name: "部门占比明细" });
  expect(within(legend).getByText("研发")).toBeVisible();
  expect(within(legend).getByText("待核实/未填写")).toBeVisible();
  expect(within(legend).queryByText("未填写部门")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /查看全部 3 项/ }));
  const dialog = await screen.findByRole("dialog");
  const row = within(dialog).getByRole("row", { name: /未填写部门/ });
  expect(within(row).getByText("未填写")).toBeInTheDocument();
  expect(within(row).getByText("5")).toBeInTheDocument();
});

it("keeps the dashboard on screen while a new structure dimension loads", async () => {
  let resolve!: (value: unknown) => void;
  mount();
  await screen.findByRole("region", { name: "在职人数" });
  vi.mocked(peopleDashboardApi.read).mockImplementationOnce(() => new Promise(done => { resolve = done; }) as never);
  fireEvent.click(screen.getByText("岗位"));
  await waitFor(() => expect(peopleDashboardApi.read).toHaveBeenLastCalledWith(expect.objectContaining({ dimension: "position" }), expect.anything()));
  // The previous result stays in place; only the structure area reports that it is refreshing.
  expect(within(screen.getByRole("region", { name: "在职人数" })).getByText("148")).toBeVisible();
  expect(screen.getByRole("region", { name: "入离职趋势" })).toBeInTheDocument();
  const structure = screen.getByRole("region", { name: "人员结构" });
  expect(structure).toHaveAttribute("aria-busy", "true");
  expect(within(structure).getByRole("heading", { name: "部门占比" })).toBeInTheDocument();
  resolve({ ...summary, dimension: "position", structure: [{ key: "position:1", label: "工程师", people_count: 120, ratio: 1, state: "VALID" }] });
  expect(await within(structure).findByRole("heading", { name: "岗位占比" })).toBeInTheDocument();
  expect(structure).toHaveAttribute("aria-busy", "false");
  expect(within(screen.getByRole("list", { name: "岗位占比明细" })).getByText("工程师")).toBeVisible();
});

it("drops the cached dashboard when permissions change", async () => {
  mount();
  await screen.findByRole("region", { name: "在职人数" });
  vi.mocked(peopleDashboardApi.read).mockImplementationOnce(() => new Promise(() => undefined) as never);
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  await waitFor(() => expect(screen.queryByRole("region", { name: "在职人数" })).not.toBeInTheDocument());
});

it("switches the structure dimension and custom dates through the dashboard query", async () => {
  mount();
  await screen.findByRole("region", { name: "人员结构" });
  fireEvent.click(screen.getByText("岗位"));
  await waitFor(() => expect(peopleDashboardApi.read).toHaveBeenLastCalledWith(expect.objectContaining({ dimension: "position" }), expect.anything()));
  const start = screen.getByRole("textbox", { name: "开始日期" });
  // A real click focuses the input; jsdom's mouseDown does not, so focus it explicitly.
  act(() => start.focus());
  fireEvent.mouseDown(start);
  fireEvent.change(start, { target: { value: "2026-10-01" } });
  fireEvent.keyDown(start, { key: "Enter" });
  await waitFor(() => expect(peopleDashboardApi.read).toHaveBeenLastCalledWith(expect.objectContaining({
    preset: "custom", date_from: "2026-10-01", date_to: "2026-11-25", granularity: "week",
  }), expect.anything()));
});
