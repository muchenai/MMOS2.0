import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { fillDateInput } from "../../test/dateInput";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { App } from "../../app/App";
import { projectFixture } from "../../test/fixtures";
import { finishModalClose } from "../../test/finishModalClose";
import { AcceptanceActions } from "./AcceptanceActions";
import { AcceptanceTable } from "./AcceptancePage";
import { FinanceEditor, ReverseButton } from "./FinanceEditor";
import { ProjectFinance } from "./ProjectFinance";
import { InvoiceLedger, ReceiptList } from "./FinanceLedgers";
import { InvoiceRecordPage, ReceiptRecordPage } from "./FinancialRecordPage";
import { SourceSelect } from "./SourceSelect";
import { ProjectDetail } from "../projects/ProjectDetail";
import { ApiError, result as apiResult } from "../projects/api";
import BusinessPages from "../projects/BusinessPages";
import type { Acceptance, Invoice, Receipt } from "./api";
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { moneyRules } from "./validation";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: vi.fn() }, AUTH_EXPIRED_EVENT: "erp:auth-expired" }));
const ok = (data: unknown) => ({ data, response: new Response() });
const batch: Acceptance = { flow_revision: 1,
  workflow_version: 1, recorded_by_name: "合成人员", evidence_file_name: "", acceptance_file_name: "",
  acceptance_url: "", billing_error_code: "", can_retry_billing: false, can_withdraw: false,
  quantity_description: "", remarks: "", invoice_status: "HIDDEN", receipt_status: "HIDDEN",
  acceptance_id: 1, project_id: 7, project_code: "P7", project_name: "验收项目", project_status: "ACCEPTING",
  sequence: 1, title: "首批", delivery_scope: "私有范围", amount: "100.00", material_url: "", is_final: true,
  status: "SUBMITTED", version: 2, submission_number: 1, evidence_url: "", confirmed_on: null, recorded_by_id: 1,
  created_at: "2026-10-08T00:00:00Z", updated_at: "2026-10-08T00:00:00Z", revisions: [],
  can_edit: false, can_submit: false, can_review: false, can_approve: false, can_return: false,
  can_confirm: false, can_customer_return: false, can_void: false, can_view_history: false,
};
const receipt: Receipt = {
  source_kind: "BANK_RECEIPT",
  id: 3, project_id: 7, project_name: "验收项目", currency: "CNY", amount: "100.00", status: "POSTED", version: 2,
  evidence_url: "", reason: "", reversal_evidence_url: "", reference: "R3", received_on: "2026-10-08",
  unallocated_amount: "100.00", can_allocate: false, can_reverse: false, allocations: [],
};
beforeEach(() => { vi.clearAllMocks(); window.history.replaceState(null, "", "/"); get.mockResolvedValue(ok({ count: 0, items: [] })); post.mockResolvedValue(ok(batch)); });

it.each(["OPERATING", "PAUSED"] as const)("V2 project %s permits scoped creation without loading a forbidden acceptance list", async (status) => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith("{project_id}") ? ok({ ...projectFixture, commercial_workflow_version: 2, status, can_view_acceptance: false, can_create_acceptance: true }) : { error: { detail: "无权限" }, response: new Response(null, { status: 403 }) }));
  render(<AppProviders><ProjectDetail id={7} section="acceptances" manageAll={false} navigate={vi.fn()} capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.create_acceptance": true } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增验收批次" }));
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/api/v1/annotation-projects/projects/{project_id}"]);
  expect(screen.queryByRole("button", { name: "提交验收" })).not.toBeInTheDocument();
});

it("prefills current project execution plan without finance or quotation detail reads", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/personnel") ? [] : { ...projectFixture, commercial_workflow_version: 2, status: "ESTABLISHED", lifecycle_actions: ["UPDATE_PLAN"], execution_plan: "已有执行计划" }));
  render(<AppProviders><ProjectDetail id={7} section="stages" stageKey="execution" manageAll={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: /生命周期与风险/ }));
  fireEvent.click(await screen.findByRole("button", { name: "补充执行计划" }));
  expect(screen.getByLabelText("执行计划")).toHaveValue("已有执行计划");
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/api/v1/annotation-projects/projects/{project_id}"]);
});

