import { outputBackfillFixture, outputJobFixture } from "../../test/outputFixtures";
import { applicationFixture } from "../../test/fixtures";
import { quotationFixture } from "../../test/quotationFixture";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fillDateInput } from "../../test/dateInput";
import { beforeEach, expect, it, vi } from "vitest";
import TodoPage from "./TodoPage";
import type { Schema } from "../projects/api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { invoiceWorkFixture } from "../../test/invoiceWorkFixture";
import { pendingApproval } from "../../test/pendingInboxFixture";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const task: Schema["TodoDetail"] = { routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, id: 5, application_id: 9, type: "PROJECT_INITIATION", customer_name: "客户", initiator_name: "PM", initiator_department_name: "部门", title: "新立项", status: "PENDING", round: 1, initiator_id: 2, created_at: "2026-09-28T09:00:00Z", handled_at: null, can_review: true, submitted_snapshot: { project_name: "提交时名称", task_type: "标注" }, application: { ...applicationFixture, routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, can_view_project: false, can_view_parent_project: false, can_approve: true, can_return: true, id: 9, version: 3, snapshot: { project_name: "后来名称" }, review_history: [] } };
const ok = (data: unknown) => ({ data, response: new Response() });
it("opens startup work from project items and targets the exact missing field", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes("project-work-items")
    ? { count: 1, items: [{ id: 3, project_id: 7, project_code: "C007", project_name: "待启动项目", kind: "STARTUP_OUTPUT", title: "提交产出表链接", status: "OPEN", created_at: "2026-10-23T10:00:00+08:00", completed_at: null, target_url: "/projects/7/startup/OUTPUT" }] }
    : { count: 0, items: [] })));
  const navigate = vi.fn();
  render(<TodoPage path="/todos" navigate={navigate} />);
  fireEvent.click(screen.getByRole('tab', { name: '项目事项' }));
  fireEvent.click(screen.getByRole('tab', { name: '项目资料待办' }));
  expect(await screen.findByText("提交产出表链接")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "去填写" }));
  expect(navigate).toHaveBeenCalledWith("/projects/7/startup/OUTPUT");
});
beforeEach(() => { vi.resetAllMocks(); sessionStorage.clear(); window.history.replaceState(null, "", "/"); get.mockResolvedValue(ok(task)); post.mockResolvedValue(ok({})); });

const monthChange = {
  id: 41, owner_pm_name: "归属 PM", month: "2026-10", actor_name: "代提人", kind: "ROSTER",
  status: "PENDING_REVIEW", late: true, version: 3, rows: [], missing_records: [], error_count: 0, can_review: true,
};
const monthTask = {
  ...task, type: "PM_MONTH_ATTENDANCE", title: "月度出勤审批", attendance_month_change: { id: monthChange.id },
  submitted_snapshot: { owner_pm_name: "归属 PM", month: "2026-10" },
};

it.each([true, false])("honors task review authority for a PM month change (can_review=%s)", async canReview => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{task_id}") ? { ...monthTask, can_review: canReview } : monthChange));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("代提人")).toBeVisible();
  expect(get.mock.calls.map(([path]) => path)).toEqual([
    "/api/v1/approvals/todos/{task_id}", "/api/v1/annotation-projects/attendance/month-changes/{change_id}",
  ]);
  expect(get.mock.calls[1][1].params.path).toEqual({ change_id: 41 });
  if (canReview) {
    fireEvent.click(screen.getByRole("button", { name: "通过本次变更" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/attendance/month-changes/{change_id}/review", {
      params: { path: { change_id: 41 } },
      body: { decision: "APPROVE", version: 3, reason: "", idempotency_key: expect.any(String) },
    }));
  } else {
    expect(screen.queryByRole("button", { name: "通过本次变更" })).not.toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  }
});

