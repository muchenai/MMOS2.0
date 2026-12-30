import { useState } from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import { projectFixture } from "../../test/fixtures";
import { AcceptancePage, AcceptanceTable } from "./AcceptancePage";
import { AcceptanceReview } from "./AcceptanceReview";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import type { Acceptance } from "./api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: vi.fn() } }));
const name = "超长验收项目".repeat(25) + "完整末尾";
const batch: Acceptance = { can_correct_tax: false, acceptance_id: 5, project_id: 12, project_name: name, project_code: "P12", workflow_version: 1, version: 3, title: "待验收批次", delivery_scope: "受保护交付资料", amount: "120.00", status: "SUBMITTED", sequence: 1, submission_number: 1, material_url: "", evidence_url: "", can_return: true, can_edit: true, revisions: [],
  flow_revision: 1, project_status: "ACCEPTING", is_final: false, confirmed_on: null,
  recorded_by_id: 1, recorded_by_name: "测试人员", evidence_file_name: "", acceptance_file_name: "",
  created_at: "2026-11-06T00:00:00Z", updated_at: "2026-11-06T00:00:00Z",
  can_submit: false, can_review: false, can_approve: false, can_customer_return: false,
  can_view_history: true, can_confirm: false, can_void: false, acceptance_url: "", billing_error_code: "",
  can_retry_billing: false, can_withdraw: false, quantity_description: "", remarks: "",
  invoice_status: "NOT_APPLICABLE", receipt_status: "NOT_APPLICABLE",
};
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/acceptances") ? { count: 45, items: [batch], summary: {} } : { count: 1, items: [{ project_id: 12, project_code: "P12", project_name: "筛选项目" }] })));
});
afterEach(() => vi.unstubAllGlobals());