it("does not offer acceptance creation on an ungranted project despite functional capability", async () => {
  get.mockResolvedValue(ok({ ...projectFixture, status: "OPERATING", can_view_acceptance: false, can_create_acceptance: false }));
  render(<AppProviders><ProjectDetail id={7} section="acceptances" manageAll={false} navigate={vi.fn()} capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.create_acceptance": true } }} /></AppProviders>);
  await screen.findByRole("heading", { name: projectFixture.project_name });
  expect(screen.queryByRole("button", { name: "新增验收批次" })).not.toBeInTheDocument();
});

it.each([
  ["PAUSE", "pause_project_execution", "项目暂停"],
  ["RESUME", "resume_project_execution", "项目恢复"],
  ["UPDATE_PLAN", "update_project_execution_plan", "补充执行计划"],
])("uses the independent %s lifecycle capability and object action", async (action, code, label) => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/personnel") ? [] : { ...projectFixture, commercial_workflow_version: 2, status: action === "PAUSE" ? "OPERATING" : action === "RESUME" ? "PAUSED" : "ESTABLISHED", lifecycle_actions: [action] }));
  render(<AppProviders><ProjectDetail id={7} section="stages" stageKey="execution" manageAll={false} navigate={vi.fn()} capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, [`annotation.${code}`]: true } }} /></AppProviders>);
  if (action === "PAUSE" || action === "RESUME") {
    fireEvent.click(await screen.findByRole("button", { name: "更多操作" }));
    expect(await screen.findByRole("menuitem", { name: label })).toBeInTheDocument();
  } else {
    fireEvent.click(await screen.findByRole("tab", { name: /生命周期与风险/ }));
    expect(await screen.findByRole("button", { name: label })).toBeInTheDocument();
  }
});