it("shows only permitted snapshot metadata for a month task without detail access", async () => {
  get.mockResolvedValue(ok({ ...monthTask, attendance_month_change: null, can_review: false }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("无完整明细查看权限，请联系管理员。")).toBeVisible();
  expect(screen.getByText("2026-10")).toBeVisible();
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/api/v1/approvals/todos/{task_id}"]);
  expect(screen.queryByRole("button", { name: "通过本次变更" })).not.toBeInTheDocument();
});

it("renders and reviews a PM renewal todo", async () => {
  get.mockResolvedValue(ok({
    ...task,
    type: "HR_CONTRACT_RENEWAL",
    title: "续签确认：测试员工",
    renewal_id: 11,
    renewal: {
      id: 11, person_id: 7, person_name: "测试员工", employee_no: "MCE-007", employee_type: "在校实习生",
      round_no: 1, version: 2, stage: "待PM确认", original_ends_on: "2026-12-15", renewal_starts_on: "2026-12-16",
      renewal_ends_on: "2027-03-15", employee_decision: "同意续签", missing_items: [], history: [],
      reminders: [{ key: "renewal:11:expiry:30:待PM确认", kind: "contract_renewal_expiry", due_days: 30, original_ends_on: "2026-12-15", stage: "待PM确认", recipient_kind: "PM", recipient_name: "当前PM", scheduled_for: "2026-11-15T02:00:00Z", state: "SCHEDULED_LOCAL" }],
    },
  }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect((await screen.findAllByText(/测试员工/)).length).toBeGreaterThan(0);
  expect(screen.getByText("距到期 30 天 · 收件人 当前PM")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "同意续签" }));
  expect(post).not.toHaveBeenCalled();
  const dialog = await screen.findByRole("dialog", { name: "确认同意续签" });
  fireEvent.click(within(dialog).getByRole("button", { name: "确认同意续签" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/approvals/todos/{task_id}/review", expect.objectContaining({
    body: { version: 2, decision: "APPROVE", reason: "" },
  })));
});

