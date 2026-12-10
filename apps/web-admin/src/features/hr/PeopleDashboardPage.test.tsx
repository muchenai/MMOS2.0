import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { peopleDashboardApi } from "./peopleDashboardApi";
import { PeopleDashboardPage } from "./PeopleDashboardPage";
import { hireColor, unverifiedColor } from "./peopleDashboardPresentation";

type Select = (name: string, index: number, series?: string) => void;
const chart = vi.hoisted(() => ({ select: {} as Record<string, Select | undefined>, option: {} as Record<string, unknown> }));
vi.mock("../operations/OperatingChart", () => ({
  OperatingChart: ({ title, option, onSelect }: { title: string; option: unknown; onSelect?: Select }) => {
    chart.select[title] = onSelect;
    chart.option[title] = option;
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
  source_field_status: { hire_date: "NEEDS_CONFIRMATION", training_day_one: "VERIFIED", employment_type: "VERIFIED" },
  cards: {
    active: { people_count: 148, event_count: 0 },
    hire: { people_count: 22, event_count: 23 },
    leave: { people_count: 7, event_count: 7 },
  },
  dimension: "department",
  structure: [
    { key: "department:1", label: "研发", people_count: 100, ratio: 0.8, state: "VALID" },
    { key: "department:2", label: "测试", people_count: 20, ratio: 0.16, state: "VALID" },
    { key: "department:unfilled", label: "未填写", people_count: 5, ratio: 0.04, state: "UNFILLED" },
  ],
  trend: [
    { period_start: "2026-11-01", period_end: "2026-11-01", hire_people: 1, leave_people: 0 },
    { period_start: "2026-11-02", period_end: "2026-11-02", hire_people: 0, leave_people: 1 },
  ],
  issues: [{
    code: "hire_date_missing", count: 2, message: "部分人员缺少可核实的入职日期",
    objects: [{ person_id: 3, employee_no: "E3", name: "王五", source_type: "PERSON", source_id: 3, detail: null }],
  }],
};

const leaveRow = {
  person_id: 2, employee_no: "E2", name: "李四", event_type: "LEAVE", business_date: "2026-11-20", period: "2026-11",
  on_duty_days: 20, person_created_on: "2026-03-02", department_id: 1, department_name: "研发", position_id: 2,
  position_name: "工程师", employment_type: "FULL_TIME", attribution: "ASSIGNMENT", source_type: "RESIGNATION",
  source_id: 12, source_version: 1, validity: "VALID",
};
const details = { count: 1, people_count: 1, data_state: "INCOMPLETE", issues: summary.issues, items: [leaveRow] };

beforeEach(() => {
  vi.mocked(peopleDashboardApi.read).mockReset().mockResolvedValue(summary as never);
  vi.mocked(peopleDashboardApi.details).mockReset().mockResolvedValue(details as never);
  chart.select = {};
  chart.option = {};
});

const mount = () => render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><PeopleDashboardPage /></ConfigProvider></AppProviders>);
const pick = (label: string, value: string) => {
  const input = screen.getByRole("textbox", { name: label });
  // A real click focuses the input; jsdom's mouseDown does not, so focus it explicitly.
  act(() => input.focus());
  fireEvent.mouseDown(input);
  fireEvent.change(input, { target: { value } });
  fireEvent.keyDown(input, { key: "Enter" });
  return input;
};

it("shows the period, headline cards and a folded data notice without loading details", async () => {
  mount();
  const active = await screen.findByRole("region", { name: "在职人数" });
  expect(within(active).getByText("148")).toBeVisible();
  expect(within(active).getByText("统计时点 2026-11-25")).toBeVisible();
  expect(within(screen.getByRole("region", { name: "当期入职" })).getByText("人次 23")).toBeVisible();
  // The picker can fill its input a tick after the cards render on a loaded machine.
  await waitFor(() => expect(screen.getByRole("textbox", { name: "开始日期" })).toHaveValue("2026-11-01"));
  expect(screen.getByRole("textbox", { name: "结束日期" })).toHaveValue("2026-11-25");
  expect(peopleDashboardApi.read).toHaveBeenCalledWith(expect.objectContaining({ preset: "month", granularity: "day", dimension: "department" }), expect.anything());
  expect(screen.getByText("数据有 2 项待核实")).toBeVisible();
  expect(screen.queryByText(/部分人员缺少可核实的入职日期/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  expect(screen.getByText("部分人员缺少可核实的入职日期（涉及 2 条记录）")).toBeVisible();
  expect(peopleDashboardApi.details).not.toHaveBeenCalled();
});

it.each([
  ["hire_date", "入职日期来源待核实，暂不统计入职人数和人次。"],
  ["training_day_one", "培训首日来源待核实，暂不统计入职人数和人次。"],
  ["employment_type", "员工类型按档案现有取值归类，来源尚未与飞书逐值核实。"],
])("explains only the affected source for %s", async (field, expected) => {
  vi.mocked(peopleDashboardApi.read).mockResolvedValue({
    ...summary, source_status: "PARTIAL", issues: [],
    source_field_status: { hire_date: "VERIFIED", training_day_one: "VERIFIED", employment_type: "VERIFIED", [field]: "NEEDS_CONFIRMATION" },
  } as never);
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const notice = screen.getByRole("alert");
  expect(within(notice).getByText("数据有 1 项待核实")).toBeVisible();
  expect(within(notice).getAllByRole("listitem").map(item => item.textContent)).toEqual([expected]);
});

it("shows the record issue and retains verified hires for a partial result", async () => {
  vi.mocked(peopleDashboardApi.read).mockResolvedValue({
    ...summary, source_status: "PARTIAL",
    source_field_status: { ...summary.source_field_status, hire_date: "VERIFIED" },
  } as never);
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const notice = screen.getByRole("alert");
  expect(within(notice).getByText("数据有 1 项待核实")).toBeVisible();
  expect(within(notice).getByText("部分人员缺少可核实的入职日期（涉及 2 条记录）")).toBeVisible();
  expect(notice).not.toHaveTextContent(/来源待核实|未计入有效统计|不计入有效入职|暂不统计入职/);
  expect(within(screen.getByRole("region", { name: "当期入职" })).getByText("22")).toBeVisible();
});

it("names the people behind a notice and says how many are not listed", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const objects = screen.getByRole("list", { name: "部分人员缺少可核实的入职日期（涉及 2 条记录）涉及记录" });
  expect(within(objects).getByText("E3 王五")).toBeVisible();
  expect(within(objects).getByText("另有 1 条未列出")).toBeVisible();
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

it("lists the period, type and person master creation date of each detail row", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: /查看离职明细/ }));
  const drawer = await screen.findByRole("dialog");
  const row = await within(drawer).findByRole("row", { name: /李四/ });
  for (const title of ["类型", "周期", "人员主库新增日期"]) {
    expect(within(drawer).getByRole("columnheader", { name: title })).toBeInTheDocument();
  }
  expect(within(row).getByText("离职")).toBeVisible();
  expect(within(row).getByText("2026-11")).toBeVisible();
  expect(within(row).getByText("2026-03-02")).toBeVisible();
});

it("marks unknown on-duty days, unattributed history and scheduled resignations for checking", async () => {
  vi.mocked(peopleDashboardApi.details).mockResolvedValue({
    ...details, count: 2, people_count: 2,
    items: [
      {
        ...leaveRow, person_id: 5, employee_no: "E5", name: "王五", on_duty_days: null, person_created_on: null,
        department_id: null, department_name: null, position_id: null, position_name: null, attribution: "MISSING",
        source_type: "RESIGNATION_SCHEDULED", source_id: 21, validity: "HISTORY_UNVERIFIED",
      },
      {
        ...leaveRow, person_id: 6, employee_no: "E6", name: "赵六", source_id: 22,
        department_id: null, department_name: null, position_id: 7, position_name: null,
      },
    ],
  } as never);
  mount();
  fireEvent.click(await screen.findByRole("button", { name: /查看离职明细/ }));
  const drawer = await screen.findByRole("dialog");
  const pending = await within(drawer).findByRole("row", { name: /王五/ });
  expect(within(pending).getByText("待核实")).toBeVisible();
  // No person master creation date is shown as a dash, not as a date.
  expect(within(pending).getByText("—")).toBeInTheDocument();
  // Department, position and the validity tag all say the history needs checking.
  expect(within(pending).getAllByText("历史待核实")).toHaveLength(3);
  expect(within(pending).getByText("已批离职（待生效）")).toBeVisible();
  const partial = within(drawer).getByRole("row", { name: /赵六/ });
  expect(within(partial).getByText("未填写")).toBeVisible();
  expect(within(partial).getByText("历史待核实")).toBeVisible();
});

it("moves the dashboard to a clicked trend point and drills into that period's leave details", async () => {
  mount();
  await screen.findByRole("region", { name: "入离职趋势" });
  act(() => chart.select["入离职趋势"]?.("11-02", 1, "离职"));
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenCalledWith(expect.objectContaining({
    event_type: "leave", preset: "custom", date_from: "2026-11-02", date_to: "2026-11-02",
  }), expect.anything()));
  // The cards and structure are read again for the clicked period, not only the drawer.
  await waitFor(() => expect(peopleDashboardApi.read).toHaveBeenLastCalledWith(expect.objectContaining({
    preset: "custom", date_from: "2026-11-02", date_to: "2026-11-02", granularity: "day",
  }), expect.anything()));
  expect(within(await screen.findByRole("dialog")).getByText("2026-11-02")).toBeVisible();
});

