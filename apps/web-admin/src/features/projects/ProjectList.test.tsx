import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { createAccountPageStore } from "../../shared/navigation/pageStateStore";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectList } from "./ProjectList";
import { projectFixture } from "../../test/fixtures";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

beforeEach(() => { get.mockReset(); localStorage.clear(); sessionStorage.clear(); });

it("keeps permitted master list actions visible with the project search", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  const navigate = vi.fn();
  render(<ProjectList manageAll navigate={navigate} userId={7} />);
  await screen.findByText("暂无项目");
  expect(screen.queryByRole("heading", { name: "项目主库" })).not.toBeInTheDocument();
  expect(screen.getByRole("searchbox", { name: "搜索项目" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "历史项目导入" })).not.toBeInTheDocument();
  expect(get.mock.calls.map(([path]) => path)).not.toContain("/api/v1/annotation-projects/historical-project-import/capabilities");
  fireEvent.click(screen.getByRole("button", { name: "创建项目" }));
  expect(navigate).toHaveBeenLastCalledWith("/projects/new");
});

it.each([
  ["WAITING_START", "待启动"],
  ["STAGE_DELIVERED", "阶段交付"],
  ["FINAL_DELIVERED", "最终交付"],
])("filters the revision7 %s state through the server", async (status, label) => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  expect(screen.getByRole("dialog", { name: "筛选项目" })).toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目状态" }));
  fireEvent.click(screen.getAllByText(label).find((item) => item.classList.contains("ant-select-item-option-content"))!);
  fireEvent.click(screen.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ status }) } }),
  ));
});

it("keeps legacy project statuses out of the master filter", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目状态" }));
  expect(screen.getAllByText("试标中").some(item => item.classList.contains("ant-select-item-option-content"))).toBe(true);
  expect(document.querySelectorAll(".ant-select-dropdown .ant-select-item-option")).toHaveLength(11);
  for (const label of ["外因待确认", "待试标", "试标成功", "试标失败", "已立项", "验收中", "结算中", "业务交付完成", "已作废", "已取消"])
    expect(screen.queryByText(label, { selector: ".ant-select-item-option-content" })).not.toBeInTheDocument();
});

it("discards the retired review filter and keeps other saved project statuses", async () => {
  createAccountPageStore("7").write("projects.list", { filters: { status: ["TRIAL_FAILURE_REVIEW", "ENDED"] } });
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<PilotNavigationProvider path="/projects" userId={7}>
    <ProjectList manageAll navigate={vi.fn()} userId={7} />
  </PilotNavigationProvider>);
  await screen.findByText("没有符合条件的项目");
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ status: "ENDED" }) } }));
});

