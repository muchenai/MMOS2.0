import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { TodoList } from "./TodoList";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { invoiceWorkFixture } from "../../test/invoiceWorkFixture";
import { pendingApproval } from "../../test/pendingInboxFixture";
import { TODO_CHANGED } from "./api";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
// Startup work has dedicated integration coverage in TodoPage.test.tsx.
vi.mock("./ProjectWorkItems", () => ({ ProjectWorkItems: () => null }));
const row = { id: 8, title: "长名称多语种语音项目", type: "PROJECT_QUOTATION", customer_name: "示例客户", initiator_name: "林清", initiator_department_name: "交付一部", round: 2, status: "PENDING", can_review: true, created_at: "2026-10-29T01:00:00Z", handled_at: null };
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.resetAllMocks(); sessionStorage.clear(); window.history.replaceState(null, "", "/todos"); get.mockImplementation(async (path: string) => ok({ count: 21, items: path.endsWith('/pending-inbox') ? [pendingApproval(row)] : [row] })); });

it('opens each personnel inbox item at its own record and refreshes when it is handled', async () => {
  const jobs = [
    { kind: 'PERSONNEL_CONFIRM', title: '人员调配待确认', action: '去确认', path: '/project-people?arrangement_id=8&project_id=7' },
    { kind: 'PERSONNEL_BACKFILL', title: '实际用人待补办', action: '去补办', path: '/project-people?case_id=8&project_id=7' },
    { kind: 'PERSONNEL_RETURN', title: '短期使用已到期待归还', action: '去归还', path: '/project-people?view=requests&arrangement_id=9&project_id=7' },
  ];
  const tasks = jobs.map((job, index) => ({
    key: `${job.kind}:${index === 2 ? 9 : 8}`, kind: job.kind, title: job.title, target_url: job.path,
    project_name: '用人项目', person_name: '调配人员', created_at: row.created_at, approval: null,
  }));
  const items = [pendingApproval(row), ...tasks];
  get.mockImplementation(async (path: string) => ok(path.endsWith('/pending-inbox') ? { count: items.length, items } : { count: 0, items: [] }));
  const navigate = vi.fn();
  render(<TodoList navigate={navigate} />);
  await screen.findByText('人员调配待确认');
  expect(screen.getByText('共 4 项')).toBeVisible();
  for (const job of jobs) {
    const item = within(screen.getByRole('row', { name: new RegExp(job.title) }));
    expect(item.getByText('用人项目')).toBeVisible();
    expect(item.getByText('调配人员')).toBeVisible();
    fireEvent.click(item.getByRole('button', { name: job.action }));
    expect(navigate).toHaveBeenLastCalledWith(job.path);
  }
  items.pop();
  act(() => window.dispatchEvent(new Event(TODO_CHANGED)));
  await waitFor(() => expect(screen.queryByRole('button', { name: '去归还' })).not.toBeInTheDocument());
  expect(screen.getByText('共 3 项')).toBeVisible();
});

it("returns retired management bookmarks and preferences to personal approvals", async () => {
  sessionStorage.setItem("mmos.todo-view.category", "MANAGEMENT");
  window.history.replaceState(null, "", "/todos?todo_category=MANAGEMENT");
  render(<TodoList navigate={vi.fn()} />);
  await screen.findByText(row.title);
  expect(screen.queryByRole("tab", { name: "审批管理" })).not.toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "待我处理" })).toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("project-routing-tasks"))).toBe(false);
});

