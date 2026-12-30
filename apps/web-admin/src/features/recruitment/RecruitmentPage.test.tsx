import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import RecruitmentPage from "./RecruitmentPage";
const { detail, options, review, assign, reassign, list, retry } = vi.hoisted(() => ({ detail: vi.fn(), options: vi.fn(), review: vi.fn(), assign: vi.fn(), reassign: vi.fn(), list: vi.fn(), retry: vi.fn() }));
vi.mock("./api", () => ({ recruitmentApi: { detail, options, review, assign, reassign, list, retry } }));
const record = { id: 4, version: 2, assignment_version: 1, status: "PENDING_REVIEW", applicant_name: "张经理", department_name: "开发部", ownership_name: "项目甲", position_name: "标注员", headcount: 3, deadline: "2026-12-31", form: {}, snapshot: {}, events: [], deliveries: [], capabilities: { can_review: true } };
beforeEach(() => { clearAllPersistedPageStates(); vi.clearAllMocks(); detail.mockResolvedValue(record); options.mockResolvedValue({ hr_people: [{ id: 9, name: "招聘HR" }], capabilities: {} }); review.mockResolvedValue(record); });
it("requires a rejection reason and reviews the current version", async () => {
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /驳\s*回/ }));
  fireEvent.click(screen.getByRole("button", { name: "确认驳回" }));
  expect(await screen.findByText("请填写驳回原因")).toBeInTheDocument();
  expect(review).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("驳回原因"), { target: { value: "请补充要求" } });
  fireEvent.click(screen.getByRole("button", { name: "确认驳回" }));
  await waitFor(() => expect(review).toHaveBeenCalledWith(4, expect.objectContaining({ version: 2, decision: "REJECTED", reason: "请补充要求" })));
});
it("hides mutation controls when the backend denies capabilities", async () => {
  detail.mockResolvedValue({ ...record, capabilities: {} });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("项目甲");
  expect(screen.queryByRole("button", { name: "审批通过" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "改派HR" })).not.toBeInTheDocument();
});


it("retains a failed approval and displays the server error", async () => {
  review.mockRejectedValue(new Error("版本已变更，请刷新"));
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "审批通过" }));
  const confirmBtn = await screen.findByRole("button", { name: "确认通过" });
  fireEvent.click(confirmBtn);
  expect(await screen.findByText("版本已变更，请刷新")).toBeInTheDocument();
  expect(screen.getByText("项目甲")).toBeInTheDocument();
});

it("allows HR reassignment with or without reason against the current version", async () => {
  detail.mockResolvedValue({ ...record, status: "ACTIVE", hr_name: "原HR", capabilities: { can_reassign: true } });
  reassign.mockResolvedValue(record);
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "改派HR" }));
  const select = await screen.findByRole("combobox");
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("招聘HR"));
  fireEvent.change(screen.getByLabelText("改派原因（选填）"), { target: { value: "工作交接" } });
  fireEvent.click(screen.getByRole("button", { name: "保存分配" }));
  await waitFor(() => expect(reassign).toHaveBeenCalledWith(4, expect.objectContaining({ version: 2, hr_person_id: 9, reason: "工作交接" })));
});

it("shows each result and summary counts when batch assignment partially succeeds", async () => {
  const rows = [{ ...record, id: 4, capabilities: { can_assign: true } }, { ...record, id: 5, capabilities: { can_assign: true } }];
  list.mockResolvedValue({ items: rows, total: 2 });
  options.mockResolvedValue({ hr_people: [{ id: 9, name: "招聘HR" }], capabilities: { can_assign: true } });
  assign.mockResolvedValue({
    batch_id: 8,
    results: [
      { id: 4, success: true, request: { ...record, id: 4, status: "ACTIVE", hr_name: "招聘HR" } },
      { id: 5, success: false, error: "该需求已结束" },
    ],
  });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} /></AppProviders>);
  const checkboxes = await screen.findAllByRole("checkbox");
  fireEvent.click(checkboxes[0]);
  fireEvent.click(screen.getByRole("button", { name: "批量分配HR（2）" }));
  const dialog = screen.getByRole("dialog");
  const select = await within(dialog).findByRole("combobox");
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("招聘HR"));
  fireEvent.click(screen.getByRole("button", { name: "保存分配" }));
  expect(await screen.findByText("分配完成：成功 1 条，失败 1 条")).toBeInTheDocument();
  expect(screen.getByText("分配成功")).toBeInTheDocument();
  expect(screen.getByText("该需求已结束")).toBeInTheDocument();
  expect(assign).toHaveBeenCalledWith(expect.objectContaining({ hr_person_id: 9, items: [{ id: 4, version: 2 }, { id: 5, version: 2 }] }));
});