it("opens only verified project groups from the master list", async () => {
  get.mockResolvedValue({ data: { count: 2, items: [
    { ...projectFixture, project_id: 1, project_code: "GROUP-1", project_name: "已建群项目", project_group_state: "SUCCEEDED", project_group_chat_id: "oc_verified" },
    { ...projectFixture, project_id: 2, project_code: "GROUP-2", project_name: "待核实项目", project_group_state: "UNKNOWN", project_group_chat_id: "oc_unverified" },
  ] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  const row = await screen.findByRole("row", { name: /GROUP-1/ });
  expect(within(row).getByRole("link", { name: "打开项目群" })).toHaveAttribute("href", "https://applink.feishu.cn/client/chat/open?openChatId=oc_verified");
  expect(within(screen.getByRole("row", { name: /GROUP-2/ })).queryByRole("link", { name: "打开项目群" })).not.toBeInTheDocument();
});

it("keeps completed trial and quotation green after a project starts operating", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{
    project_id: 8, project_code: "PRJ-008", project_name: "进行中的项目", status: "OPERATING",
    stage_history: [
      { history_id: 1, from_status: "TRIAL", to_status: "QUOTING" },
      { history_id: 2, from_status: "QUOTING", to_status: "ESTABLISHED" },
      { history_id: 3, from_status: "ESTABLISHED", to_status: "OPERATING" },
    ],
  }] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("进行中的项目");
  const row = screen.getByRole("row", { name: /PRJ-008/ });
  expect(within(row).getByRole("link", { name: "试标：已完成" })).toBeInTheDocument();
  expect(within(row).getByRole("link", { name: "报价：已完成" })).toBeInTheDocument();
  expect(within(row).getByRole("link", { name: "执行：进行中" })).toBeInTheDocument();
  expect(within(row).getByRole("link", { name: "验收：未开始或暂无完成记录" })).toBeInTheDocument();
});

it("shows the requested project master columns, current phase and sticky identifiers", async () => {
  get.mockResolvedValue({
    data: {
      count: 2,
      items: [
        {
          ...projectFixture, can_view_trial: true,
          project_id: 1,
          project_code: "PRJ-001-0123456789",
          project_name: "语音项目",
          customer_name: "客户甲",
          pm_name: "张三",
          business_type: "标注",
          status: "TRIAL",
          quotation_summary: { pricing_method: "计件", unit_price: "0.0004", quote_id: 3, quote_round: 2, latest_quote_status: "SUCCEEDED", has_newer_quote: false },
          confidentiality_level: "内部",
          risk_level: "高",
          started_on: "2026-09-01",
          ended_on: null,
        },
        {
          ...projectFixture, can_view_trial: true,
          project_id: 2,
          project_code: "PRJ-002",
          project_name: "文本项目",
          project_type: "SUBPROJECT",
          customer_name: "客户乙",
          pm_name: "李四",
          business_type: "审核",
          status: "QUOTING",
          quotation_summary: { pricing_method: null, unit_price: null, quote_id: null, quote_round: null, latest_quote_status: null, has_newer_quote: false },
          confidentiality_level: "公开",
          risk_level: null,
          started_on: null,
          ended_on: null,
        },
      ],
    },
    response: new Response(),
  });

  const navigate = vi.fn();
  render(<ProjectList manageAll navigate={navigate} userId={7} />);
  await screen.findByText("语音项目");

  expect(screen.getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
    "项目编号", "项目名称", "是否子项目", "计价方式", "价格", "PM", "任务类型", "项目状态", "签单情况", "密级",
    "风险等级", "起始日期", "结束日期", "项目阶段", "验收进度", "开票进度", "回款进度", "逾期未收（元）", "项目群",
  ]);
  expect(screen.getByRole("columnheader", { name: "项目编号" })).toHaveClass("ant-table-cell-fix-start");
  expect(screen.getByRole("columnheader", { name: "项目名称" })).toHaveClass("ant-table-cell-fix-start");

  const trialRow = screen.getByRole("row", { name: /PRJ-001/ });
  expect(within(trialRow).getByText("PRJ-001-0123456789").closest("td")).toHaveStyle({ whiteSpace: "nowrap" });
  expect(within(trialRow).getByText("否")).toHaveClass("ant-tag-default");
  expect(within(trialRow).getByText("客户甲")).toBeVisible();
  fireEvent.click(within(trialRow).getByText("2026-09-01"));
  expect(navigate).toHaveBeenCalledTimes(1);
  expect(navigate).toHaveBeenLastCalledWith("/projects/1");
  navigate.mockClear();
  expect(within(trialRow).getByText("高")).toBeInTheDocument();
  expect(within(trialRow).getByText("计件")).toBeInTheDocument();
  expect(within(trialRow).getByText("0.0004")).toBeInTheDocument();
  const trialLink = within(trialRow).getByRole("link", { name: "试标：进行中" });
  expect(trialLink).toHaveAttribute("href", "/trials/1");
  expect(within(trialRow).getAllByRole("link")).toHaveLength(7);
  fireEvent.click(trialLink);
  expect(navigate).toHaveBeenCalledTimes(1);
  expect(navigate).toHaveBeenLastCalledWith("/trials/1");
  fireEvent.click(within(trialRow).getByRole("link", { name: /验收/ }));
  expect(navigate).toHaveBeenLastCalledWith("/projects/1/acceptances");
  expect(within(trialRow).getByText("2026-09-01")).toBeInTheDocument();
  const quotingRow = screen.getByRole("row", { name: /PRJ-002/ });
  expect(within(quotingRow).getByText("是")).toHaveClass("ant-tag-purple");
  expect(within(quotingRow).getByRole("link", { name: "报价：进行中" })).toHaveAttribute("href", "/quotations/2");
  expect(within(quotingRow).getAllByText("未报价")).toHaveLength(2);
  expect(within(quotingRow).getAllByText("—").length).toBeGreaterThan(0);
});

