import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { projectFixture } from "../../test/fixtures";
import { AcceptanceActions } from "./AcceptanceActions";
import { AcceptanceTable } from "./AcceptancePage";
import { FinanceEditor, ReverseButton } from "./FinanceEditor";
import { ProjectFinance } from "./ProjectFinance";
import { InvoiceLedger, ReceiptList } from "./FinanceLedgers";
import { SourceSelect } from "./SourceSelect";
import { ProjectDetail } from "../projects/ProjectDetail";
import BusinessPages from "../projects/BusinessPages";
import type { Acceptance, Receipt } from "./api";
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: vi.fn() } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const batch: Acceptance = {
  acceptance_id: 1, project_id: 7, project_code: "P7", project_name: "验收项目", project_status: "ACCEPTING",
  sequence: 1, title: "首批", delivery_scope: "私有范围", amount: "100.00", material_url: "", is_final: true,
  status: "SUBMITTED", version: 2, submission_number: 1, evidence_url: "", confirmed_on: null, recorded_by_id: 1,
  created_at: "2026-10-08T00:00:00Z", updated_at: "2026-10-08T00:00:00Z", revisions: [],
  can_edit: false, can_submit: false, can_review: false, can_approve: false, can_return: false,
  can_confirm: false, can_customer_return: false, can_void: false, can_view_history: false,
};
const receipt: Receipt = {
  id: 3, project_id: 7, project_name: "验收项目", currency: "CNY", amount: "100.00", status: "POSTED", version: 2,
  evidence_url: "", reason: "", reversal_evidence_url: "", reference: "R3", received_on: "2026-10-08",
  unallocated_amount: "100.00", can_allocate: false, can_reverse: false, allocations: [],
};
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok({ count: 0, items: [] })); post.mockResolvedValue(ok(batch)); });

it("offers only internal return when approve is denied despite union can_review", async () => {
  render(<AppProviders><AcceptanceActions batch={{ ...batch, can_review: true, can_return: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("button", { name: "内部审核通过" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "内部审核退回" }));
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("说明 / 退回原因"), { target: { value: "补充交付" } });
  fireEvent.click(screen.getByRole("button", { name: /^确\s*认$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 2, approve: false, reason: "补充交付" } })));
});

