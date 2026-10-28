import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fillDateInput } from "../../test/dateInput";
import { beforeEach, expect, it, vi } from "vitest";
import { AcceptanceActions } from "./AcceptanceActions";
import { AcceptancePage, AcceptanceTable } from "./AcceptancePage";
import { InvoiceLedger } from "./FinanceLedgers";
import { FinanceEditor, ReverseButton } from "./FinanceEditor";
import type { Acceptance } from "./api";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: vi.fn() } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const batch: Acceptance = { flow_revision: 1, acceptance_id: 1, project_id: 3, project_code: "P3", project_name: "验收项目", project_status: "ACCEPTING", sequence: 2, title: "音频第二批", delivery_scope: "100条", amount: "120.00", material_url: "", is_final: true, status: "INTERNAL_APPROVED", version: 4, submission_number: 2, evidence_url: "", confirmed_on: null, recorded_by_id: 1, recorded_by_name: "测试人员", evidence_file_name: "", acceptance_file_name: "", created_at: "2026-09-30T00:00:00Z", updated_at: "2026-09-30T00:00:00Z", can_edit: false, can_submit: false, can_review: false, can_approve: false, can_return: false, can_customer_return: true, can_view_history: true, can_confirm: true, can_void: false, revisions: [], workflow_version: 1, acceptance_url: "", billing_error_code: "", can_retry_billing: false, can_withdraw: false, quantity_description: "", remarks: "", invoice_status: "NOT_APPLICABLE", receipt_status: "NOT_APPLICABLE" };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok({ count: 0, items: [] })); });
it.each(["drawer", "page"])("shows Chinese acceptance actions and recorded operators in the %s", async mode => {
  const detail = { ...batch, revisions: [
    { id: 1, action: "RETURN", reason: "补充资料", recorded_by_name: "王审核", recorded_by_id: 4, recorded_at: "2026-10-16T10:46:00Z", before: {}, after: {} },
    { id: 2, action: "HANDOFF", reason: "", recorded_by_name: "", recorded_by_id: 5, recorded_at: "2026-10-22T02:42:00Z", before: {}, after: {} },
    { id: 3, action: "QUOTATION_AMEND", reason: "修改报价", recorded_by_name: "姓名未维护", recorded_by_id: 6, recorded_at: "2026-10-22T03:42:00Z", before: {}, after: {} },
  ] };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{acceptance_id}") ? detail : { count: 1, items: [detail], summary: {} }));
  render(mode === "drawer" ? <AcceptanceTable items={[detail]} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} /> : <AcceptancePage navigate={vi.fn()} canCreate={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const history = mode === "drawer" ? await screen.findByRole("dialog") : await screen.findByRole("region", { name: "验收详情" });
  expect(await within(history).findByRole("columnheader", { name: "操作人" })).toBeVisible();
  expect(within(history).getByText("审核退回")).toBeVisible();
  expect(within(history).getByText("财务交接完成")).toBeVisible();
  expect(within(history).getByText("报价变更")).toBeVisible();
  expect(within(history).getByText("王审核")).toBeVisible();
  expect(within(history).getAllByText("未知")).toHaveLength(2);
  expect(within(history).queryByText("HANDOFF", { exact: true })).not.toBeInTheDocument();
  expect(within(history).queryByText("RETURN", { exact: true })).not.toBeInTheDocument();
});
it("filters acceptance workbench with server-wide counts and opens the project picker", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/acceptances") ? { count: 1, summary: { ALL: 40, SUBMITTED: 30, NEEDS_CHANGES: 5, ACCEPTED: 5 }, items: [batch] } : { count: 0, items: [] }));
  render(<AcceptancePage navigate={vi.fn()} canCreate />);
  expect(await screen.findByLabelText("待审核数量")).toHaveTextContent("30");
  fireEvent.click(screen.getByRole("tab", { name: "待修改" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("/acceptances"), expect.objectContaining({ params: { query: expect.objectContaining({ stage: "CHANGES", offset: 0 }) }, signal: expect.any(AbortSignal) })));
  fireEvent.click(screen.getByRole("button", { name: "发起验收" }));
  const picker = await screen.findByRole("dialog");
  expect(within(picker).getByText("选择验收项目")).toBeInTheDocument();
  expect(within(picker).getByRole("combobox", { name: "项目" })).toBeInTheDocument();
});

it("keeps permission-filtered financial status in the new full-page acceptance detail", async () => {
  const detail = { ...batch, workflow_version: 2, status: "PROCESSING", can_confirm: false, invoice_status: "HIDDEN", receipt_status: "PARTIAL", billing_error_code: "HANDOFF_FAILED" };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{acceptance_id}") ? detail : { count: 1, items: [detail], summary: { ALL: 1 } }));
  render(<AcceptancePage navigate={vi.fn()} canCreate={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const screenDetail = screen.getByRole("region", { name: "验收详情" });
  expect(await within(screenDetail).findByText("交接失败，请重试")).toBeInTheDocument();
  expect(within(screenDetail).getByText("无权查看")).toBeInTheDocument();
  expect(within(screenDetail).getByText("部分到账")).toBeInTheDocument();
  expect(within(screenDetail).queryByText("客户确认日期")).not.toBeInTheDocument();
});

it("explains an inactive customer on acceptance detail", async () => {
  const detail = { ...batch, workflow_version: 2, status: "PROCESSING", billing_error_code: "CUSTOMER_INACTIVE" };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{acceptance_id}") ? detail : { count: 1, items: [detail], summary: { ALL: 1 } }));
  render(<AcceptancePage navigate={vi.fn()} canCreate={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(await within(screen.getByRole("region", { name: "验收详情" })).findByText("客户已停用，请启用后重试财务交接")).toBeInTheDocument();
});
it("requires customer evidence and confirmation date before posting", async () => {
  const changed = vi.fn(); post.mockResolvedValue(ok(batch));
  render(<AcceptanceActions batch={batch} onChanged={changed} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByText("登记客户确认"));
  fireEvent.click(screen.getByRole("button", { name: "确 认" }));
  await waitFor(() => expect(screen.getByLabelText("客户确认凭证链接")).toHaveAttribute("aria-invalid", "true"));
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("客户确认凭证链接"), { target: { value: "https://example.com/acceptance" } });
  fillDateInput(screen.getByLabelText("客户确认日期"), "2026-09-30");
  fireEvent.click(screen.getByRole("button", { name: "确 认" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(post).toHaveBeenCalledWith(expect.stringContaining("/confirm"), expect.objectContaining({ body: { version: 4, accepted: true, evidence_url: "https://example.com/acceptance", confirmed_on: "2026-09-30", reason: "" } }));
});
it("clears loaded acceptance records when submit loses permission", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok({ count: 1, items: path.endsWith("/acceptances") ? [{ ...batch, can_confirm: false, can_submit: true }] : [] })));
  post.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  render(<AcceptancePage navigate={vi.fn()} canCreate={false} />);
  await screen.findByText("音频第二批"); fireEvent.click(screen.getByText("提交验收"));
  await screen.findByText("当前无权访问或记录不存在，已清除页面资料。");
  expect(screen.queryByText("音频第二批")).not.toBeInTheDocument();
});
it("reloads acceptance records after submit", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok({ count: 1, items: path.endsWith("/acceptances") ? [{ ...batch, can_confirm: false, can_submit: true }] : [] })));
  post.mockResolvedValue(ok(batch)); render(<AcceptancePage navigate={vi.fn()} canCreate={false} />);
  fireEvent.click(await screen.findByText("提交验收"));
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith("/acceptances"))).toHaveLength(2));
});
it("does not expose invoice writes to read-only finance users", async () => {
  render(<InvoiceLedger canManage={false} />); fireEvent.click(screen.getByRole("tab", { name: "真实发票" })); await screen.findByRole("columnheader", { name: "发票号码" });
  expect(screen.queryByText("登记发票")).not.toBeInTheDocument();
});
it("requires reversal reason and sends version with evidence", async () => {
  const changed = vi.fn(); post.mockResolvedValue(ok({})); render(<ReverseButton kind="invoice" id={9} version={3} onChanged={changed} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "冲 销" })); fireEvent.click(screen.getByText("确认冲销"));
  await screen.findByText("请填写冲销原因"); expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("冲销原因"), { target: { value: "号码录入错误" } });
  fireEvent.change(screen.getByLabelText("冲销凭证链接"), { target: { value: "https://example.com/reversal" } });
  fireEvent.click(screen.getByText("确认冲销")); await waitFor(() => expect(changed).toHaveBeenCalledOnce());
});