it("reports a reversed date range instead of querying or collapsing it", async () => {
  mount();
  await screen.findByRole("region", { name: "在职人数" });
  const calls = vi.mocked(peopleDashboardApi.read).mock.calls.length;
  const end = pick("结束日期", "2026-10-15");
  expect(await screen.findByText("结束日期不能早于开始日期")).toBeVisible();
  expect(end).toHaveValue("2026-10-15");
  expect(screen.getByRole("textbox", { name: "开始日期" })).toHaveValue("2026-11-01");
  expect(peopleDashboardApi.read).toHaveBeenCalledTimes(calls);
  // Fixing the other end makes the range valid again and only then queries it.
  pick("开始日期", "2026-10-01");
  await waitFor(() => expect(peopleDashboardApi.read).toHaveBeenLastCalledWith(expect.objectContaining({
    preset: "custom", date_from: "2026-10-01", date_to: "2026-10-15",
  }), expect.anything()));
  expect(screen.queryByText("结束日期不能早于开始日期")).not.toBeInTheDocument();
});

async function selectPreset(label: string) {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "统计期间" }));
  fireEvent.click(await screen.findByText(label, { selector: ".ant-select-item-option-content" }));
}

it("三种图表的提示都脱离裁切容器", async () => {
  mount();
  await screen.findByRole("img", { name: "部门占比" });
  for (const title of ["部门占比", "部门人数对比", "入离职趋势"]) {
    expect(chart.option[title]).toMatchObject({ tooltip: { appendTo: "body", confine: true } });
  }
});