it("filters across pages by actual recruiting overlap, including both Shanghai boundary dates", async () => {
  const assigned = (time: string) => ({ action: "ASSIGNED", created_at: time });
  const active = { ...record, status: "ACTIVE", submitted_at: "2026-10-01T00:00:00Z", events: [assigned("2026-10-20T00:00:00Z")] };
  const rows = [
    { ...active, id: 1, ownership_name: "持续招聘", events: [...active.events, { action: "REASSIGNED", created_at: "2026-12-03T00:00:00Z" }] },
    { ...active, id: 2, ownership_name: "起始日结束", status: "ENDED", ended_at: "2026-11-23T16:00:00Z" },
    { ...active, id: 3, ownership_name: "区间之前结束", status: "ENDED", ended_at: "2026-11-23T15:59:59Z" },
    { ...active, id: 4, ownership_name: "尚未招聘", events: [assigned("2026-12-01T16:00:00Z")] },
    { ...record, id: 5, ownership_name: "待分配项目", status: "PENDING_ASSIGNMENT" },
    { ...active, id: 6, ownership_name: "缺首次分配记录", events: [{ action: "IMPORTED", created_at: "2026-10-01T00:00:00Z" }] },
    ...Array.from({ length: 94 }, (_, index) => ({ ...record, id: 7 + index })),
    { ...active, id: 101, ownership_name: "最后一天开始", events: [assigned("2026-12-01T15:59:59Z")] },
  ];
  list.mockImplementation(async ({ offset, limit }) => ({ items: rows.slice(offset, offset + limit), total: rows.length }));
  render(<AppProviders><RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("待分配项目");
  const [from, to] = screen.getAllByRole("textbox", { name: "招聘期间" });
  const callsBeforeSelection = list.mock.calls.length;
  fireEvent.change(from, { target: { value: "2026-11-24" } });
  fireEvent.keyDown(from, { key: "Enter" });
  expect(list).toHaveBeenCalledTimes(callsBeforeSelection);
  fireEvent.change(to, { target: { value: "2026-12-01" } });
  fireEvent.keyDown(to, { key: "Enter" });
  await screen.findByText("最后一天开始");
  expect(screen.getByText("持续招聘")).toBeVisible();
  expect(screen.getByText("起始日结束")).toBeVisible();
  for (const name of ["区间之前结束", "尚未招聘", "待分配项目", "缺首次分配记录"]) {
    expect(screen.queryByText(name)).not.toBeInTheDocument();
  }
  const filteredQueries = list.mock.calls.slice(callsBeforeSelection).map(([query]) => query);
  expect(filteredQueries.map(query => query.offset)).toEqual([0, 100]);
  for (const query of filteredQueries) {
    expect(query.submitted_from).toBeUndefined();
    expect(query.submitted_to).toBe("2026-12-01");
  }

  const clear = from.closest(".ant-picker-range")!.querySelector(".ant-picker-clear")!;
  fireEvent.mouseDown(clear);
  fireEvent.click(clear);
  await screen.findByText("待分配项目");
  expect(list.mock.lastCall?.[0].submitted_to).toBeUndefined();
});

it("retains external identifiers for imported requests without delivery jobs", async () => {
  detail.mockResolvedValue({ ...record, external_number: "HR-IMPORT-9", external_record_id: "rec-import-9", deliveries: [] });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  const tabs = await screen.findAllByRole("tab");
  expect(tabs.map(tab => tab.textContent)).toEqual(["招聘内容", "招聘进度", "操作记录"]);
  expect(screen.getByRole("tabpanel", { name: "招聘内容" })).toHaveTextContent("工作地点");
  fireEvent.click(screen.getByRole("tab", { name: "招聘进度" }));
  expect(screen.getByRole("tabpanel", { name: "招聘进度" })).toHaveTextContent("暂无进度");
  fireEvent.click(screen.getByRole("tab", { name: "操作记录" }));
  fireEvent.click(screen.getByText("飞书同步记录"));
  expect(await screen.findByText("HR-IMPORT-9")).toBeInTheDocument();
  expect(screen.getByText("rec-import-9")).toBeInTheDocument();
});

it("hides raw actor_name inside timeline event details", async () => {
  detail.mockResolvedValue({
    ...record,
    events: [{
      id: 11,
      action: "APPROVED",
      version: 1,
      actor_name: "刘欣炆",
      created_at: "2026-12-01T08:00:00Z",
      details: { actor_name: "刘欣炆", decision: "APPROVED", reason: "同意" },
    }],
  });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole("tab", { name: "招聘进度" });
  fireEvent.click(screen.getByRole("tab", { name: "招聘进度" }));
  const panel = screen.getByRole("tabpanel", { name: "招聘进度" });
  expect(panel).toHaveTextContent("刘欣炆");
  expect(panel).toHaveTextContent("审批结果 通过 · 原因 同意");
  expect(panel).not.toHaveTextContent("actor_name");
});

it("displays 2.9.1 active/writeback labels, latest_submitted_at, inline reject error, and per-task retry", async () => {
  detail.mockResolvedValue({
    ...record,
    status: "ACTIVE",
    submitted_at: "2026-12-01T01:00:00Z",
    latest_submitted_at: "2026-12-02T03:00:00Z",
    deliveries: [
      { id: 31, operation: "REJECT_FIELD", status: "SUCCEEDED", version: 1, round: 1, assignment_version: 0, error_code: "", error_message: "", record_id: "rec-1", external_comment_id: "" },
      { id: 32, operation: "REJECT_COMMENT", status: "FAILED", version: 1, round: 1, assignment_version: 0, error_code: "comment_failed", error_message: "批注写入超时", record_id: "rec-1", external_comment_id: "" },
    ],
    capabilities: { can_review: true, can_retry: true },
  });
  retry.mockResolvedValue({ ...record, deliveries: [] });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("进行中")).toBeInTheDocument();
  expect(screen.getByText("最近提交时间")).toBeInTheDocument();
  expect(screen.getByText(/存在 1 项飞书同步失败/)).toBeInTheDocument();
  expect(screen.getByText(/飞书驳回批注：批注写入超时/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "操作记录" }));
  fireEvent.click(await screen.findByRole("button", { name: /^重\s*试$/ }));
  await waitFor(() => expect(retry).toHaveBeenCalledWith(4, 32));

  review.mockRejectedValueOnce(new Error("驳回版本冲突"));
  fireEvent.click(screen.getByRole("button", { name: /驳\s*回/ }));
  const modal = await screen.findByRole("dialog");
  fireEvent.change(within(modal).getByLabelText("驳回原因"), { target: { value: "需补充说明" } });
  fireEvent.click(within(modal).getByRole("button", { name: "确认驳回" }));
  expect(await within(modal).findByText("驳回版本冲突")).toBeInTheDocument();
  fireEvent.click(within(modal).getByRole("button", { name: /取\s*消/ }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.queryByText("驳回版本冲突")).not.toBeInTheDocument();
});