it("allows allocating an existing advance to paginated same-project receivables", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ id: 22, label: "INV-22 · 首批 · 到期 2026-09-30", outstanding_amount: "200.00" }] }));
  post.mockResolvedValue(ok({})); const changed = vi.fn();
  const receipt = { source_kind: "BANK_RECEIPT", id: 6, project_id: 3, project_name: "项目", currency: "CNY" as const, amount: "100.00", status: "POSTED", version: 2, evidence_url: "https://example.com", reason: "", reversal_evidence_url: "", can_reverse: true, reference: "R-1", received_on: "2026-09-30", unallocated_amount: "100.00", can_allocate: true, allocations: [] };
  render(<FinanceEditor kind="receipt" receipt={receipt} onChanged={changed} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByText("分配预收款")); fireEvent.click(screen.getByText("添加分配"));
  const source = await screen.findByRole("combobox", { name: "应收款" });
  fireEvent.mouseDown(source); fireEvent.click(await screen.findByText("INV-22 · 首批 · 到期 2026-09-30 · 待收 CNY 200.00"));
  fireEvent.change(screen.getByLabelText("本次分配金额（CNY）"), { target: { value: "120.00" } });
  fireEvent.click(screen.getByRole("button", { name: "保 存" }));
  await screen.findByText("分配合计不能超过可用收款金额"); expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("本次分配金额（CNY）"), { target: { value: "50.00" } });
  fireEvent.click(screen.getByRole("button", { name: "保 存" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(post).toHaveBeenCalledWith(expect.stringContaining("/allocate"), expect.objectContaining({ body: { version: 2, allocations: [{ receivable_id: 22, amount: "50.00" }] } }));
});