it("applies a status filter to the server result and clears all conditions", async () => {
  get.mockImplementation(async (url: string, options?: { params?: { query?: { status?: string } } }) => {
    if (url.includes("filter-options")) return { data: { count: 0, items: [] }, response: new Response() };
    const filtered = options?.params?.query?.status === "TRIAL";
    return { data: { count: filtered ? 1 : 2, items: filtered ? [{ project_id: 1, project_code: "P-1", project_name: "试标项目", status: "TRIAL" }] : [
      { project_id: 1, project_code: "P-1", project_name: "试标项目", status: "TRIAL" },
      { project_id: 2, project_code: "P-2", project_name: "报价项目", status: "QUOTING" },
    ] }, response: new Response() };
  });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("报价项目");
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目状态" }));
  fireEvent.click(screen.getAllByText("试标中").find((item) => item.classList.contains("ant-select-item-option-content"))!);
  fireEvent.click(screen.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(screen.queryByText("报价项目")).not.toBeInTheDocument());
  expect(screen.getByText(/共 1 个项目/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "清除筛选" }));
  await screen.findByText("报价项目");
});

it("serializes multiple values for one project filter as a repeated array", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目状态" }));
  fireEvent.click(screen.getAllByText("试标中").find((item) => item.classList.contains("ant-select-item-option-content"))!);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目状态" }));
  fireEvent.click(screen.getAllByText("报价中").find((item) => item.classList.contains("ant-select-item-option-content"))!);
  fireEvent.click(screen.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ statuses: ["TRIAL", "QUOTING"] }) } }),
  ));
});

it("applies column visibility only on save and restores it for the same browser user", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  const page = render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  fireEvent.click(screen.getByRole("button", { name: "列配置" }));
  expect(screen.queryByRole("checkbox", { name: "客户" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "风险等级" }));
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(screen.getByRole("columnheader", { name: "风险等级" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "列配置" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "风险等级" }));
  fireEvent.click(screen.getByRole("button", { name: "应用配置" }));
  expect(screen.queryByRole("columnheader", { name: "风险等级" })).not.toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "项目阶段" })).toBeInTheDocument();
  page.unmount();
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  expect(screen.queryByRole("columnheader", { name: "风险等级" })).not.toBeInTheDocument();
}, 30000);

it("allows hiding the default phase column, remembers it and restores defaults", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  const page = render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  expect(screen.getByRole("columnheader", { name: "项目阶段" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "列配置" }));
  const phase = screen.getByRole("checkbox", { name: "项目阶段" });
  expect(phase).toBeChecked();
  expect(phase).toBeEnabled();
  expect(screen.getByRole("checkbox", { name: "项目编号" })).toBeDisabled();
  expect(screen.getByRole("checkbox", { name: "项目名称" })).toBeDisabled();
  fireEvent.click(phase);
  fireEvent.click(screen.getByRole("button", { name: "应用配置" }));
  expect(screen.queryByRole("columnheader", { name: "项目阶段" })).not.toBeInTheDocument();
  page.unmount();
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  expect(screen.queryByRole("columnheader", { name: "项目阶段" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "列配置" }));
  expect(screen.getByRole("checkbox", { name: "项目阶段" })).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "恢复默认" }));
  expect(screen.getByRole("checkbox", { name: "项目阶段" })).toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "应用配置" }));
  expect(screen.getByRole("columnheader", { name: "项目阶段" })).toBeInTheDocument();
});

it("sends combined acceptance and overdue filters and clears them", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll canViewFinance navigate={vi.fn()} userId={8} />);
  await screen.findByText("暂无项目");
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "有待处理验收" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "存在逾期回款" }));
  fireEvent.click(screen.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    expect.stringContaining("/projects"),
    expect.objectContaining({ params: { query: expect.objectContaining({ pending_acceptance: true, overdue_only: true }) }, signal: expect.any(AbortSignal) }),
  ));
  fireEvent.click(screen.getByRole("button", { name: "清除筛选" }));
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  expect(screen.getByRole("checkbox", { name: "有待处理验收" })).not.toBeChecked();
  expect(screen.getByRole("checkbox", { name: "存在逾期回款" })).not.toBeChecked();
});

it("keeps draft filters local until apply and resets them inside the dialog", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  await screen.findByRole("dialog", { name: "筛选项目" });
  const callsBefore = get.mock.calls.length;
  fireEvent.click(screen.getByRole("checkbox", { name: "有待处理验收" }));
  expect(get.mock.calls.length).toBe(callsBefore);
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  expect(screen.getByRole("checkbox", { name: "有待处理验收" })).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "应用筛选" }));
  expect(get.mock.calls.length).toBeGreaterThan(callsBefore);
});