it("filters list directly by 申请时间范围 using submitted_from and submitted_to", async () => {
  list.mockResolvedValue({ items: [{ ...record, status: "ACTIVE" }], total: 1 });
  options.mockResolvedValue({ hr_people: [], capabilities: {} });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("进行中")).toBeInTheDocument();
  const [from, to] = screen.getAllByRole("textbox", { name: "申请时间范围" });
  fireEvent.change(from, { target: { value: "2026-12-01" } });
  fireEvent.keyDown(from, { key: "Enter" });
  fireEvent.change(to, { target: { value: "2026-12-04" } });
  fireEvent.keyDown(to, { key: "Enter" });
  await waitFor(() => expect(list.mock.lastCall?.[0]).toEqual(expect.objectContaining({ submitted_from: "2026-12-01", submitted_to: "2026-12-04" })));
});

it("persists recruitment list filters, date ranges, and page per account with conditional clear", async () => {
  list.mockResolvedValue({ items: [{ ...record, status: "ACTIVE" }], total: 45 });
  options.mockResolvedValue({ hr_people: [{ id: 9, name: "招聘HR" }], capabilities: {} });
  const renderPage = (path: string, userId: number) => (
    <AppProviders>
      <PilotNavigationProvider key={userId} path={path} userId={userId}>
        <RecruitmentPage path={path} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderPage("/recruitment-requests", 1));
  expect(await screen.findByText("进行中")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "清除条件" })).not.toBeInTheDocument();

  const searchBox = screen.getByRole("searchbox", { name: "搜索招聘提报" });
  fireEvent.change(searchBox, { target: { value: "项目甲" } });
  fireEvent.keyDown(searchBox, { key: "Enter" });
  const [from, to] = screen.getAllByRole("textbox", { name: "申请时间范围" });
  fireEvent.change(from, { target: { value: "2026-12-01" } });
  fireEvent.keyDown(from, { key: "Enter" });
  fireEvent.change(to, { target: { value: "2026-12-04" } });
  fireEvent.keyDown(to, { key: "Enter" });
  await waitFor(() => expect(list.mock.lastCall?.[0]).toEqual(expect.objectContaining({ search: "项目甲", submitted_from: "2026-12-01", submitted_to: "2026-12-04", offset: 0 })));
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(list.mock.lastCall?.[0]).toEqual(expect.objectContaining({ search: "项目甲", offset: 20 })));

  // Navigate to detail and return -> restores search, dates, and page 2
  view.rerender(renderPage("/recruitment-requests/4", 1));
  await screen.findByRole("tab", { name: "招聘内容" });
  view.rerender(renderPage("/recruitment-requests", 1));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索招聘提报" })).toHaveValue("项目甲"));
  expect(screen.getAllByRole("textbox", { name: "申请时间范围" })[0]).toHaveValue("2026-12-01");
  expect(screen.getAllByRole("textbox", { name: "申请时间范围" })[1]).toHaveValue("2026-12-04");
  expect(screen.getByTitle("2")).toHaveClass("ant-pagination-item-active");

  // Account switch -> clean slate
  view.rerender(renderPage("/recruitment-requests", 2));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索招聘提报" })).toHaveValue(""));
  expect(screen.queryByRole("button", { name: "清除条件" })).not.toBeInTheDocument();

  // Clear button resets filters
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索招聘提报" }), { target: { value: "临时" } });
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索招聘提报" }), { key: "Enter" });
  fireEvent.click(await screen.findByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索招聘提报" })).toHaveValue(""));
  expect(screen.queryByRole("button", { name: "清除条件" })).not.toBeInTheDocument();
});