it("opens an invoice return link ahead of saved categories without stacking other queues", async () => {
  sessionStorage.setItem("mmos.todo-view.category", "NOTIFICATIONS");
  sessionStorage.setItem("mmos.todo-view.scope", "managers");
  window.history.replaceState(null, "", "/todos?todo_category=INVOICE&invoice_todo_search=客户");
  get.mockImplementation(async (path: string) => ok(path.endsWith("capabilities")
    ? { can_view: true, can_supervise: true, can_submit: true }
    : { count: 1, items: [invoiceWorkFixture] }));
  render(<TodoList navigate={vi.fn()} canViewInvoiceTasks canProcessInvoices />);
  expect(await screen.findByRole("table", { name: "待开票申请" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "待开票" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("tab", { name: "待我处理" })).not.toBeInTheDocument();
  expect(screen.queryByText("启动资料待办")).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => String(path).endsWith("/pending-inbox") || String(path).endsWith("/approvals") || String(path).includes("supervision"))).toBe(false);
  fireEvent.click(screen.getByRole("tab", { name: "审批待办" }));
  expect(new URLSearchParams(window.location.search).get("todo_category")).toBeNull();
});

it("combines context and omits redundant pending fields without duplicate row navigation", async () => {
  const navigate = vi.fn(); render(<TodoList navigate={navigate} />);
  await screen.findByText(row.title);
  expect(screen.getByText(row.customer_name)).toBeVisible();
  expect(screen.getByText(row.initiator_department_name)).toBeVisible();
  expect(screen.queryByRole("columnheader", { name: "状态" })).not.toBeInTheDocument();
  expect(screen.queryByRole("columnheader", { name: "处理时间" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "处理" }));
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/todos/8");
});

it("resets pagination and switches time and status columns for handled tasks", async () => {
  render(<TodoList navigate={vi.fn()} />);
  await screen.findByText(row.title);
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/approvals/pending-inbox", expect.objectContaining({ params: { query: { offset: 10, limit: 10 } } })));
  fireEvent.click(screen.getByRole("tab", { name: "我已处理" }));
  await screen.findByRole("columnheader", { name: "处理结果" });
  expect(screen.getByRole("columnheader", { name: "处理时间" })).toBeVisible();
  expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { tab: "HANDLED", offset: 0, limit: 10 } } }));
});

it("falls back from retired notification preferences and deep links to approvals", async () => {
  sessionStorage.setItem("mmos.todo-view.category", "NOTIFICATIONS");
  window.history.replaceState(null, "", "/todos?todo_category=NOTIFICATIONS");
  render(<TodoList navigate={vi.fn()} />);
  await screen.findByText(row.title);
  expect(screen.getByRole("tab", { name: "审批待办" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("tab", { name: "通知" })).not.toBeInTheDocument();
});

it("removes loaded task names immediately when permission refresh is denied", async () => {
  render(<TodoList navigate={vi.fn()} />);
  await screen.findByText(row.title);
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByText(row.title)).not.toBeInTheDocument());
  expect(screen.getByRole("tab", { name: "待我处理" })).toBeVisible();
  expect(post).not.toHaveBeenCalled();
});

it("shows category count distribution and personnel scheduling summary details", async () => {
  const personnelItem = {
    key: "PERSONNEL_BACKFILL:8",
    kind: "PERSONNEL_BACKFILL",
    title: "实际用人待补办",
    target_url: "/project-people?case_id=8&project_id=7",
    project_name: "用人项目",
    person_name: "调配人员",
    period_summary: "2026-11-16 至 2026-11-18",
    hours_summary: "12.00 小时",
    reason_label: "无安排实际用人，待发起补办",
    created_at: row.created_at,
    approval: null,
  };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/count-summary")) {
      return ok({
        count: 5,
        approval: 3,
        operating: 1,
        project_work: 1,
        signing: 0,
        personnel_confirm: 1,
        personnel_backfill: 1,
        personnel_return: 0,
        personnel_coordination: 0,
      });
    }
    if (path.endsWith("/pending-inbox")) {
      return ok({ count: 1, items: [personnelItem] });
    }
    return ok({ count: 0, items: [] });
  });
  render(<TodoList navigate={vi.fn()} />);
  expect(await screen.findByText("实际用人待补办")).toBeVisible();
  expect(screen.getByText("无安排实际用人，待发起补办")).toBeVisible();
  expect(screen.getByText("2026-11-16 至 2026-11-18")).toBeVisible();
  expect(screen.getByText("12.00 小时")).toBeVisible();
  expect(await screen.findByText(/当前待办共 5 项/)).toBeVisible();
  expect(screen.getByRole("button", { name: "审批待办 3" })).toBeVisible();
  expect(screen.getByRole("button", { name: "项目事项 1" })).toBeVisible();
  expect(screen.getByText(/含人员调配：待确认 1 · 待补办 1 · 待归还 0/)).toBeVisible();
});