it("offers only internal return when approve is denied despite union can_review", async () => {
  render(<AppProviders><AcceptanceActions batch={{ ...batch, can_review: true, can_return: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("button", { name: "内部审核通过" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "内部审核退回" }));
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(screen.getByLabelText("说明 / 退回原因")).toHaveAttribute("maxlength", "1000");
  expect(screen.getByText("0 / 1000")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("说明 / 退回原因"), { target: { value: "补充交付" } });
  expect(screen.getByText("4 / 1000")).toBeInTheDocument();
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
  render(<AcceptanceTable items={[{ ...batch, revisions: [{ id: 1, action: "CREATE", reason: "隐藏修订原因", recorded_at: "2026-10-08", recorded_by_id: 1, recorded_by_name: "合成人员", before: {}, after: {} }] }]} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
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
  const dialog = screen.getByRole("dialog");
  view.rerender(<AppProviders><AcceptanceActions {...props} batch={batch} /></AppProviders>);
  await finishModalClose(dialog);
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
  const dialog = screen.getByRole("dialog");
  view.rerender(<FinanceEditor {...props} canAllocate={false} />);
  await finishModalClose(dialog);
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
  render(<InvoiceLedger canManage={false} projectId={7} embedded />);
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
  get.mockResolvedValue(ok({ ...receipt, allocations: [{ id: 4, receivable_id: 5, invoice_no: "INV5", batch_title: "首批", amount: "10.00", status: "POSTED", version: 1, reason: "", evidence_url: "", can_reverse: true }] }));
  render(<AppProviders><ReceiptRecordPage id={3} capabilities={{ ...EMPTY_CAPABILITIES, permissions_mode: "LEGACY" }} navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole("button", { name: /^冲\s*销$/ });
  expect(screen.queryByRole("button", { name: "分配预收款" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记收款" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /^冲\s*销$/ }));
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
  get.mockImplementation(async (path: string) => ok(path.endsWith("/personnel") ? [] : { ...projectFixture, project_id: 7, status: "ESTABLISHED", lifecycle_actions: ["START"] }));
  render(<AppProviders><ProjectDetail id={7} manageAll={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: /生命周期与风险/ }));
  expect(await screen.findByRole("button", { name: "开始执行" })).toBeInTheDocument();
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/api/v1/annotation-projects/projects/{project_id}"]);
});

it("create-only acceptance route loads no batch list or drawer", async () => {
  render(<AppProviders><BusinessPages path="/acceptances" capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.create_acceptance": true } }} navigate={vi.fn()} userId={1} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "发起验收" })).toBeInTheDocument();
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

it.each([false, true])("denied ledger clears parent/private data and refreshes authority once without remounting (prior denial=%s)", async (priorDenial) => {
  if (priorDenial) await expect(apiResult(Promise.resolve({ response: new Response(null, { status: 403 }) }))).rejects.toBeInstanceOf(ApiError);
  // result() broadcasts on the next timer turn, even after its owner unmounts.
  // Drain earlier notifications before measuring this mounted view's denial.
  await act(async () => { await new Promise<void>((resolve) => window.setTimeout(resolve, 0)); });
  const refreshed = vi.fn(); window.addEventListener(PERMISSIONS_CHANGED_EVENT, refreshed);
  try {
    get.mockImplementation((path: string) => Promise.resolve(path.endsWith("{project_id}") ? ok({ ...projectFixture, project_name: "私有项目", can_view_settlement_invoice: true }) : { error: { detail: "无权限" }, response: new Response(null, { status: 403 }) }));
    render(<AppProviders><ProjectDetail id={1} section="finance" manageAll={false} navigate={vi.fn()} /></AppProviders>);
    await screen.findByText("当前无权访问或记录不存在，已清除页面资料。");
    await waitFor(() => expect(screen.queryByText("私有项目")).not.toBeInTheDocument());
    await waitFor(() => expect(refreshed).toHaveBeenCalledTimes(1));
    await act(async () => { await new Promise<void>((resolve) => window.setTimeout(resolve, 0)); });
    expect(refreshed).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledTimes(2);
  } finally { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refreshed); }
});

it("marks the finance parent denied before the permission notification timer runs", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  const refreshed = vi.fn();
  window.addEventListener(PERMISSIONS_CHANGED_EVENT, refreshed);
  let rejectLedger!: () => void;
  get.mockImplementation((path: string) => path.endsWith("{project_id}")
    ? Promise.resolve(ok({ ...projectFixture, project_name: "私有项目", can_view_settlement_invoice: true }))
    : new Promise((resolve) => { rejectLedger = () => resolve({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) }); }));
  const view = render(<AppProviders><ProjectDetail id={1} section="finance" manageAll={false} navigate={vi.fn()} /></AppProviders>);
  try {
    await act(async () => {});
    expect(get).toHaveBeenCalledTimes(2);
    await act(async () => { rejectLedger(); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.queryByText("私有项目")).not.toBeInTheDocument();
    expect(refreshed).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledTimes(2);
  } finally {
    view.unmount();
    vi.clearAllTimers();
    vi.useRealTimers();
    window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refreshed);
  }
});

const invoice: Invoice = { id: 9, project_id: 7, project_name: "验收项目", invoice_no: "I9", issued_on: "2026-10-08", amount: "10.00", status: "POSTED", currency: "CNY", version: 2, evidence_url: "", reason: "", reversal_evidence_url: "", can_reverse: true, allocations: [], invoice_file_id: null, invoice_file_name: "", invoice_type: "", invoice_serial_number: "", unit_price_source: "", is_tax_inclusive: true, tax_rate: null, net_amount: null, tax_amount: null, confirmed_at: null, can_view_receipts: false, confirmed_by_name: "" };
it("shows the confirmed invoice file and registered facts on its standalone detail page", async () => {
  get.mockResolvedValue(ok({ ...invoice, status: "ISSUED", invoice_file_id: 42, invoice_file_name: "invoice.pdf", invoice_type: "专票", is_tax_inclusive: null, tax_rate: "6.00", net_amount: "9.43", tax_amount: "0.57" }));
  render(<AppProviders><InvoiceRecordPage id={9} capabilities={EMPTY_CAPABILITIES} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("link", { name: "invoice.pdf" })).toHaveAttribute("href", "/api/v1/integrations/files/42/download");
  expect(screen.getByText("专票")).toBeInTheDocument();
  expect(screen.getByText("6.00%")).toBeInTheDocument();
  expect(screen.getAllByText("待补充").length).toBeGreaterThan(0);
});

it("ignores a superseded invoice denial when its transport completes after abort", async () => {
  let rejectOld!: () => void;
  get.mockResolvedValue(ok({ count: 1, items: [{ ...invoice, invoice_no: "当前项目发票" }] }));
  get.mockImplementationOnce(() => new Promise((resolve) => { rejectOld = () => resolve({ response: new Response(null, { status: 403 }) }); }));
  const denied = vi.fn();
  const view = render(<InvoiceLedger embedded canManage={false} projectId={7} onDenied={denied} />);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  expect(get.mock.calls[0][1].signal.aborted).toBe(false);
  view.rerender(<InvoiceLedger embedded canManage={false} projectId={8} onDenied={denied} />);
  await screen.findByText("当前项目发票");
  expect(get.mock.calls[0][1].signal.aborted).toBe(true);
  await act(async () => { rejectOld(); await new Promise<void>((resolve) => window.setTimeout(resolve, 0)); });
  expect(denied).not.toHaveBeenCalled();
  expect(screen.getByText("当前项目发票")).toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(2);
});

const allocation = { id: 4, receivable_id: 5, invoice_no: "INV5", batch_title: "首批", amount: "10.00", status: "POSTED", version: 1, reason: "", evidence_url: "", can_reverse: true };
async function mountAuthorityRoute(path: string, operations: Record<string, boolean>, rows: { batch?: Acceptance; receipt?: Receipt; receipts?: () => unknown } = {}) {
  let currentOperations = operations;
  let capabilityReads = 0;
  get.mockImplementation(async (endpoint: string) => {
    if (endpoint.endsWith("/session")) return ok({ authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "测试", employee_no: "E1", permissions: [] } });
    if (endpoint.endsWith("/capabilities")) { capabilityReads++; return ok({ ...EMPTY_CAPABILITIES, operations: { ...currentOperations } }); }
    if (endpoint.endsWith("{project_id}")) return ok({ ...projectFixture, project_id: 7, status: "OPERATING", can_view_acceptance: true, can_view_settlement_receipt: true });
    if (endpoint.endsWith("/acceptances")) return ok({ count: 1, items: [rows.batch ?? batch] });
    if (endpoint.endsWith("/invoices")) return ok({ count: 1, items: [invoice] });
    if (endpoint.endsWith("/invoices/{invoice_id}")) return ok(invoice);
    if (endpoint.endsWith("/receipts/{receipt_id}")) return rows.receipts ? rows.receipts() : ok(rows.receipt ?? receipt);
    if (endpoint.endsWith("/receipts")) return rows.receipts ? rows.receipts() : ok({ count: 1, items: [rows.receipt ?? receipt] });
    if (endpoint.endsWith("/allocation-options")) return ok({ count: 1, items: [{ id: 5, label: "发票5 · 首批", outstanding_amount: "10.00" }] });
    return ok({ count: 0, items: [] });
  });
  window.history.replaceState(null, "", path);
  render(<AppProviders><App /></AppProviders>);
  const header = await screen.findByRole("columnheader", { name: path === "/invoices" ? "发票号码" : path.includes("acceptances") ? "名称" : "流水号" }, { timeout: 10000 });
  return {
    table: header.closest("table")!,
    capabilityReads: () => capabilityReads,
    refresh: (next: Record<string, boolean> = currentOperations) => { currentOperations = next; fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT)); },
  };
}

it.each([
  ["/receipts", "annotation.allocate_settlement_receipt", "分配预收款"],
  ["/projects/7/finance", "annotation.allocate_settlement_receipt", "分配预收款"],
  ["/invoices", "annotation.reverse_settlement_invoice", "冲销"],
  ["/receipts", "annotation.reverse_settlement_receipt", "冲销"],
  ["/receipts", "annotation.reverse_settlement_allocation", "冲销"],
])("revokes %s %s through the mounted app despite unchanged financial row flags", async (path, operation, button) => {
  const operations = { "annotation.view_project": true, "annotation.view_settlement_receipt": true, "annotation.view_settlement_invoice": true, [operation]: true };
  const retainedReceipt = { ...receipt, can_allocate: operation === "annotation.allocate_settlement_receipt", can_reverse: operation === "annotation.reverse_settlement_receipt", allocations: operation === "annotation.reverse_settlement_allocation" ? [allocation] : [] };
  const app = await mountAuthorityRoute(path, operations, { receipt: retainedReceipt });
  let ledger = within(app.table);
  if (operation === "annotation.reverse_settlement_allocation") {
    fireEvent.click(await ledger.findByRole("button", { name: "查看详情" }));
    await waitFor(() => expect(window.location.pathname).toBe("/receipts/3"));
    await screen.findByRole("button", { name: "返回收款列表" }, { timeout: 10000 });
    ledger = within(document.body);
  }
  fireEvent.click(await ledger.findByRole("button", { name: button === "冲销" ? /^冲\s*销$/ : button }));
  const dialog = within(screen.getByRole("button", { name: button === "冲销" ? "确认冲销" : /^保\s*存$/ }).closest('[role="dialog"]')!);
  if (button === "冲销") {
    fireEvent.change(dialog.getByLabelText("冲销原因"), { target: { value: "撤权测试" } });
    fireEvent.change(dialog.getByLabelText("冲销凭证链接"), { target: { value: "https://example.com/evidence" } });
  } else {
    fireEvent.click(dialog.getByText("添加分配"));
    fireEvent.mouseDown(dialog.getByLabelText("应收款"));
    fireEvent.click(await screen.findByText("发票5 · 首批 · 待收 CNY 10.00"));
    fireEvent.change(dialog.getByLabelText("本次分配金额（CNY）"), { target: { value: "10.00" } });
  }
  const submit = dialog.getByRole("button", { name: button === "冲销" ? "确认冲销" : /^保\s*存$/ });
  app.refresh({ ...operations, [operation]: false });
  await waitFor(() => expect(app.capabilityReads()).toBe(2));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  if (operation === "annotation.reverse_settlement_allocation") {
    await screen.findByRole("button", { name: "返回收款列表" });
    await screen.findByText("INV5");
  } else {
    await screen.findByRole("columnheader", { name: path === "/invoices" ? "发票号码" : "流水号" });
  }
  expect(screen.queryByRole("button", { name: button === "冲销" ? /^冲\s*销$/ : button })).not.toBeInTheDocument();
  fireEvent.click(submit);
  expect(post).not.toHaveBeenCalled();
  expect(window.location.pathname).toBe(operation === "annotation.reverse_settlement_allocation" ? "/receipts/3" : path);
});

it.each([
  ["annotation.approve_acceptance", "can_approve", "内部审核通过"],
  ["annotation.return_acceptance", "can_return", "内部审核退回"],
  ["annotation.confirm_acceptance", "can_confirm", "登记客户确认"],
  ["annotation.return_customer_acceptance", "can_customer_return", "登记客户退回"],
] as const)("revokes %s through the mounted acceptance parent despite an unchanged batch", async (operation, flag, label) => {
  const operations = { "annotation.view_project": true, "annotation.view_acceptance": true, [operation]: true };
  const retainedBatch: Acceptance = { ...batch, status: flag === "can_confirm" || flag === "can_customer_return" ? "INTERNAL_APPROVED" : "SUBMITTED", can_review: flag === "can_approve" || flag === "can_return", [flag]: true };
  const app = await mountAuthorityRoute("/acceptances", operations, { batch: retainedBatch });
  fireEvent.click(await screen.findByRole("button", { name: label }));
  fireEvent.change(screen.getByLabelText("说明 / 退回原因"), { target: { value: "撤权测试" } });
  if (flag === "can_confirm") {
    fireEvent.change(screen.getByLabelText("客户确认凭证链接"), { target: { value: "https://example.com/confirmation" } });
    fillDateInput(screen.getByLabelText("客户确认日期"), "2026-10-08");
  }
  const submit = screen.getByRole("button", { name: /^确\s*认$/ });
  app.refresh({ ...operations, [operation]: false });
  await waitFor(() => expect(app.capabilityReads()).toBe(2));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await screen.findByText("首批");
  expect(screen.queryByRole("button", { name: label })).not.toBeInTheDocument();
  fireEvent.click(submit);
  expect(post).not.toHaveBeenCalled();
});

it.each(["/acceptances", "/projects/7/acceptances"])("revokes history through %s while retaining acceptance read and unchanged revisions", async (path) => {
  const operations = { "annotation.view_project": true, "annotation.view_acceptance": true, "annotation.view_acceptance_history": true };
  const retainedBatch = { ...batch, can_view_history: true, revisions: [{ id: 1, action: "CREATE", reason: "私有修订", recorded_at: "2026-10-08", recorded_by_id: 1, recorded_by_name: "合成人员", before: {}, after: {} }] };
  const app = await mountAuthorityRoute(path, operations, { batch: retainedBatch });
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(screen.getByText("私有修订")).toBeInTheDocument();
  app.refresh({ ...operations, "annotation.view_acceptance_history": false });
  await waitFor(() => expect(app.capabilityReads()).toBe(2));
  await waitFor(() => expect(screen.queryByText("私有修订")).not.toBeInTheDocument());
  await screen.findByText("首批");
  if (!screen.queryByRole("dialog")) fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  expect(screen.queryByText("私有修订")).not.toBeInTheDocument();
  expect(screen.getByText("私有范围")).toBeInTheDocument();
  expect(retainedBatch.revisions).toHaveLength(1);
  expect(post).not.toHaveBeenCalled();
});

it("rechecks unchanged operation scopes, closes loading confirmation and ignores a late old receipt response", async () => {
  const operations = { "annotation.view_project": true, "annotation.view_settlement_receipt": true, "annotation.allocate_settlement_receipt": true };
  let receiptReads = 0;
  let resolveOld!: (value: ReturnType<typeof ok>) => void;
  const oldResponse = new Promise<ReturnType<typeof ok>>((resolve) => { resolveOld = resolve; });
  const app = await mountAuthorityRoute("/receipts", operations, { receipts: () => {
    receiptReads++;
    return receiptReads === 2 ? oldResponse : ok({ count: 1, items: [{ ...receipt, can_allocate: receiptReads === 1 }] });
  } });
  fireEvent.click(await screen.findByRole("button", { name: "分配预收款" }));
  const submit = screen.getByRole("button", { name: /^保\s*存$/ });
  app.refresh();
  await waitFor(() => expect(receiptReads).toBe(2));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.queryByText("R3")).not.toBeInTheDocument();
  fireEvent.click(submit);
  expect(post).not.toHaveBeenCalled();
  app.refresh();
  await waitFor(() => expect(receiptReads).toBe(3));
  await screen.findByText("R3");
  await act(async () => { resolveOld(ok({ count: 1, items: [{ ...receipt, reference: "旧响应不得恢复", can_allocate: true }] })); });
  expect(screen.queryByText("旧响应不得恢复")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "分配预收款" })).not.toBeInTheDocument();
  expect(app.capabilityReads()).toBe(3);
});