it("opens acceptance creation at the end of the search row", async () => {
  render(<AppProviders><AcceptancePage canCreate navigate={vi.fn()} /></AppProviders>);
  const create = await screen.findByRole("button", { name: "发起验收" });
  expect(screen.queryByRole("heading", { name: "验收管理" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "待安排开票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "PMO 开票申请" })).not.toBeInTheDocument();
  const searchRow = screen.getByRole("search");
  expect(screen.getByRole("tablist").closest(".acceptance-status-tabs")).not.toBeNull();
  expect(within(searchRow).getByRole("searchbox")).toBeVisible();
  expect(within(searchRow).getByRole("combobox", { name: "验收状态" })).toBeVisible();
  expect(searchRow.lastElementChild).toBe(create);
  fireEvent.click(create);
  const picker = within(await screen.findByRole("dialog"));
  expect(picker.getByText("选择验收项目")).toBeInTheDocument();
  expect(picker.getByRole("combobox", { name: "项目" })).toBeEnabled();
});

it("pins the project header and its data cells on the acceptance list", async () => {
  render(<AppProviders><AcceptancePage canCreate={false} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("columnheader", { name: "项目" })).toHaveClass("ant-table-cell-fix-start");
  expect(screen.getByRole("button", { name }).closest("td")).toHaveClass("ant-table-cell-fix-start");
  expect(screen.getByRole("columnheader", { name: "操作" })).toHaveClass("ant-table-cell-fix-end");
});

it.each([false, true])("shows each batch's original quantity between period and amount (projectScoped=%s)", projectScoped => {
  const rows: Acceptance[] = [
    { ...batch, workflow_version: 2, quantity_description: "1200.5" },
    { ...batch, acceptance_id: 6, workflow_version: 2, quantity_description: "800" },
    { ...batch, acceptance_id: 7 },
    { ...batch, acceptance_id: 8, workflow_version: 2, quantity_description: "100 条" },
  ];
  render(<AcceptanceTable items={rows} projectScoped={projectScoped} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  const columns = screen.getAllByRole("columnheader").map(header => header.textContent);
  const index = columns.indexOf("验收数据量");
  expect(columns.slice(index - 1, index + 2)).toEqual(["周期", "验收数据量", "申报金额（元）"]);
  expect(screen.getAllByRole("row").slice(1).map(row => within(row).getAllByRole("cell")[index].textContent))
    .toEqual(["1200.5", "800", "—", "100 条"]);
});

it("keeps inline approval off read-only, submitted-by-self, already approved and unassigned rows", () => {
  const pending = { ...batch, workflow_version: 2, can_edit: false, can_review: true, review_todo_id: 73 };
  const rows: Acceptance[] = [
    { ...batch, acceptance_id: 1 },
    { ...pending, acceptance_id: 2, can_review: false, can_return: false, review_todo_id: null },
    { ...pending, acceptance_id: 3, status: "ACCEPTED", can_review: false, review_todo_id: null },
    { ...pending, acceptance_id: 4, can_approve: true, review_todo_id: null },
    pending,
  ];
  render(<AcceptanceTable items={rows} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  expect(screen.getAllByRole("button", { name: "查看详情" })).toHaveLength(rows.length);
  expect(screen.queryByRole("button", { name: "通过" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "审核验收" })).toBeVisible();
});

it("clears the approval and prompts a refresh when review permission is revoked at submit", async () => {
  const row = { ...batch, workflow_version: 2, can_edit: false, can_review: true, can_approve: true, review_todo_id: 73 };
  get.mockResolvedValue(ok({ count: 1, items: [row] }));
  post.mockResolvedValueOnce({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  const capabilities = { ...EMPTY_CAPABILITIES, operations: { "annotation.approve_acceptance": true } };
  render(<AppProviders><AcceptancePage canCreate={false} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "通过" }));
  fireEvent.click(screen.getByRole("button", { name: "通过验收" }));
  await screen.findByText("审核权限已变更，请刷新后重新核对");
  expect(post).toHaveBeenCalledOnce();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.queryByText("待验收批次")).not.toBeInTheDocument();
});

it("does not expose submitted snapshots or inline approval from stale row flags after permission loss", () => {
  const row = { ...batch, workflow_version: 2, can_edit: false, can_approve: true, review_todo_id: 73, submitted_values: { quantity_description: "1200.5" } };
  render(<AcceptanceTable items={[row]} capabilities={EMPTY_CAPABILITIES} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "通过" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  expect(screen.queryByRole("region", { name: "提交时" })).not.toBeInTheDocument();
  expect(screen.queryByText("1200.5")).not.toBeInTheDocument();
});

it("uses the shared acceptance status wording in the list and status filter", async () => {
  const rows = [
    { ...batch, acceptance_id: 6, workflow_version: 2, status: "NEEDS_CHANGES" },
    { ...batch, acceptance_id: 7, workflow_version: 2, status: "ACCEPTED" },
  ] as Acceptance[];
  render(<AcceptanceTable items={rows} navigate={vi.fn()} onSelect={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} projectScoped />);
  // 与详情页 EnumTag 同一份文案：NEEDS_CHANGES=待修改、ACCEPTED=已通过。
  expect(screen.getByText("待修改")).toBeInTheDocument();
  expect(screen.getByText("已通过")).toBeInTheDocument();
  expect(screen.queryByText("已退回")).not.toBeInTheDocument();
  expect(screen.queryByText("已生效")).not.toBeInTheDocument();
});

it("copies the full project name directly without triggering either navigation", async () => {
  const navigate = vi.fn(); const select = vi.fn(); const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
  render(<AcceptanceTable items={[batch]} navigate={navigate} onSelect={select} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "复制项目名称" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith(name));
  expect(select).not.toHaveBeenCalled(); expect(navigate).not.toHaveBeenCalled();
});

it.each([false, true])("preserves independent project and detail entry behavior (legacy=%s)", legacy => {
  const navigate = vi.fn(); const select = vi.fn();
  render(<AcceptanceTable items={[batch]} navigate={navigate} onSelect={legacy ? select : undefined} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name }));
  if (legacy) expect(select).toHaveBeenCalledExactlyOnceWith(5);
  else expect(navigate).toHaveBeenCalledExactlyOnceWith("/projects/12");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  select.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  if (legacy) expect(select).toHaveBeenCalledExactlyOnceWith(5);
  else expect(screen.getByRole("dialog")).toHaveTextContent("受保护交付资料");
});

it("opens the row with Enter and ignores selected text", () => {
  const select = vi.fn();
  render(<AcceptanceTable items={[batch]} navigate={vi.fn()} onSelect={select} onChanged={vi.fn()} onDenied={vi.fn()} />);
  const row = screen.getByText("待验收批次").closest("tr")!;
  fireEvent.keyDown(row, { key: "Enter" });
  expect(select).toHaveBeenCalledExactlyOnceWith(5);
  select.mockClear();
  const selection = window.getSelection()!; const range = document.createRange();
  range.selectNodeContents(screen.getByText("待验收批次")); selection.addRange(range);
  fireEvent.click(row); expect(select).not.toHaveBeenCalled(); selection.removeAllRanges();
});

function ReturnHarness() {
  const [away, setAway] = useState(false);
  return <PilotNavigationProvider path={away ? "/projects/12" : "/acceptances"}>
    <button onClick={() => setAway(value => !value)}>{away ? "返回验收列表" : "离开列表"}</button>
    {!away && <AcceptancePage canCreate={false} navigate={() => setAway(true)} />}
  </PilotNavigationProvider>;
}
it("restores search, status and page after the list really unmounts", async () => {
  render(<ReturnHarness />);
  await screen.findByText("待验收批次");
  const search = screen.getByPlaceholderText("搜索验收编号、项目、客户、PM");
  fireEvent.change(search, { target: { value: "批次" } }); fireEvent.keyDown(search, { key: "Enter" });
  expect(screen.queryByRole("combobox", { name: "项目" })).not.toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "验收状态" }));
  fireEvent.click(await screen.findByText("待修改", { selector: ".ant-select-item-option-content" }));
    fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("/acceptances"), expect.objectContaining({ params: { query: { search: "批次", status: "NEEDS_CHANGES", stage: "ALL", offset: 20, limit: 20 } } })));
  fireEvent.click(screen.getByText("离开列表")); expect(screen.queryByText("待验收批次")).not.toBeInTheDocument();
  get.mockClear(); fireEvent.click(screen.getByText("返回验收列表"));
  await screen.findByText("待验收批次");
  expect(screen.getByPlaceholderText("搜索验收编号、项目、客户、PM")).toHaveValue("批次");
  expect(screen.getByRole("combobox", { name: "验收状态" }).closest(".ant-select")).toHaveTextContent("待修改");
  expect(screen.getByTitle("2")).toHaveClass("ant-pagination-item-active");
  expect(get).toHaveBeenCalledWith(expect.stringContaining("/acceptances"), expect.objectContaining({ params: { query: { search: "批次", status: "NEEDS_CHANGES", stage: "ALL", offset: 20, limit: 20 } } }));
});