it("keeps the top todo distribution bar visible when switching to the INVOICE tab", async () => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/count-summary")) {
      return ok({ count: 4, approval: 2, operating: 1, project_work: 1, signing: 0, personnel_confirm: 0, personnel_backfill: 0, personnel_return: 0, personnel_coordination: 0 });
    }
    if (path.endsWith("/pending-inbox")) return ok({ count: 1, items: [pendingApproval(row)] });
    return ok({ count: 1, items: [invoiceWorkFixture] });
  });
  render(<TodoList navigate={vi.fn()} canViewInvoiceTasks canSearchInvoiceTasks />);
  expect(await screen.findByText(/当前待办共 4 项/)).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "待开票" }));
  expect(await screen.findByRole("table", { name: "待开票申请" })).toBeVisible();
  expect(screen.getByText(/当前待办共 4 项/)).toBeVisible();
});

it("renders quotation todos in pending inbox and navigates to quotation page", async () => {
  const quotationItem = {
    key: "PROJECT_QUOTATION:42",
    kind: "PROJECT_QUOTATION",
    title: "试标通过待报价项目",
    target_url: "/quotations/42",
    project_name: "PRJ-042 · 示例客户",
    person_name: "林清",
    period_summary: "",
    hours_summary: "",
    reason_label: "试标通过待报价",
    created_at: row.created_at,
    approval: null,
  };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/count-summary")) {
      return ok({
        count: 2,
        approval: 2,
        operating: 0,
        project_work: 0,
        signing: 0,
        quotation: 1,
        personnel_confirm: 0,
        personnel_backfill: 0,
        personnel_return: 0,
        personnel_coordination: 0,
      });
    }
    if (path.endsWith("/pending-inbox")) {
      return ok({ count: 2, items: [pendingApproval(row), quotationItem] });
    }
    return ok({ count: 0, items: [] });
  });
  const navigate = vi.fn();
  render(<TodoList navigate={navigate} />);
  expect(await screen.findByText("试标通过待报价项目")).toBeVisible();
  const quoteRow = within(screen.getByRole("row", { name: /试标通过待报价项目/ }));
  expect(quoteRow.getByText("PRJ-042 · 示例客户")).toBeVisible();
  expect(quoteRow.getByText("试标通过待报价")).toBeVisible();
  expect(quoteRow.getByText("林清")).toBeVisible();
  expect(await screen.findByText(/含待报价 1/)).toBeVisible();
  fireEvent.click(quoteRow.getByRole("button", { name: "去报价" }));
  expect(navigate).toHaveBeenLastCalledWith("/quotations/42");
});