it("offers only customer return without confirmation evidence or a positive choice", async () => {
  render(<AppProviders><AcceptanceActions batch={{ ...batch, status: "INTERNAL_APPROVED", can_customer_return: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("button", { name: "登记客户确认" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "登记客户退回" }));
  expect(screen.queryByLabelText("客户确认凭证链接")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("说明 / 退回原因"), { target: { value: "客户退回" } });
  fireEvent.click(screen.getByRole("button", { name: /^确\s*认$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/confirm"), expect.objectContaining({ body: { version: 2, accepted: false, evidence_url: "", confirmed_on: null, reason: "客户退回" } })));
});

it("does not render revisions when the acceptance has no history authority", () => {
  render(<AcceptanceTable items={[{ ...batch, revisions: [{ id: 1, action: "CREATE", reason: "隐藏修订原因", recorded_at: "2026-10-08", recorded_by_id: 1, before: {}, after: {} }] }]} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByText("查看详情"));
  expect(screen.getByRole("dialog")).toHaveTextContent("私有范围");
  expect(screen.queryByText("隐藏修订原因")).not.toBeInTheDocument();
  expect(screen.queryByRole("columnheader", { name: "动作" })).not.toBeInTheDocument();
});

it("does not reopen a revoked batch drawer when the batch becomes visible again", async () => {
  const props = { navigate: vi.fn(), onChanged: vi.fn(), onDenied: vi.fn() };
  const view = render(<AcceptanceTable {...props} items={[batch]} />);
  fireEvent.click(screen.getByText("查看详情"));
  view.rerender(<AcceptanceTable {...props} items={[]} />);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  view.rerender(<AcceptanceTable {...props} items={[batch]} />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("closes acceptance confirmation after its exact action is revoked", async () => {
  const props = { onChanged: vi.fn(), onDenied: vi.fn() };
  const view = render(<AppProviders><AcceptanceActions {...props} batch={{ ...batch, can_approve: true, can_review: true }} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "内部审核通过" }));
  view.rerender(<AppProviders><AcceptanceActions {...props} batch={batch} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it("receipt creation alone has no nested allocation inputs", () => {
  render(<FinanceEditor kind="receipt" projectId={7} canAllocate={false} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByText("登记收款"));
  expect(screen.queryByText("添加分配")).not.toBeInTheDocument();
  expect(screen.queryByText("分配预收款")).not.toBeInTheDocument();
  expect(screen.queryByText("冲销")).not.toBeInTheDocument();
});

it("closes receipt creation when nested allocation authority is revoked", async () => {
  const props = { kind: "receipt" as const, projectId: 7, onChanged: vi.fn(), onDenied: vi.fn() };
  const view = render(<FinanceEditor {...props} canAllocate />);
  fireEvent.click(screen.getByText("登记收款"));
  fireEvent.click(screen.getByText("添加分配"));
  view.rerender(<FinanceEditor {...props} canAllocate={false} />);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it("summary-only loads no ledgers and exposes no ledger tabs", async () => {
  get.mockResolvedValue(ok({ can_view_finance: true, invoice_status: "UNINVOICED", receipt_status: "UNPAID", batches: [], invoiced_amount: "23.45" }));
  render(<ProjectFinance projectId={7} permissions={{ ...projectFixture, can_view_settlement_summary: true }} />);
  await screen.findByText("23.45");
  expect(get).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("tab", { name: "开票台账" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "应收明细" })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "收款台账" })).not.toBeInTheDocument();
});

it("invoice-only loads the authorized ledger without requesting summary", async () => {
  render(<ProjectFinance projectId={7} permissions={{ ...projectFixture, can_view_settlement_invoice: true }} />);
  await screen.findByRole("columnheader", { name: "发票号码" });
  expect(get).toHaveBeenCalledTimes(1);
  expect(get.mock.calls[0][0]).toBe("/api/v1/annotation-projects/settlement/invoices");
  expect(screen.queryByRole("tab", { name: "分批进度" })).not.toBeInTheDocument();
});

it.each([
  ["can_view_settlement_receipt", "receipts", "流水号"],
  ["can_view_settlement_receivable", "receivables", "应收（CNY）"],
] as const)("loads only %s without any other financial reads", async (flag, endpoint, heading) => {
  render(<ProjectFinance projectId={7} permissions={{ ...projectFixture, [flag]: true }} />);
  await screen.findByRole("columnheader", { name: heading });
  expect(get).toHaveBeenCalledTimes(1);
  expect(get.mock.calls[0][0]).toBe(`/api/v1/annotation-projects/settlement/${endpoint}`);
});

it("does not preload a second authorized ledger before its tab is selected", async () => {
  render(<ProjectFinance projectId={7} permissions={{ ...projectFixture, can_view_settlement_invoice: true, can_view_settlement_receipt: true }} />);
  await screen.findByRole("columnheader", { name: "发票号码" });
  expect(get).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("tab", { name: "收款台账" }));
  await screen.findByRole("columnheader", { name: "流水号" });
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/api/v1/annotation-projects/settlement/invoices", "/api/v1/annotation-projects/settlement/receipts"]);
});

it("exposes a precisely permitted invoice reversal without invoice creation", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ id: 9, project_id: 7, project_name: "验收项目", invoice_no: "I9", issued_on: "2026-10-08", amount: "10.00", status: "POSTED", currency: "CNY", version: 2, evidence_url: "", reason: "", reversal_evidence_url: "", can_reverse: true, allocations: [] }] }));
  render(<InvoiceLedger canManage={false} projectId={7} />);
  expect(await screen.findByRole("button", { name: /^冲\s*销$/ })).toBeInTheDocument();
  expect(screen.queryByText("登记发票")).not.toBeInTheDocument();
});

it("closes an open reversal when that record's permission is revoked", async () => {
  const props = { kind: "receipt" as const, id: 3, version: 2, onChanged: vi.fn(), onDenied: vi.fn() };
  const view = render(<ReverseButton {...props} allowed />);
  fireEvent.click(screen.getByRole("button", { name: /^冲\s*销$/ }));
  view.rerender(<ReverseButton {...props} allowed={false} />);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it("receipt allocation reversal is independent from receipt reversal and creation", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...receipt, allocations: [{ id: 4, receivable_id: 5, invoice_no: "INV5", batch_title: "首批", amount: "10.00", status: "POSTED", version: 1, reason: "", evidence_url: "", can_reverse: true }] }] }));
  render(<ReceiptList canRecord={false} projectId={7} />);
  await screen.findByText("R3");
  expect(screen.queryByRole("button", { name: /^冲\s*销$/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Expand row" }));
  fireEvent.click(await screen.findByRole("button", { name: /^冲\s*销$/ }));
  fireEvent.change(screen.getByLabelText("冲销原因"), { target: { value: "重新分配" } });
  fireEvent.change(screen.getByLabelText("冲销凭证链接"), { target: { value: "https://example.com/reverse" } });
  fireEvent.click(screen.getByText("确认冲销"));
  await waitFor(() => expect(post.mock.calls[0][0]).toBe("/api/v1/annotation-projects/settlement/allocations/{allocation_id}/reverse"));
});

it("uses minimal invoice options rather than loading acceptance bodies", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ id: 8, sequence: 2, title: "第二批", available_amount: "12.00" }] }));
  render(<SourceSelect projectId={7} receipt={false} />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(get.mock.calls[0][0]).toBe("/api/v1/annotation-projects/settlement/invoice-options");
});