it("慢请求下先预览本年，切全部不猜起点，迟到响应不覆盖当前期间", async () => {
  mount();
  await screen.findByRole("img", { name: "入离职趋势" });
  let finishYear!: () => void;
  let finishAll!: () => void;
  const respond = (from: string) => ({ ...summary, period: { ...summary.period, date_from: from } }) as never;
  vi.mocked(peopleDashboardApi.read)
    .mockImplementationOnce(() => new Promise(done => { finishYear = () => done(respond("2026-01-01")); }))
    .mockImplementationOnce(() => new Promise(done => { finishAll = () => done(respond("2019-03-04")); }));
  const start = screen.getByRole("textbox", { name: "开始日期" });
  await selectPreset("本年");
  await waitFor(() => expect(start).toHaveValue("2026-01-01"));
  expect(screen.getByText(/正在加载…/)).toHaveAttribute("role", "status");
  expect(within(screen.getByRole("region", { name: "入离职趋势" })).getByText(/按日/)).toBeVisible();
  await selectPreset("全部");
  expect(start).toBeDisabled();
  expect(start).toHaveAttribute("placeholder", "计算中…");
  expect(screen.getByRole("textbox", { name: "结束日期" })).toHaveValue("2026-11-25");
  await act(async () => finishAll());
  await act(async () => finishYear());
  expect(start).toBeEnabled();
  await waitFor(() => expect(start).toHaveValue("2019-03-04"));
  expect(screen.queryByText(/正在加载…/)).not.toBeInTheDocument();
});