it("honors explicit ?todo_category=OPERATING over persisted managers scope and cleans invoice URL params on tab switch", async () => {
  window.history.replaceState(null, "", "/todos");
  get.mockImplementation(async (path: string) => ok(
    path.endsWith("capabilities")
      ? { can_view: true, can_supervise: true, can_submit: true }
      : path.endsWith("/operations/managers")
        ? { items: [{ pm_id: 3, pm_name: "张经理" }] }
        : path.endsWith("/operations/issues")
          ? { count: 0, items: [] }
          : { count: 1, items: [invoiceWorkFixture] },
  ));
  const first = render(
    <PilotNavigationProvider userId={1} path="/todos">
      <TodoList navigate={vi.fn()} canViewInvoiceTasks canSearchInvoiceTasks canProcessInvoices />
    </PilotNavigationProvider>,
  );
  fireEvent.click(await screen.findByRole("radio", { name: "项目经理督办" }));
  await screen.findByRole("tab", { name: "业务待办" });
  first.unmount();

  // Explicit OPERATING category link must not be swallowed by saved managers scope.
  window.history.replaceState(null, "", "/todos?todo_category=OPERATING");
  const second = render(
    <PilotNavigationProvider userId={1} path="/todos">
      <TodoList navigate={vi.fn()} canViewInvoiceTasks canSearchInvoiceTasks canProcessInvoices />
    </PilotNavigationProvider>,
  );
  expect(await screen.findByRole("tab", { name: "经营核对" })).toHaveAttribute("aria-selected", "true");
  fireEvent.click(screen.getByRole("tab", { name: "待开票" }));
  await screen.findByRole("table", { name: "待开票申请" });
  const searchBox = screen.getByRole("searchbox", { name: "搜索待开票" });
  fireEvent.change(searchBox, { target: { value: "客户" } });
  fireEvent.keyDown(searchBox, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("invoice_todo_search")).toBe("客户"));

  // Leaving INVOICE clears orphaned invoice params from URL while retaining persisted state.
  fireEvent.click(screen.getByRole("tab", { name: "审批待办" }));
  expect(new URLSearchParams(window.location.search).get("invoice_todo_search")).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: "待开票" }));
  expect(await screen.findByRole("searchbox", { name: "搜索待开票" })).toHaveValue("客户");
  second.unmount();
});

it("displays REJECTED and CANCELED/CANCELLED handled todos in Chinese instead of unknown status", async () => {
  const handledRows = [
    { ...row, id: 10, title: "合同续签审批-驳回", status: "REJECTED", handled_at: "2026-10-30T01:00:00Z" },
    { ...row, id: 11, title: "合同续签审批-取消", status: "CANCELED", handled_at: "2026-10-30T02:00:00Z" },
    { ...row, id: 12, title: "合同续签审批-重启", status: "CANCELLED", handled_at: "2026-10-30T03:00:00Z" },
  ];
  get.mockImplementation(async (path: string) => ok(path.endsWith("/pending-inbox")
    ? { count: 0, items: [] }
    : { count: handledRows.length, items: handledRows }));
  render(<TodoList navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("tab", { name: "我已处理" }));
  expect(await screen.findByText("已驳回")).toBeVisible();
  expect(screen.getAllByText("已取消")).toHaveLength(2);
  expect(screen.queryByText("未知状态")).not.toBeInTheDocument();
});

it("includes invoice count in the top distribution bar and supports approval search & type filter", async () => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/count-summary")) {
      return ok({
        count: 9,
        approval: 3,
        operating: 0,
        project_work: 2,
        signing: 0,
        invoice: 4,
        personnel_confirm: 0,
        personnel_backfill: 0,
        personnel_return: 0,
        personnel_coordination: 0,
      });
    }
    if (path.endsWith("/pending-inbox")) return ok({ count: 1, items: [pendingApproval(row)] });
    return ok({ count: 0, items: [] });
  });
  render(<TodoList navigate={vi.fn()} canViewInvoiceTasks canSearchInvoiceTasks />);
  expect(await screen.findByText(/当前待办共 9 项/)).toBeVisible();
  expect(screen.getByRole("button", { name: "待开票 4" })).toBeVisible();
  const searchBox = screen.getByRole("searchbox", { name: "搜索审批待办" });
  fireEvent.change(searchBox, { target: { value: "  语音项目  " } });
  fireEvent.keyDown(searchBox, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/approvals/pending-inbox", expect.objectContaining({
    params: { query: { offset: 0, limit: 10, search: "语音项目" } },
  })));
});