it("renders forbidden PageState for non-numeric recruitment detail routes instead of loading the list", async () => {
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/foo" navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("对象不存在或当前账号无权访问")).toBeInTheDocument();
  expect(list).not.toHaveBeenCalled();
  expect(detail).not.toHaveBeenCalled();
});

it("offers UNKNOWN filter and renders consistent FAILED/UNKNOWN delivery status across list and detail", async () => {
  const unknownRow = {
    ...record,
    id: 14,
    status: "ACTIVE",
    deliveries: [
      { id: 41, operation: "ASSIGN_FIELD", status: "PENDING", version: 1, round: 1, assignment_version: 1, error_code: "", error_message: "", record_id: "rec-1", external_comment_id: "" },
      { id: 42, operation: "ASSIGN_COMMENT", status: "UNKNOWN", version: 1, round: 1, assignment_version: 1, error_code: "", error_message: "回写状态未知", record_id: "rec-1", external_comment_id: "" },
    ],
  };
  list.mockResolvedValue({ items: [unknownRow], total: 1 });
  options.mockResolvedValue({ hr_people: [], capabilities: {} });
  detail.mockResolvedValue(unknownRow);

  const view = render(
    <AppProviders>
      <PilotNavigationProvider path="/recruitment-requests" userId={1}>
        <RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByText("同步状态待核")).toBeInTheDocument();
  const selects = screen.getAllByRole("combobox");
  fireEvent.mouseDown(selects[selects.length - 1]);
  const unknownOption = await screen.findByText("同步状态待核", { selector: ".ant-select-item-option-content" });
  fireEvent.click(unknownOption);
  await waitFor(() => expect(list.mock.lastCall?.[0]).toEqual(expect.objectContaining({ delivery_status: "UNKNOWN" })));

  view.rerender(
    <AppProviders>
      <PilotNavigationProvider path="/recruitment-requests/14" userId={1}>
        <RecruitmentPage path="/recruitment-requests/14" navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByText("飞书同步：同步状态待核")).toBeInTheDocument();

  // Clicking back restores saved deliveryStatus filter from sessionStorage.
  list.mockClear();
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider path="/recruitment-requests" userId={1}>
        <RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await waitFor(() => expect(list.mock.lastCall?.[0]).toEqual(expect.objectContaining({ delivery_status: "UNKNOWN" })));
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(list.mock.lastCall?.[0]).toEqual(expect.objectContaining({ search: "", delivery_status: undefined, offset: 0 })));
});