it.each(["查看详情", "编辑批次"])("clears %s and list data on permission refresh denial without retry loops", async action => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/acceptances") ? { count: 45, items: [{ ...batch, workflow_version: 2, status: "DRAFT", can_edit: true }], summary: {} } : { count: 1, items: [{ project_id: 12, project_code: "P12", project_name: "筛选项目" }] })));
  render(<AcceptancePage canCreate={false} capabilities={{ permissions_mode: "GRANULAR", operations: { "annotation.edit_acceptance": true } } as never} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: action }));
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText("当前无权访问或记录不存在，已清除页面资料。");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.queryByText("待验收批次")).not.toBeInTheDocument();
  const count = get.mock.calls.length;
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(get).toHaveBeenCalledTimes(count);
});

it("counts acceptance review reasons in Unicode code points", () => {
  render(<AcceptanceReview submitReview={async () => undefined} batch={{ ...batch, workflow_version: 2, can_review: true }} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  const reason = screen.getByLabelText("审核意见");
  fireEvent.change(reason, { target: { value: "中😀e\u0301" } });
  expect(screen.getByText("4 / 1000")).toBeInTheDocument();
  fireEvent.change(reason, { target: { value: "😀".repeat(1001) } });
  expect(reason).toHaveValue("😀".repeat(1000));
});

it("closes create-only overlays and removes their private inputs after a denied save", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/project-options")
    ? { count: 1, items: [{ id: 12, label: "创建项目" }] }
    : path.endsWith("/projects") ? { count: 0, items: [] }
    : { project_id: 12, commercial_workflow_version: 1, can_create_acceptance: true })));
  post.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  render(<AcceptancePage canView={false} canCreate capabilities={{ permissions_mode: "GRANULAR", operations: { "annotation.create_acceptance": true } } as never} navigate={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "发起验收" }));
  const chooser = screen.getByRole("dialog");
  fireEvent.mouseDown(within(chooser).getByRole("combobox", { name: "项目" }));
  fireEvent.click(await screen.findByText("创建项目"));
  await screen.findByLabelText("验收类型");
  fireEvent.mouseDown(screen.getByLabelText("验收类型"));
  fireEvent.click(await screen.findByText("阶段验收"));
  fireEvent.change(screen.getByLabelText("备注（选填）"), { target: { value: "私有批次资料" } });
  fireEvent.change(screen.getByLabelText("验收金额"), { target: { value: "120" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.queryByDisplayValue("私有批次资料")).not.toBeInTheDocument();
});