it.each([
  ["OPERATING", "当前账号无法查看经营核对。请核对经营周报查看及填报/批注权限。"],
  ["SIGNING", "当前账号无法查看签单待办。请核对项目签单管理权限。"],
] as const)("shows an explicit permission notice and cleans URL when unauthorized user visits ?todo_category=%s", async (category, message) => {
  window.history.replaceState(null, "", `/todos?todo_category=${category}`);
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("capabilities")) return ok({ can_view: false, can_submit: false, can_comment: false, can_supervise: false, is_finance: true });
    if (path.endsWith("/pending-inbox")) return ok({ count: 1, items: [pendingApproval(row)] });
    return ok({ count: 0, items: [] });
  });
  render(<TodoList navigate={vi.fn()} canManageSigning={false} />);
  expect(await screen.findByText(message)).toBeVisible();
  expect(screen.getByRole("tab", { name: "审批待办" })).toHaveAttribute("aria-selected", "true");
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("todo_category")).toBeNull());
});


it("shows the frozen handler in team history and opens a completed work item read-only", async () => {
  get.mockImplementation(async (_path:string, opts:{params?:{query?:{tab?:string}}})=>ok(
    opts?.params?.query?.tab === "TEAM_HANDLED" ? {count:2,items:[
      {...row,status:"DONE",round:0,initiator_name:"",
        type:"PROJECT_SIGNING",work_item_id:39,current_node_name:"签单",work_source:"project-signing:385",
        decision_reason:"PROJECT_TERMINAL",
        handled_by_name:"王五",handled_channel:"CLI",handled_at:row.created_at,can_review:false},
      {...row,id:20,type:"TRIAL_FAILURE_CONFIRM",title:"外因确认测试",status:"APPROVE",
        handled_by_name:"赵六",handled_channel:"WEB",handled_at:row.created_at,can_review:false},
    ]} :
    { count:0, items:[], approval:0 }
  ));
  const navigate=vi.fn();
  render(<AppProviders><TodoList navigate={navigate}/></AppProviders>);
  fireEvent.click(screen.getByRole("tab",{name:"团队已处理"}));
  expect(await screen.findByText("王五")).toBeVisible();
  expect(screen.getByText("系统自动发起")).toBeVisible();
  expect(screen.getByText("已通过")).toBeVisible();
  expect(screen.queryByText("未知状态")).not.toBeInTheDocument();
  expect(screen.queryByText("姓名未维护")).not.toBeInTheDocument();
  fireEvent.click(screen.getAllByRole("button",{name:"查看"})[0]);
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(row.title)).toBeInTheDocument();
  expect(within(dialog).getByText("项目签单")).toBeInTheDocument();
  expect(within(dialog).getByText("项目已终止")).toBeInTheDocument();
  expect(within(dialog).queryByText("project-signing:385")).not.toBeInTheDocument();
  expect(within(dialog).queryByText("PROJECT_TERMINAL")).not.toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
  expect(screen.queryByRole("button",{name:"通过"})).not.toBeInTheDocument();
});


it("removes external confirmation from pending tasks while retaining historical records", async () => {
  const trial = { ...row, type: "TRIAL_FAILURE_CONFIRM", title: "旧试标", status: "CANCELLED", can_review: false };
  get.mockImplementation(async (_path: string, opts: { params?: { query?: { tab?: string } } }) =>
    ok(opts?.params?.query?.tab === "INITIATED"
      ? { count: 1, items: [trial] }
      : { count: 0, items: [], approval: 0 }));
  render(<TodoList navigate={vi.fn()} />);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选审批事项类型" }));
  await screen.findByText("立项审核");
  expect(screen.queryByText(/外因确认/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "我发起的" }));
  expect(await screen.findByText("旧试标")).toBeVisible();
  expect(screen.getByText("外因确认（历史）")).toBeVisible();
  expect(screen.queryByRole("button", { name: "确认外因" })).not.toBeInTheDocument();
});