it("期间刷新失败时日期框回到屏幕上数据对应的区间", async () => {
  mount();
  await screen.findByRole("img", { name: "入离职趋势" });
  vi.mocked(peopleDashboardApi.read).mockRejectedValueOnce(new Error("刷新失败"));
  await selectPreset("本周");
  await screen.findByText("看板刷新失败，显示上次结果");
  expect(screen.getByRole("textbox", { name: "开始日期" })).toHaveValue("2026-11-01");
});

it.each(["员工类型占比", "员工类型人数对比"])("%s 使用相同分类、人数、颜色和下钻键", async title => {
  mount();
  await screen.findByRole("img", { name: "部门占比" });
  vi.mocked(peopleDashboardApi.read).mockResolvedValueOnce({ ...summary, dimension: "employment_type",
    source_field_status: { ...summary.source_field_status, employment_type: "NEEDS_CONFIRMATION" },
    structure: [
      { key: "employment_type:type:FULL_TIME", label: "全职", people_count: 2, ratio: 0.5, state: "HISTORY_UNVERIFIED" },
      { key: "employment_type:unfilled", label: "未填写", people_count: 1, ratio: 0.25, state: "UNFILLED" },
      { key: "employment_type:raw:实习-弃用", label: "实习-弃用", people_count: 1, ratio: 0.25, state: "HISTORY_UNVERIFIED" },
    ] } as never);
  fireEvent.click(screen.getByText("员工类型"));
  await screen.findByRole("img", { name: title });
  expect(screen.getByText("按档案现有取值归类，员工类型来源待核实")).toBeVisible();
  const labels = ["全职", "未填写", "实习-弃用（历史待核实）"];
  const marks = [2, 1, 1].map((value, i) => ({ value, itemStyle: { color: i === 0 ? hireColor : unverifiedColor } }));
  expect(chart.option["员工类型占比"]).toMatchObject({ series: [{ data: marks.map((mark, i) => ({ ...mark, name: labels[i] })) }] });
  expect(chart.option["员工类型人数对比"]).toMatchObject({ xAxis: { data: labels }, series: [{ data: marks }] });
  act(() => chart.select[title]?.("全职", 0));
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenCalledWith(expect.objectContaining({
    dimension: "employment_type", group_key: "employment_type:type:FULL_TIME", event_type: "active",
  }), expect.anything()));
});

it("keeps unverified groups out of the ranked slices and lists every group on demand", async () => {
  mount();
  const legend = await screen.findByRole("list", { name: "部门占比明细" });
  expect(within(legend).getByText("研发")).toBeVisible();
  expect(within(legend).getByText("待核实/未填写")).toBeVisible();
  expect(within(legend).queryByText("未填写")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /查看全部 3 项/ }));
  const dialog = await screen.findByRole("dialog");
  const row = within(dialog).getByRole("row", { name: /未填写/ });
  // The label and the state tag both read 未填写.
  expect(within(row).getAllByText("未填写")).toHaveLength(2);
  expect(within(row).getByText("5")).toBeInTheDocument();
  const footer = dialog.querySelector(".ant-modal-footer") as HTMLElement;
  expect(footer).not.toBeNull();
  const closeButton = within(footer).getByRole("button", { name: /^关\s*闭$/ });
  expect(closeButton).toBeInTheDocument();
  fireEvent.click(closeButton);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("shows every group in the bar chart, pending groups last and in gray", async () => {
  mount();
  const bars = await screen.findByRole("region", { name: "部门人数对比" });
  expect(within(bars).getByText("共 3 类（含 1 类待核实，浅灰） · 单位：人")).toBeVisible();
  const option = chart.option["部门人数对比"] as {
    xAxis: { data: string[] };
    series: { data: { value: number; itemStyle: { color: string } }[] }[];
  };
  expect(option.xAxis.data).toEqual(["研发", "测试", "未填写"]);
  expect(option.series[0].data.map(item => item.value)).toEqual([100, 20, 5]);
  expect(option.series[0].data.map(item => item.itemStyle.color)).toEqual([hireColor, hireColor, unverifiedColor]);
});