it("tightens submitted_to without widening when 申请时间范围 and 招聘期间 combine and short-circuits empty overlap", async () => {
  list.mockResolvedValue({ items: [{ ...record, status: "ACTIVE" }], total: 1 });
  options.mockResolvedValue({ hr_people: [], capabilities: { can_submit: true }, positions: [], work_locations: [], ownerships: [], reviewers: [], fixed_options: {}, conditional_fields: [], required_conditional_fields: [] });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("进行中");
  // BUG-REC-006: /options called only once on initial mount
  expect(options).toHaveBeenCalledTimes(1);

  const [subFrom, subTo] = screen.getAllByRole("textbox", { name: "申请时间范围" });
  fireEvent.change(subFrom, { target: { value: "2026-11-20" } });
  fireEvent.keyDown(subFrom, { key: "Enter" });
  fireEvent.change(subTo, { target: { value: "2026-12-01" } });
  fireEvent.keyDown(subTo, { key: "Enter" });
  await waitFor(() => expect(list.mock.lastCall?.[0]).toEqual(expect.objectContaining({ submitted_from: "2026-11-20", submitted_to: "2026-12-01" })));

  const callsBeforePeriod = list.mock.calls.length;
  const [perFrom, perTo] = screen.getAllByRole("textbox", { name: "招聘期间" });
  fireEvent.change(perFrom, { target: { value: "2026-12-01" } });
  fireEvent.keyDown(perFrom, { key: "Enter" });
  fireEvent.change(perTo, { target: { value: "2026-12-31" } });
  fireEvent.keyDown(perTo, { key: "Enter" });
  await waitFor(() => expect(list.mock.calls.length).toBeGreaterThan(callsBeforePeriod));
  expect(list.mock.lastCall?.[0].submitted_to).toBe("2026-12-01");

  // Empty intersection (submitted_from > to) short-circuits without hitting list API
  const callsBeforeEmpty = list.mock.calls.length;
  fireEvent.change(perFrom, { target: { value: "2026-11-01" } });
  fireEvent.keyDown(perFrom, { key: "Enter" });
  fireEvent.change(perTo, { target: { value: "2026-11-10" } });
  fireEvent.keyDown(perTo, { key: "Enter" });
  await waitFor(() => expect(screen.queryByText("进行中")).not.toBeInTheDocument());
  expect(list.mock.calls.length).toBe(callsBeforeEmpty);
});