it("requires confirmation and supports reason when rejecting a PM renewal todo", async () => {
  get.mockResolvedValue(ok({
    ...task,
    type: "HR_CONTRACT_RENEWAL",
    title: "续签确认：测试员工",
    renewal_id: 11,
    renewal: {
      id: 11, person_id: 7, person_name: "测试员工", employee_no: "MCE-007", employee_type: "在校实习生",
      round_no: 1, version: 2, stage: "待PM确认", original_ends_on: "2026-12-15", renewal_starts_on: "2026-12-16",
      renewal_ends_on: "2027-03-15", employee_decision: "同意续签", missing_items: [], history: [], reminders: [],
    },
  }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  await screen.findByRole("button", { name: "不续签" });
  fireEvent.click(screen.getByRole("button", { name: "不续签" }));
  const dialog = await screen.findByRole("dialog", { name: "确认不续签" });
  fireEvent.change(within(dialog).getByLabelText("不续签原因（选填）"), { target: { value: "  项目周期结束  " } });
  fireEvent.click(within(dialog).getByRole("button", { name: "确认不续签" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/approvals/todos/{task_id}/review", expect.objectContaining({
    body: { version: 2, decision: "RETURN", reason: "项目周期结束" },
  })));
});

it("places finance work in the inbox category and removes it when permission is revoked", async () => {
  window.history.replaceState(null, "", "/todos?todo_category=INVOICE");
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes("project-work-items") ? { count: 1, items: [invoiceWorkFixture] } : { count: 0, items: [] })));
  const { rerender } = render(<TodoPage path="/todos" navigate={vi.fn()} canViewInvoiceTasks canProcessInvoices />);
  expect(await screen.findByRole("table", { name: "待开票申请" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "待开票" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByText("启动资料待办")).not.toBeInTheDocument();
  rerender(<TodoPage path="/todos" navigate={vi.fn()} />);
  expect(screen.queryByRole("tab", { name: "待开票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("table", { name: "待开票申请" })).not.toBeInTheDocument();
  window.history.replaceState(null, "", "/");
});

it("does not request invoice tasks for a user without finance access", async () => {
  get.mockResolvedValue(ok({ count: 0, items: [] }));
  render(<TodoPage path="/todos" navigate={vi.fn()} />);
  await screen.findByRole("tab", { name: "审批待办" });
  expect(screen.queryByRole("tab", { name: "待开票" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([, options]) => options?.params?.query?.category === "INVOICE_PENDING")).toBe(false);
});

it.each([
  ["ORDINARY", "APPROVED"], ["ORDINARY", "RETURNED"],
  ["SUBPROJECT", "APPROVED"], ["SUBPROJECT", "RETURNED"],
])("renders immutable handled %s %s history without fetching the current application", async (projectType, decision) => {
  const reason = "完".repeat(996) + "结尾标记";
  const decidedAt = "2026-10-20T09:00:00Z";
  get.mockResolvedValue(ok({
    ...task, routing_mode: "CONFIGURED", status: decision, can_review: false,
    application: null, handled_at: decidedAt,
    submitted_snapshot: { ...task.submitted_snapshot, project_type: projectType },
    review_history: [{ round: 1, decision, reviewer_id: 4, reviewer_name: "历史审核人", decided_at: decidedAt, reason }],
  }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  const history = await screen.findByRole("region", { name: "处理记录" });
  expect(await within(history).findByText(reason, { exact: true })).toHaveTextContent(reason);
  expect(within(history).getByText("历史审核人")).toBeInTheDocument();
  expect(within(history).getByText(formatDateTime(decidedAt))).toBeInTheDocument();
  expect(within(history).getByText(decision === "APPROVED" ? "已通过" : "已退回")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "退回申请" })).not.toBeInTheDocument();
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/api/v1/approvals/todos/{task_id}"]);
  expect(post).not.toHaveBeenCalled();
});

it("preserves non-null application history ahead of the immutable handled fallback", async () => {
  get.mockResolvedValue(ok({
    ...task, status: "RETURNED", can_review: false,
    application: { ...task.application!, review_history: [{ round: 1, decision: "RETURNED", reviewer_id: 4, reviewer_name: "原审核人", reason: "原申请历史", decided_at: "2026-10-20T09:00:00Z" }] },
    review_history: [{ round: 1, decision: "RETURNED", reason: "任务备用历史" }],
  }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("原申请历史")).toBeInTheDocument();
  expect(screen.queryByText("任务备用历史")).not.toBeInTheDocument();
});

it("separates frozen quotation material from the decision without losing precise values", async () => {
  get.mockResolvedValue(ok({ ...task, type: "PROJECT_QUOTATION", project_id: 12, quote_id: 21,
    submitted_snapshot: { project_name: "报价提交名称", unit_price: "0.123456", project_plan: "第一阶段交付\n第二阶段复核", profit_file_id: 31 }, quotation: quotationFixture }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  const material = await screen.findByRole("region", { name: "本次提交资料" });
  expect(within(material).getByText("0.123456")).toBeInTheDocument();
  expect(within(material).getByText(/第一阶段交付/)).toHaveTextContent("第二阶段复核");
  expect(within(material).getByText("已关联附件 #31")).toBeInTheDocument();
  const decision = screen.getByRole("complementary", { name: "审核处理" });
  expect(within(decision).getByLabelText("处理原因")).toBeInTheDocument();
  expect(within(decision).getByRole("button", { name: "通过报价" })).toBeEnabled();
  expect(within(material).queryByRole("button", { name: "通过报价" })).not.toBeInTheDocument();
  expect(screen.getByRole("region", { name: "处理记录" })).toBeInTheDocument();
});

it("presents the quotation task's frozen routing policy and reassignment authority", async () => {
  get.mockResolvedValue(ok({ ...task, type: "PROJECT_QUOTATION", project_id: 12, quote_id: 21, quotation: quotationFixture, routing_mode: "QUOTATION_POLICY", quotation_policy_kind: "ORDINARY_QUOTATION", quotation_policy_mode: "REQUIRED", can_reassign: true }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText(/本轮审批规则 · 普通项目首次报价 · 必须审批/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "改派" })).toBeEnabled();
});
it("presents amendment task candidates and reassignment under its own frozen rule", async () => {
  get.mockResolvedValue(ok({ ...task, type: "PROJECT_QUOTATION_AMENDMENT", routing_mode: "QUOTATION_POLICY", quotation_policy_kind: "QUOTATION_AMENDMENT", quotation_policy_mode: "REQUIRED", can_reassign: true, amendment: { id: 11, project_id: 12, version: 2, status: "SUBMITTED", reason: "合成调价原因", review_reason: "", before: { unit_price: "1" }, after: { unit_price: "2" }, history: [], capabilities: { can_review: false, can_withdraw: false } } }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText(/本轮审批规则 · 已生效报价修改 · 必须审批/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "改派" })).toBeEnabled();
});

it("places signing results recorded during approval in history, not submitted material", async () => {
  get.mockResolvedValue(ok({ ...task, type: "PROJECT_QUOTATION", status: "APPROVED", can_review: false,
    submitted_snapshot: { project_name: "提交报价", unit_price: "2.123456" },
    quotation: { ...quotationFixture, signing_required_at_review: true, signing_confirmation_result: "CONFIRMED", signing_file_id: 73, signing_file_name: "审核签单凭证.pdf" } }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  const material = await screen.findByRole("region", { name: "本次提交资料" });
  expect(within(material).queryByRole("region", { name: "签单审核记录" })).not.toBeInTheDocument();
  const history = screen.getByRole("region", { name: "处理记录" });
  expect(within(history).getByRole("region", { name: "签单审核记录" })).toBeInTheDocument();
  expect(within(history).getByRole("button", { name: "审核签单凭证.pdf" })).toBeVisible();
  expect(post).not.toHaveBeenCalled();
});

it("keeps a read-only decision summary beside handled material without creating actions", async () => {
  get.mockResolvedValue(ok({ ...task, status: "APPROVED", can_review: false, handled_at: "2026-10-14T01:00:00Z" }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  const decision = await screen.findByRole("complementary", { name: "审核处理" });
  expect(within(decision).getByText("此待办当前不可处理，仅展示提交资料及处理记录。")).toBeInTheDocument();
  expect(within(decision).queryByRole("textbox")).not.toBeInTheDocument();
  expect(within(decision).queryByRole("button")).not.toBeInTheDocument();
  expect(screen.getByText("提交时名称")).toBeInTheDocument();
});

it.each([true, false])("acceptance todo only offers its allowed decision (approve=%s)", async (approve) => {
  get.mockResolvedValue(ok({ ...task, type: "PROJECT_ACCEPTANCE", acceptance: { acceptance_id: 30, version: 4, title: "验收", amount: "0.00", tax_basis: "EXCLUSIVE", revisions: [], can_approve: approve, can_return: !approve } }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "审核验收" }));
  await screen.findByRole("button", { name: approve ? "通过验收" : "退回验收" });
  expect(screen.queryByRole("button", { name: approve ? "退回验收" : "通过验收" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("审核意见"), { target: { value: "精确处理" } });
  fireEvent.click(screen.getByRole("button", { name: approve ? "通过验收" : "退回验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 4, decision: approve ? "APPROVE" : "RETURN", reason: "精确处理", ...(approve ? { tax_basis: "EXCLUSIVE", tax_amount: null } : {}) } })));
});

it("reviews the immutable submission with a required return reason and refreshes the header count", async () => {
  const refreshed = vi.fn();
  window.addEventListener("erp:todos-changed", refreshed);
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("提交时名称")).toBeInTheDocument();
  expect(screen.queryByText("后来名称")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "退回申请" }));
  expect(await screen.findByText("请填写退回原因")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "处理原因" }), { target: { value: "  资料完整  " } });
  fireEvent.click(screen.getByRole("button", { name: "通过并立项" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/approvals/todos/{task_id}/review", expect.objectContaining({ params: { path: { task_id: 5 } }, body: { version: 3, decision: "APPROVE", reason: "资料完整" } })));
  await waitFor(() => expect(refreshed).toHaveBeenCalled());
  window.removeEventListener("erp:todos-changed", refreshed);
});

it("keeps history readable without review controls for ineligible users", async () => {
  get.mockResolvedValue(ok({ ...task, can_review: false, application: { ...task.application!, can_approve: false, can_return: false, review_history: [{ round: 1, decision: "RETURNED", reason: "补充信息", reviewer_id: 4, decided_at: "2026-09-28T10:00:00Z" }] } }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("补充信息")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
});
it("keeps a handled old round read-only when the current resubmission is reviewable", async () => {
  const historical: Schema["TodoDetail"] = { ...task, status: "RETURNED", can_review: false, handled_at: "2026-09-28T10:00:00Z", application: { ...task.application!, status: "SUBMITTED", version: 5, todo_id: 6, can_approve: true, can_return: true, review_history: [{ round: 1, decision: "RETURNED", reason: "第一次退回", reviewer_id: 4, decided_at: "2026-09-28T10:00:00Z" }] } };
  get.mockResolvedValue(ok(historical));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("提交时名称")).toBeInTheDocument();
  expect(screen.getByText("第一次退回")).toBeInTheDocument();
  expect(screen.queryByLabelText("处理原因")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "退回申请" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("paginates each todo tab and opens its own detail route", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes("project-work-items") ? { count: 0, items: [] } : { count: 25, items: path.endsWith('/pending-inbox') ? [pendingApproval(task)] : [task] })));
  const navigate = vi.fn();
  render(<TodoPage path="/todos" navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "处理" }));
  expect(navigate).toHaveBeenCalledWith("/todos/5");
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/approvals/pending-inbox", expect.objectContaining({ params: { query: { offset: 10, limit: 10 } } })));
  fireEvent.click(screen.getByRole("tab", { name: "我发起的" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/approvals/todos", expect.objectContaining({ params: { query: { tab: "INITIATED", offset: 0, limit: 10 } } })));
});

it("shows a quotation todo snapshot and reviews its quotation version", async () => {
  get.mockResolvedValue(ok({ ...task, type: "PROJECT_QUOTATION", project_id: 12, quote_id: 21, submitted_snapshot: { project_name: "报价快照", pricing_method: "计件", unit_price: "2.123456", project_plan: "提交计划", theoretical_output: "预期产值描述", profit_url: "https://example.com/profit" }, quotation: quotationFixture }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("提交计划")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "通过报价" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 7, decision: "APPROVE", reason: "" } })));
});

it("shows a quotation snapshot attachment as a read-only association", async () => {
  get.mockResolvedValue(ok({ ...task, type: "PROJECT_QUOTATION", project_id: 12, quote_id: 21, submitted_snapshot: { project_name: "报价快照", profit_url: "", profit_file_id: 31 }, quotation: quotationFixture }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("已关联附件 #31")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "查看测算表" })).not.toBeInTheDocument();
});

it.each([false, true])("routes V2 acceptance approval and date-only adjustments through the unified todo (adjust=%s)", async (adjust) => {
  get.mockResolvedValue(ok({ ...task, type: "PROJECT_ACCEPTANCE", project_id: 12, acceptance_id: 30, submitted_snapshot: { title: "十月验收提交快照", acceptance_no: "2610000001", amount: "0.00", quantity_description: "提交数据量" }, acceptance: { acceptance_id: 30, title: "后来改名", quantity_description: "后来数据量", tax_basis: "EXCLUSIVE", version: 4, workflow_version: 2, revisions: [], period_start: "2026-10-01", period_end: "2026-10-07", evidence_file_id: 31, can_approve: true, can_return: true } }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("2610000001")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "审核验收" }));
  expect(screen.getAllByRole("dialog")).toHaveLength(1);
  const review = within(screen.getByRole("dialog"));
  expect(review.getByText("十月验收提交快照")).toBeInTheDocument();
  expect(review.getByText("提交数据量")).toBeInTheDocument();
  expect(review.queryByText("后来改名")).not.toBeInTheDocument();
  if (adjust) {
    fillDateInput(screen.getByLabelText("审核调整结束日期"), "2026-10-09");
  }
  fireEvent.click(screen.getByRole("button", { name: "通过验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/approvals/todos/{task_id}/review", expect.objectContaining({ body: { version: 4, decision: "APPROVE", reason: "", tax_basis: "EXCLUSIVE", tax_amount: null, ...(adjust ? { period_start: "2026-10-01", period_end: "2026-10-09" } : {}) } })));
});

it('reviews output backfill immutable dates without generic project access and requires return reason', async () => {
  get.mockResolvedValue(ok(outputBackfillFixture));
  post.mockResolvedValue(ok({ ...outputJobFixture, status: 'QUEUED' }));
  render(<TodoPage path='/todos/5' navigate={vi.fn()} />);
  await screen.findByText('2026-09-01 至 2026-09-03');
  expect(screen.queryByLabelText('审核调整开始日期')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '退回补采' }));
  await screen.findByText('请填写退回原因');
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('处理原因'), { target: { value: '审核通过' } });
  fireEvent.click(screen.getByRole('button', { name: '通过补采' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/approvals/todos/{task_id}/review', expect.objectContaining({ body: { version: 4, decision: 'APPROVE', reason: '审核通过' } })));
});

it('surfaces backend 409/422 error message on output backfill review instead of swallowing it', async () => {
  get.mockResolvedValue(ok(outputBackfillFixture));
  post.mockResolvedValue({ response: new Response(null, { status: 409 }), error: { detail: '补采申请版本已变化，请刷新后重试' } });
  render(<TodoPage path='/todos/5' navigate={vi.fn()} />);
  await screen.findByText('2026-09-01 至 2026-09-03');
  fireEvent.click(screen.getByRole('button', { name: '通过补采' }));
  expect(await screen.findByText('补采申请版本已变化，请刷新后重试')).toBeVisible();
});

it("renders handled configured snapshots without fetching the current application", async () => {
 get.mockResolvedValue(ok({ ...task, routing_mode: "CONFIGURED", assignment_version: 2, candidates: [], can_reassign: false, application: null, can_review: false, status: "APPROVED" }));
 render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
 expect(await screen.findByText("提交时名称")).toBeInTheDocument();
 expect(screen.getByText("审批候选")).toBeInTheDocument();
 expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
 expect(get).toHaveBeenCalledTimes(1);
});

it("retains child quotation and inheritance in a handled configured snapshot without a current application", async () => {
 get.mockResolvedValue(ok({ ...task, routing_mode: "CONFIGURED", application: null, can_review: false, status: "RETURNED", submitted_snapshot: { project_type: "SUBPROJECT", project_name: "历史子项目", main_project_name: "冻结父项目", quotation: { pricing_method: "PIECE", unit_price: "0.125678" } } }));
 render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
 expect(await screen.findByText("0.125678")).toBeInTheDocument(); expect(screen.getByText("冻结父项目")).toBeInTheDocument();
 expect(screen.queryByRole("button", { name: "查看项目" })).not.toBeInTheDocument(); expect(get).toHaveBeenCalledTimes(1);
});