it("opens one structure group's active people from the pie, the bars and the full list", async () => {
  mount();
  await screen.findByRole("list", { name: "部门占比明细" });
  // The pending slice folds several groups, so it opens the full list to choose from.
  act(() => chart.select["部门占比"]?.("待核实/未填写", 2));
  const list = await screen.findByRole("dialog");
  fireEvent.click(within(list).getByRole("button", { name: "查看未填写明细" }));
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenLastCalledWith(expect.objectContaining({
    event_type: "active", dimension: "department", group_key: "department:unfilled",
  }), expect.anything()));

  act(() => chart.select["部门占比"]?.("研发", 0));
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenLastCalledWith(expect.objectContaining({
    event_type: "active", group_key: "department:1",
  }), expect.anything()));
  expect(await screen.findByText("部门：研发 · 统计时点 2026-11-25")).toBeVisible();

  act(() => chart.select["部门人数对比"]?.("测试", 1));
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenLastCalledWith(expect.objectContaining({
    event_type: "active", group_key: "department:2",
  }), expect.anything()));
});

it("keeps the department and shows the period for the selected detail type", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: /查看全部 3 项/ }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "查看研发明细" }));
  const drawer = within((await screen.findByText("在职明细")).closest<HTMLElement>('[role="dialog"]')!);
  const asOf = "部门：研发 · 统计时点 2026-11-25";
  const period = "部门：研发 · 2026-11-01 至 2026-11-25";
  expect(drawer.getByText(asOf)).toBeVisible();
  for (const [label, eventType, scope] of [["离职", "leave", period], ["入职", "hire", period], ["在职", "active", asOf]]) {
    fireEvent.click(drawer.getByRole("radio", { name: label }));
    await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenLastCalledWith(expect.objectContaining({
      event_type: eventType, group_key: "department:1", date_from: "2026-11-01", date_to: "2026-11-25",
    }), expect.anything()));
    expect(drawer.getByText(scope)).toBeVisible();
  }
});

it.each(["card", "department"])('opens the displayed %s details while new dates and dimension are pending', async entry => {
  mount();
  await screen.findByRole("heading", { name: "部门占比" });
  let finishRefresh!: () => void;
  vi.mocked(peopleDashboardApi.read).mockImplementation(() => new Promise(resolve => {
    finishRefresh = () => resolve({
      ...summary, dimension: "position", structure: [], period: { ...summary.period, date_to: "2026-11-20" },
    } as never);
  }));
  pick("结束日期", "2026-11-20");
  fireEvent.click(screen.getByText("岗位"));
  await waitFor(() => expect(peopleDashboardApi.read).toHaveBeenLastCalledWith(expect.objectContaining({
    date_to: "2026-11-20", dimension: "position",
  }), expect.anything()));
  const expectedQuery = { preset: "custom", date_from: "2026-11-01", date_to: "2026-11-25", dimension: "department" };
  if (entry === "card") {
    fireEvent.click(screen.getByRole("button", { name: /查看入职明细/ }));
  } else {
    fireEvent.click(screen.getByRole("button", { name: /查看全部 3 项/ }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "查看研发明细" }));
  }
  const filter = entry === "card" ? { event_type: "hire" } : { event_type: "active", group_key: "department:1" };
  const scope = entry === "card" ? "2026-11-01 至 2026-11-25" : "部门：研发 · 统计时点 2026-11-25";
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenLastCalledWith(expect.objectContaining({ ...expectedQuery, ...filter }), expect.anything()));
  const title = entry === "card" ? "入职明细" : "在职明细";
  const drawer = (await screen.findByText(title)).closest<HTMLElement>('[role="dialog"]')!;
  expect(within(drawer).getByText(scope)).toBeVisible();
  await act(async () => finishRefresh());
  expect(screen.getByText(/2026-11-20 · 按岗位统计/)).toBeInTheDocument();
  expect(within(drawer).getByText(scope)).toBeVisible();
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
  pick("开始日期", "2026-10-01");
  await waitFor(() => expect(peopleDashboardApi.read).toHaveBeenLastCalledWith(expect.objectContaining({
    preset: "custom", date_from: "2026-10-01", date_to: "2026-11-25", granularity: "week",
  }), expect.anything()));
});