it("does not reload a denied mounted ledger when its 403 refresh returns unchanged operations", async () => {
  const operations = { "annotation.view_project": true, "annotation.view_settlement_receipt": true, "annotation.reverse_settlement_receipt": true };
  const app = await mountAuthorityRoute("/receipts", operations, { receipt: { ...receipt, can_reverse: true } });
  post.mockResolvedValue({ error: { detail: "已撤权" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(await screen.findByRole("button", { name: /^冲\s*销$/ }));
  fireEvent.change(screen.getByLabelText("冲销原因"), { target: { value: "重新核对" } });
  fireEvent.change(screen.getByLabelText("冲销凭证链接"), { target: { value: "https://example.com/evidence" } });
  fireEvent.click(screen.getByRole("button", { name: "确认冲销" }));
  await screen.findByText("当前无权访问或记录不存在，已清除页面资料。");
  await waitFor(() => expect(app.capabilityReads()).toBe(2));
  expect(screen.queryByText("R3")).not.toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/receipts"))).toHaveLength(1);
  expect(post).toHaveBeenCalledTimes(1);
});

it("blocks deferred real form completion after mounted allocation authority refresh unmounts the editor", async () => {
  const operations = { "annotation.view_project": true, "annotation.view_settlement_receipt": true, "annotation.allocate_settlement_receipt": true };
  const moneyRule = moneyRules.find((rule) => rule.validator)!;
  const validateMoney = moneyRule.validator!;
  let deferValidation = false;
  let validationStarted = false;
  let validationCompleted = false;
  let releaseValidation!: () => void;
  const validationGate = new Promise<void>((resolve) => { releaseValidation = resolve; });
  const validator = vi.spyOn(moneyRule, "validator").mockImplementation(async (rule, value) => {
    await validateMoney(rule, value);
    if (deferValidation) {
      validationStarted = true;
      await validationGate;
      validationCompleted = true;
    }
  });
  try {
    const app = await mountAuthorityRoute("/receipts", operations, { receipt: { ...receipt, can_allocate: true } });
    fireEvent.click(screen.getByRole("button", { name: "分配预收款" }));
    fireEvent.click(screen.getByText("添加分配"));
    fireEvent.mouseDown(screen.getByLabelText("应收款"));
    fireEvent.click(await screen.findByText("发票5 · 首批 · 待收 CNY 10.00"));
    fireEvent.change(screen.getByLabelText("本次分配金额（CNY）"), { target: { value: "10.00" } });
    await waitFor(() => expect(validator).toHaveBeenCalled());
    deferValidation = true;
    fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
    await waitFor(() => expect(validationStarted).toBe(true));
    expect(post).not.toHaveBeenCalled();
    app.refresh({ ...operations, "annotation.allocate_settlement_receipt": false });
    await waitFor(() => expect(app.capabilityReads()).toBe(2));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await screen.findByText("R3");
    expect(screen.queryByRole("button", { name: "分配预收款" })).not.toBeInTheDocument();
    expect(validationCompleted).toBe(false);
    expect(post).not.toHaveBeenCalled();
    await act(async () => { releaseValidation(); await validationGate; await new Promise<void>((resolve) => setTimeout(resolve, 0)); });
    expect(validationCompleted).toBe(true);
    expect(post).not.toHaveBeenCalled();
  } finally {
    releaseValidation();
    validator.mockRestore();
  }
});

it("propagates invoice denial once before the global permission event", async () => {
  const order: string[] = [];
  const denied = vi.fn(() => order.push("parent denied"));
  const refreshed = () => order.push("global refresh");
  window.addEventListener(PERMISSIONS_CHANGED_EVENT, refreshed);
  try {
    get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
    render(<InvoiceLedger embedded projectId={7} canManage={false} onDenied={denied} />);
    await waitFor(() => expect(order).toEqual(["parent denied", "global refresh"]));
    expect(denied).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledTimes(1);
  } finally { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refreshed); }
});


it("navigates to an invoice detail page from its named action without retaining a drawer", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [invoice] }));
  const navigate = vi.fn();
  render(<AppProviders><InvoiceLedger embedded canManage={false} projectId={7} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(navigate).toHaveBeenCalledOnce();
  expect(navigate.mock.calls[0][0]).toMatch(/^\/invoices\/9(?:\?|$)/);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("navigates to receipt detail from its named action without creating financial records", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [receipt] }));
  const navigate = vi.fn();
  render(<AppProviders><ReceiptList canRecord={false} projectId={7} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(navigate).toHaveBeenCalledOnce();
  expect(navigate.mock.calls[0][0]).toMatch(/^\/receipts\/3(?:\?|$)/);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