it("protects dirty form on cancel/close and disables currently assigned HR when reassigning", async () => {
  detail.mockResolvedValue({ ...record, status: "ACTIVE", hr_person_id: 9, hr_name: "招聘HR", capabilities: { can_reassign: true } });
  list.mockResolvedValue({ items: [record], total: 1 });
  options.mockResolvedValue({
    applicant_id: 1, applicant_name: "张经理", department_id: 2, department_name: "开发部",
    conditional_fields: [], required_conditional_fields: [], fixed_options: { capability_direction: ["AI"], priority: ["常规招聘"], employment_types: ["全职"], currently_employed: ["不限"], majors: ["不限"], institution_levels: ["不限"], keywords: ["不限"], gender: ["不限"], job_hopping: ["不限"], education: ["不限"], experience: ["不限"] },
    positions: [], work_locations: [], ownerships: [], reviewers: [],
    hr_people: [{ id: 9, name: "招聘HR" }, { id: 10, name: "备用HR" }],
    capabilities: { can_submit: true },
  });

  const view = render(<AppProviders><RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "招聘提报" }));
  const modal = await screen.findByRole("dialog");
  expect(within(modal).getByRole("button", { name: /取\s*消/ })).toBeInTheDocument();
  fireEvent.change(within(modal).getByLabelText("年龄"), { target: { value: "20-35岁" } });
  fireEvent.click(within(modal).getByRole("button", { name: /取\s*消/ }));
  expect(await screen.findByText("当前表单有未保存内容，确认关闭吗？")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "确认关闭" }));
  await waitFor(() => expect(screen.queryByLabelText("年龄")).not.toBeInTheDocument());

  view.rerender(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "改派HR" }));
  const select = await screen.findByRole("combobox");
  fireEvent.mouseDown(select);
  const currentOpt = await screen.findByText("招聘HR（当前对接）", { selector: ".ant-select-item-option-content" });
  expect(currentOpt.closest(".ant-select-item-option")).toHaveClass("ant-select-item-option-disabled");
});

it("applies scoped vertical-middle alignment and compact link button padding on the recruitment list table (UI-C01)", async () => {
  const { readFileSync } = await import("node:fs");
  const { resolve } = await import("node:path");
  const css = readFileSync(resolve(import.meta.dirname, "recruitment.css"), "utf8");
  expect(css).toMatch(/\.recruitment-list-table\s+\.ant-table-tbody\s*>\s*tr\s*>\s*td\.ant-table-cell\s*\{[^}]*vertical-align:\s*middle/);
  expect(css).toMatch(/\.recruitment-list-table\s+\.ant-table-tbody\s+\.ant-btn-link\s*\{[^}]*height:\s*auto[^}]*padding:\s*0/);

  list.mockResolvedValue({ items: [{ ...record, id: 468, capabilities: {} }], total: 1 });
  options.mockResolvedValue({ hr_people: [], capabilities: {} });
  const { container } = render(<AppProviders><RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} /></AppProviders>);
  const idButton = await screen.findByRole("button", { name: "#468" });
  const viewButton = screen.getByRole("button", { name: /^查\s*看$/ });
  const table = container.querySelector(".recruitment-list-table");
  expect(table).not.toBeNull();
  expect(table).toContainElement(idButton);
  expect(table).toContainElement(viewButton);
  expect(idButton).toHaveClass("ant-btn-link");
  expect(viewButton).toHaveClass("ant-btn-link");
});

it("renders company-wide recruitment rows read-only when all write capabilities are false", async () => {
  const readonlyCaps = { can_submit: false, can_review: false, can_assign: false, can_reassign: false, can_resubmit: false, can_retry: false };
  list.mockResolvedValue({
    items: [
      { ...record, id: 101, applicant_name: "李经理", department_name: "交付部", ownership_name: "项目一", capabilities: readonlyCaps },
      { ...record, id: 102, applicant_name: "王主管", department_name: "研发部", ownership_name: "项目二", capabilities: readonlyCaps },
    ],
    total: 2,
  });
  options.mockResolvedValue({ hr_people: [], capabilities: readonlyCaps });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("项目一")).toBeInTheDocument();
  expect(screen.getByText("项目二")).toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "招聘提报" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /批量分配HR/ })).not.toBeInTheDocument();
});