it.each([1, 2])("uses the full editor for workflow %s from acceptance management", async workflow => {
  const caps = { ...EMPTY_CAPABILITIES, operations: { "annotation.create_acceptance": true, "annotation.submit_acceptance": true } };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/projects/{project_id}")
    ? { ...projectFixture, project_id: 7, project_name: "统一验收项目", commercial_workflow_version: workflow, can_create_acceptance: true }
    : path.endsWith("/project-options") ? { count: 1, items: [{ id: 7, label: "P7 · 统一验收项目" }] }
    : { count: 0, items: [] }));
  render(<AppProviders><AcceptancePage capabilities={caps} canCreate canView={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "发起验收" }));
  fireEvent.mouseDown(within(await screen.findByRole("dialog")).getByRole("combobox", { name: "项目" }));
  fireEvent.click(await screen.findByText("P7 · 统一验收项目"));
  await screen.findByLabelText("验收类型");
  expect(screen.getAllByRole("dialog")).toHaveLength(1);
  const form = within(screen.getAllByRole("dialog").at(-1)!);
  expect(form.getByLabelText("验收类型")).toBeInTheDocument();
  expect(form.getByLabelText("验收数据量")).toBeInTheDocument();
  expect(form.getByText("验收依据截图")).toBeInTheDocument();
  expect(form.getByRole("button", { name: "保存草稿" })).toBeInTheDocument();
  expect(form.getByRole("button", { name: "提交验收" })).toBeInTheDocument();
  expect(form.queryByLabelText("批次名称")).not.toBeInTheDocument();
});

it("exposes tax details and tax correction inside the detail modal in GRANULAR mode", async () => {
  const granularBatch: Acceptance = {
    ...batch,
    workflow_version: 2,
    status: "ACCEPTED",
    tax_basis: "INCLUSIVE",
    tax_amount: "6.79",
    period_start: "2026-11-02",
    period_end: "2026-11-05",
    submitted_values: {
      quantity_description: "1200.5", amount: "120.00",
      period_start: "2026-11-01", period_end: "2026-11-05", tax_basis: "INCLUSIVE", tax_amount: "5.00",
    },
    net_amount: "113.21",
    tax_confirmed_at: "2026-11-06T00:00:00Z",
    can_correct_tax: true,
  };
  get.mockImplementation((path: string) =>
    Promise.resolve(ok(path.endsWith("/acceptances") ? { count: 1, items: [granularBatch], summary: {} } : { count: 0, items: [] })),
  );
  render(
    <AppProviders>
      <AcceptancePage
        canCreate={false}
        capabilities={{ ...EMPTY_CAPABILITIES, permissions_mode: "GRANULAR", operations: { "annotation.view_acceptance_history": true } }}
        navigate={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const modal = screen.getByRole("dialog");
  expect(within(modal).getByText("原单是否含税")).toBeInTheDocument();
  expect(within(modal).getByText("含税")).toBeInTheDocument();
  expect(within(modal).getByText("6.79")).toBeInTheDocument();
  expect(within(modal).getByText("2026-11-02 至 2026-11-05")).toBeInTheDocument();
  const submitted = within(modal).getByRole("region", { name: "提交时" });
  expect(submitted).toHaveTextContent("2026-11-01 至 2026-11-05");
  expect(submitted).toHaveTextContent("1200.5");
  expect(submitted).toHaveTextContent("原单含税，税额 5.00 元");
  expect(within(modal).getByText("113.21")).toBeInTheDocument();
  expect(within(modal).getByRole("button", { name: "更正验收税额" })).toBeInTheDocument();
  expect(within(modal).queryByText("— 至 —")).not.toBeInTheDocument();
});

it("uses the selected project's delegation for acceptance creation and submission", async () => {
  const caps = { ...EMPTY_CAPABILITIES, can_initiate_member_acceptance: true, operations: { "annotation.view_project": true } };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/projects/{project_id}")
    ? { ...projectFixture, project_id: 7, project_name: "授权项目", can_create_acceptance: true, member_actions: ["acceptance"] }
    : path.endsWith("/project-options") ? { count: 1, items: [{ id: 7, label: "P7 · 授权项目" }] }
    : { count: 0, items: [] }));
  render(<AppProviders><AcceptancePage capabilities={caps} canCreate canView={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "发起验收" }));
  fireEvent.mouseDown(within(await screen.findByRole("dialog")).getByRole("combobox", { name: "项目" }));
  fireEvent.click(await screen.findByText("P7 · 授权项目"));
  expect(await screen.findByRole("button", { name: "提交验收" })).toBeInTheDocument();
});