it("uses minimal allocation options without reading the receivable ledger", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ id: 5, label: "发票5 · 首批", outstanding_amount: "12.00" }] }));
  render(<SourceSelect projectId={7} receipt />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(get.mock.calls[0][0]).toBe("/api/v1/annotation-projects/settlement/allocation-options");
});

it("starts lifecycle on a project with no edit or finance permission", async () => {
  get.mockResolvedValue(ok({ ...projectFixture, project_id: 7, status: "ESTABLISHED", lifecycle_actions: ["START"] }));
  render(<AppProviders><ProjectDetail id={7} manageAll={false} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "开始执行" })).toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});

it("create-only acceptance route loads no batch list or drawer", async () => {
  render(<AppProviders><BusinessPages path="/acceptances" capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.create_acceptance": true } }} navigate={vi.fn()} userId={1} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "新增验收批次" })).toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/acceptances"))).toBe(false);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it.each(["/acceptances", "/invoices", "/receipts"])("rejects granular %s despite obsolete coarse grants", async (path) => {
  render(<BusinessPages path={path} capabilities={{ ...EMPTY_CAPABILITIES, can_edit_projects: true, can_view_settlement: true, can_manage_settlement: true, can_record_receipt: true, manage_all_projects: true, operations: { "annotation.view_project": true } }} navigate={vi.fn()} userId={1} />);
  expect(await screen.findByText("对象不存在或当前账号无权访问")).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it("shows denial for an unauthorized acceptance deep link without requesting batches", async () => {
  get.mockResolvedValue(ok(projectFixture));
  render(<ProjectDetail id={1} section="acceptances" manageAll={false} navigate={vi.fn()} />);
  expect(await screen.findByText("对象不存在或当前账号无权访问")).toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});

it("denied ledger clears parent/private data and refreshes authority once without remounting", async () => {
  const refreshed = vi.fn(); window.addEventListener(PERMISSIONS_CHANGED_EVENT, refreshed);
  try {
    get.mockImplementation((path: string) => Promise.resolve(path.endsWith("{project_id}") ? ok({ ...projectFixture, project_name: "私有项目", can_view_settlement_invoice: true }) : { error: { detail: "无权限" }, response: new Response(null, { status: 403 }) }));
    render(<AppProviders><ProjectDetail id={1} section="finance" manageAll={false} navigate={vi.fn()} /></AppProviders>);
    await screen.findByText("当前无权访问或记录不存在，已清除页面资料。");
    expect(screen.queryByText("私有项目")).not.toBeInTheDocument();
    expect(refreshed).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledTimes(2);
  } finally { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refreshed); }
});