it("restores the submitted search after returning from detail", async () => {
  const keyword = "QA项目维护401adbc616";
  const navigate = vi.fn();
  get.mockResolvedValue({ data: { count: 1, items: [{ ...projectFixture, project_id: 12, project_name: keyword }] }, response: new Response() });
  const list = <PilotNavigationProvider path="/projects"><ProjectList manageAll userId={7} navigate={navigate} /></PilotNavigationProvider>;
  const view = render(list);

  const input = screen.getByRole("searchbox", { name: "搜索项目" });
  fireEvent.change(input, { target: { value: keyword } });
  fireEvent.keyDown(input, { key: "Enter", keyCode: 13 });
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ search: keyword }) } })));
  fireEvent.click(await screen.findByRole("button", { name: "QA项目维护401adbc616" }));
  expect(navigate).toHaveBeenLastCalledWith("/projects/12");
  view.rerender(<PilotNavigationProvider path="/projects/12"><div /></PilotNavigationProvider>);
  get.mockClear();
  view.rerender(list);
  expect(screen.getByRole("searchbox", { name: "搜索项目" })).toHaveValue(keyword);

  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ search: keyword }) } })));
});

it("searches and combines two status options before applying", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  const input = screen.getByRole("combobox", { name: "项目状态" });
  fireEvent.mouseDown(input);
  for (const label of ["试标中", "已暂停"]) {
    fireEvent.change(input, { target: { value: label } });
    fireEvent.click(screen.getAllByText(label).find(item => item.classList.contains("ant-select-item-option-content"))!);
  }
  fireEvent.click(screen.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ statuses: ["TRIAL", "PAUSED"], offset: 0 }) } })));
});

it.each([
  ["SUBPROJECT", "是（子项目）"],
  ["ORDINARY", "否（主项目）"],
])("filters by is-subproject (%s) through the server and clears the selection", async (projectType, label) => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "是否子项目" }));
  fireEvent.click(screen.getAllByText(label).find((item) => item.classList.contains("ant-select-item-option-content"))!);
  fireEvent.click(screen.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ project_type: projectType, offset: 0 }) } }),
  ));
  fireEvent.click(screen.getByRole("button", { name: "清除筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ project_type: undefined, offset: 0 }) } }),
  ));
});

it("allows hiding and restoring the is_subproject column in column preferences", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ProjectList manageAll navigate={vi.fn()} userId={7} />);
  await screen.findByText("暂无项目");
  expect(screen.getByRole("columnheader", { name: "是否子项目" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "列配置" }));
  const checkbox = screen.getByRole("checkbox", { name: "是否子项目" });
  expect(checkbox).toBeChecked();
  expect(checkbox).toBeEnabled();
  fireEvent.click(checkbox);
  fireEvent.click(screen.getByRole("button", { name: "应用配置" }));
  expect(screen.queryByRole("columnheader", { name: "是否子项目" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "列配置" }));
  fireEvent.click(screen.getByRole("button", { name: "恢复默认" }));
  fireEvent.click(screen.getByRole("button", { name: "应用配置" }));
  expect(screen.getByRole("columnheader", { name: "是否子项目" })).toBeInTheDocument();
});

it("persists modal filters, search and pagination across remount and resets everything on clear", async () => {
  get.mockResolvedValue({ data: { count: 45, items: [projectFixture] }, response: new Response() });
  const renderList = () => (
    <PilotNavigationProvider path="/projects" userId={7}>
      <ProjectList manageAll navigate={vi.fn()} userId={7} />
    </PilotNavigationProvider>
  );
  const view = render(renderList());
  await screen.findByText(projectFixture.project_name);

  fireEvent.click(screen.getByRole("button", { name: "筛选" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "有待处理验收" }));
  fireEvent.click(screen.getByRole("button", { name: "应用筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ pending_acceptance: true, offset: 0 }) } }),
  ));

  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ pending_acceptance: true, offset: 20 }) } }),
  ));

  view.unmount();
  get.mockClear();
  const remounted = render(renderList());
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ pending_acceptance: true, offset: 20 }) } }),
  ));
  expect(screen.getByRole("button", { name: "筛选" })).toHaveTextContent("筛选（1）");

  fireEvent.click(screen.getByRole("button", { name: "清除筛选" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ pending_acceptance: undefined, search: "", offset: 0 }) } }),
  ));
  remounted.unmount();
  get.mockClear();
  render(renderList());
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ pending_acceptance: undefined, search: "", offset: 0 }) } }),
  ));
});