it("shows a modal with reselect action when the selected project cannot create an acceptance", async () => {
  const caps = { ...EMPTY_CAPABILITIES, operations: { "annotation.create_acceptance": true } };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/projects/{project_id}")
    ? { ...projectFixture, project_id: 7, project_name: "不可验收项目", can_create_acceptance: false }
    : path.endsWith("/project-options") ? { count: 1, items: [{ id: 7, label: "P7 · 不可验收项目" }] }
    : { count: 0, items: [] }));
  render(<AppProviders><AcceptancePage capabilities={caps} canCreate canView={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "发起验收" }));
  fireEvent.mouseDown(within(await screen.findByRole("dialog")).getByRole("combobox", { name: "项目" }));
  fireEvent.click(await screen.findByText("P7 · 不可验收项目"));
  const modal = within(await screen.findByRole("dialog"));
  expect(modal.getByText("该项目当前不可发起验收，请重新选择项目。")).toBeInTheDocument();
  fireEvent.click(modal.getByRole("button", { name: "重新选择项目" }));
  expect(await screen.findByText("选择验收项目")).toBeInTheDocument();
});

it("blocks exclusive acceptance tax exceeding the acceptance amount", async () => {
  const caps = { ...EMPTY_CAPABILITIES, operations: { "annotation.create_acceptance": true, "annotation.submit_acceptance": true } };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/projects/{project_id}")
    ? { ...projectFixture, project_id: 7, project_name: "税额校验项目", commercial_workflow_version: 2, can_create_acceptance: true }
    : path.endsWith("/project-options") ? { count: 1, items: [{ id: 7, label: "P7 · 税额校验项目" }] }
    : { count: 0, items: [] }));
  render(<AppProviders><AcceptancePage capabilities={caps} canCreate canView={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "发起验收" }));
  fireEvent.mouseDown(within(await screen.findByRole("dialog")).getByRole("combobox", { name: "项目" }));
  fireEvent.click(await screen.findByText("P7 · 税额校验项目"));
  await screen.findByLabelText("验收金额");
  fireEvent.mouseDown(screen.getByLabelText("验收类型"));
  fireEvent.click(await screen.findByText("阶段验收"));
  fireEvent.change(screen.getByLabelText("验收金额"), { target: { value: "100" } });
  fireEvent.mouseDown(screen.getByLabelText("原单是否含税"));
  fireEvent.click(await screen.findByText("原单不含税"));
  fireEvent.change(await screen.findByLabelText("本批实际税额"), { target: { value: "100.01" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  expect(await screen.findByText("本批实际税额不能超过原单验收金额")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("aligns draft 查看详情 button flush left with 编辑批次 and 提交验收 and displays closed project status cleanly (R28-02)", () => {
  const draftClosed: Acceptance = {
    ...batch,
    acceptance_id: 9,
    workflow_version: 2,
    status: "DRAFT",
    project_status: "CLOSED",
    can_edit: true,
    can_submit: true,
  };
  render(
    <AcceptanceTable
      items={[draftClosed]}
      navigate={vi.fn()}
      onSelect={vi.fn()}
      onChanged={vi.fn()}
      onDenied={vi.fn()}
    />,
  );
  expect(screen.getByText("项目结束")).toBeVisible();
  const viewBtn = screen.getByRole("button", { name: "查看详情" });
  expect(viewBtn).toHaveStyle({ paddingInline: "0px" });
  expect(screen.getByRole("button", { name: "编辑批次" })).toBeVisible();
  expect(screen.getByRole("button", { name: "提交验收" })).toBeVisible();
});

it("formats declared amounts with thousand separators, prevents invoice status wrapping, and unifies action link styling (UI-C06)", () => {
  const rows: Acceptance[] = [
    {
      ...batch,
      acceptance_id: 21,
      workflow_version: 2,
      amount: "8000.00",
      status: "DRAFT",
      invoice_status: "NOT_APPLICABLE",
      can_edit: true,
      can_submit: true,
      can_withdraw: false,
    },
    {
      ...batch,
      acceptance_id: 22,
      workflow_version: 2,
      amount: "17280.00",
      status: "SUBMITTED",
      invoice_status: "PENDING",
      can_edit: false,
      can_submit: false,
      can_withdraw: true,
    },
  ];
  const { container } = render(
    <AppProviders>
      <AcceptanceTable
        items={rows}
        navigate={vi.fn()}
        onSelect={vi.fn()}
        onChanged={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  expect(screen.getByText("8,000.00")).toBeVisible();
  expect(screen.getByText("17,280.00")).toBeVisible();
  expect(screen.queryByText("8000.00")).not.toBeInTheDocument();
  expect(screen.queryByText("17280.00")).not.toBeInTheDocument();

  const invoiceStatus = screen.getByText("未产生开票申请");
  expect(invoiceStatus).toHaveStyle({ whiteSpace: "nowrap" });
  const cols = Array.from(container.querySelectorAll("colgroup col"));
  expect(cols.some(col => (col as HTMLElement).style.width === "144px")).toBe(true);

  const actionContainers = container.querySelectorAll(".acceptance-row-actions");
  expect(actionContainers).toHaveLength(2);
  for (const box of actionContainers) {
    expect(box).not.toHaveClass("ant-space-vertical");
  }
  for (const button of [
    ...screen.getAllByRole("button", { name: "查看详情" }),
    screen.getByRole("button", { name: "编辑批次" }),
    screen.getByRole("button", { name: "提交验收" }),
    screen.getByRole("button", { name: "撤回验收" }),
  ]) {
    expect(button).toHaveClass("ant-btn-link");
    expect(button).toHaveStyle({ paddingInline: "0px" });
  }
});

it("previews the actual closing projects, validates each row and reports partial approval", async () => {
  const first = { ...batch, workflow_version: 2, flow_revision: 7, can_edit: false, can_review: true,
    can_approve: true, review_todo_id: 73, project_name: "项目甲", tax_basis: "INCLUSIVE", tax_amount: "2.50",
    period_start: "2026-12-01", period_end: "2026-12-05", quantity_description: "1200.5" };
  const second = { ...first, project_name: "项目乙", project_id: 13, acceptance_id: 6, review_todo_id: 74, is_final: true };
  const self = { ...first, project_name: "项目丙", acceptance_id: 7, can_approve: false, review_todo_id: null };
  get.mockResolvedValue(ok({ count: 3, items: [first, second, self] }));
  post.mockResolvedValueOnce(ok({
    projects_to_close: [{ project_id: 13, project_name: "项目乙" }],
    items: [5, 6].map(acceptance_id => ({ acceptance_id, status: "READY", message: "可审核" })),
  })).mockResolvedValueOnce(ok({
    success_count: 1, failure_count: 1, closed_projects: [],
    items: [{ acceptance_id: 5, status: "APPROVED", message: "已通过" },
      { acceptance_id: 6, status: "ALREADY_HANDLED", message: "已由他人处理" }],
  }));
  render(<AppProviders><AcceptancePage canCreate={false} navigate={vi.fn()} /></AppProviders>);
  const approve = await screen.findByRole("button", { name: "批量通过" });
  expect(approve).toBeDisabled();
  expect(screen.getByLabelText("选择项目丙第1批")).toBeDisabled();
  fireEvent.click(screen.getByLabelText("选择项目甲第1批"));
  fireEvent.click(screen.getByLabelText("选择项目乙第1批"));
  fireEvent.click(approve);
  const modal = within(await screen.findByRole("dialog"));
  await modal.findByText(/将结束 1 个项目.*项目乙/);
  expect(post).toHaveBeenCalledWith(expect.stringMatching(/batch-approve\/preview$/), expect.objectContaining({
    body: { items: [{ acceptance_id: 5, task_id: 73, version: 3 }, { acceptance_id: 6, task_id: 74, version: 3 }] },
  }));
  const tax = modal.getAllByLabelText("本批实际税额")[1];
  fireEvent.change(tax, { target: { value: "120" } });
  fireEvent.click(modal.getByText("确认通过（2）"));
  await modal.findByText(/须大于等于零且小于/);
  expect(post).toHaveBeenCalledOnce();
  fireEvent.change(tax, { target: { value: "3.60" } });
  fireEvent.change(modal.getAllByLabelText("审核意见")[0], { target: { value: "已核对" } });
  fireEvent.click(modal.getAllByText("复制到全部")[0]);
  fireEvent.click(modal.getByText("确认通过（2）"));
  await screen.findByText(/通过 1 条，异常 1 条/, { selector: ".ant-modal-confirm-title" });
  expect(screen.getByText(/项目乙.*已由他人处理/)).toBeInTheDocument();
  expect(post.mock.calls[1][1].body.items).toEqual([
    expect.objectContaining({ acceptance_id: 5, tax_amount: "2.50", reason: "已核对" }),
    expect.objectContaining({ acceptance_id: 6, tax_amount: "3.60", reason: "已核对" }),
  ]);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
});
