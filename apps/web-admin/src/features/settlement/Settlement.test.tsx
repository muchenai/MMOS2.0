import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ConfigProvider } from "antd";
import { beforeEach, expect, it, vi } from "vitest";
import { finishModalClose } from "../../test/finishModalClose";
import { AcceptancePage, AcceptanceTable } from "./AcceptancePage";
import { InvoiceLedger } from "./FinanceLedgers";
import { ReverseButton } from "./ReverseButton";
import { allocationReversalFacts, invoiceReversalFacts } from "./reversalFacts";
import type { Acceptance, Receipt } from "./api";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: vi.fn() } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const batch: Acceptance = { can_correct_tax: false, flow_revision: 1, acceptance_id: 1, project_id: 3, project_code: "P3", project_name: "验收项目", project_status: "ACCEPTING", sequence: 2, title: "音频第二批", delivery_scope: "100条", amount: "120.00", material_url: "", is_final: true, status: "INTERNAL_APPROVED", version: 4, submission_number: 2, evidence_url: "", confirmed_on: null, recorded_by_id: 1, recorded_by_name: "测试人员", evidence_file_name: "", acceptance_file_name: "", created_at: "2026-09-30T00:00:00Z", updated_at: "2026-09-30T00:00:00Z", can_edit: false, can_submit: false, can_review: false, can_approve: false, can_return: false, can_customer_return: true, can_view_history: true, can_confirm: true, can_void: false, revisions: [], workflow_version: 1, acceptance_url: "", billing_error_code: "", can_retry_billing: false, can_withdraw: false, quantity_description: "", remarks: "", invoice_status: "NOT_APPLICABLE", receipt_status: "NOT_APPLICABLE" };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok({ count: 0, items: [] })); });
it.each(["modal", "page"])("shows Chinese acceptance actions and recorded operators in the %s", async mode => {
  const detail = { ...batch, revisions: [
    { id: 1, action: "RETURN", reason: "补充资料", recorded_by_name: "王审核", recorded_by_id: 4, recorded_at: "2026-10-16T10:46:00Z", before: {}, after: {} },
    { id: 2, action: "HANDOFF", reason: "", recorded_by_name: "", recorded_by_id: 5, recorded_at: "2026-10-22T02:42:00Z", before: {}, after: {} },
    { id: 3, action: "QUOTATION_AMEND", reason: "修改报价", recorded_by_name: "姓名未维护", recorded_by_id: 6, recorded_at: "2026-10-22T03:42:00Z", before: {}, after: {} },
  ] };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{acceptance_id}") ? detail : { count: 1, items: [detail], summary: {} }));
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    {mode === "modal" ? <AcceptanceTable items={[detail]} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} /> : <AcceptancePage navigate={vi.fn()} canCreate={false} />}
  </ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const history = mode === "modal" ? await screen.findByRole("dialog") : await screen.findByRole("region", { name: "验收详情" });
  await waitFor(() => expect(within(history).getByRole("columnheader", { name: "操作人" })).toBeVisible());
  expect(within(history).getByText("审核退回")).toBeVisible();
  expect(within(history).getByText("财务交接完成")).toBeVisible();
  expect(within(history).getByText("报价变更")).toBeVisible();
  expect(within(history).getByText("王审核")).toBeVisible();
  expect(within(history).getAllByText("未知")).toHaveLength(2);
  expect(within(history).queryByText("HANDOFF", { exact: true })).not.toBeInTheDocument();
  expect(within(history).queryByText("RETURN", { exact: true })).not.toBeInTheDocument();
});
it("filters acceptance workbench by server stage and opens the project picker", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/acceptances") ? { count: 1, summary: { ALL: 40, SUBMITTED: 30, NEEDS_CHANGES: 5, ACCEPTED: 5 }, items: [batch] } : { count: 0, items: [] }));
  render(<AcceptancePage navigate={vi.fn()} canCreate />);
  // The workbench no longer shows summary count cards; stage tabs drive server-side filtering.
  fireEvent.click(await screen.findByRole("tab", { name: "待修改" }));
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
  expect(within(screenDetail).getByText("部分回款")).toBeInTheDocument();
  expect(within(screenDetail).queryByText("客户确认日期")).not.toBeInTheDocument();
});

it("explains an inactive customer on acceptance detail", async () => {
  const detail = { ...batch, workflow_version: 2, status: "PROCESSING", billing_error_code: "CUSTOMER_INACTIVE" };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{acceptance_id}") ? detail : { count: 1, items: [detail], summary: { ALL: 1 } }));
  render(<AcceptancePage navigate={vi.fn()} canCreate={false} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(await within(screen.getByRole("region", { name: "验收详情" })).findByText("客户已停用，请启用后重试财务交接")).toBeInTheDocument();
});
it("clears loaded acceptance records when submit loses permission", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok({ count: 1, items: path.endsWith("/acceptances") ? [{ ...batch, workflow_version: 2, status: "DRAFT", can_confirm: false, can_submit: true }] : [] })));
  post.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  render(<AcceptancePage navigate={vi.fn()} canCreate={false} />);
  await screen.findByText("音频第二批"); fireEvent.click(screen.getByText("提交验收"));
  await screen.findByText("当前无权访问或记录不存在，已清除页面资料。");
  expect(screen.queryByText("音频第二批")).not.toBeInTheDocument();
});
it("reloads acceptance records after submit", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok({ count: 1, items: path.endsWith("/acceptances") ? [{ ...batch, workflow_version: 2, status: "DRAFT", can_confirm: false, can_submit: true }] : [] })));
  post.mockResolvedValue(ok({ ...batch, workflow_version: 2 })); render(<AcceptancePage navigate={vi.fn()} canCreate={false} />);
  fireEvent.click(await screen.findByText("提交验收"));
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith("/acceptances"))).toHaveLength(2));
});
it("does not expose invoice writes to read-only finance users", async () => {
  render(<InvoiceLedger canManage={false} />); fireEvent.click(screen.getByRole("tab", { name: "发票" })); await screen.findByRole("columnheader", { name: "发票号码" });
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
const full = { read: "full" as const, editable: false, exportable: false };
const hidden = { read: "hidden" as const, editable: false, exportable: false };
it("names the invoice, its effect and hidden fields before an invoice reversal is confirmed", async () => {
  const facts = invoiceReversalFacts({ field_access: { invoice_no: full, issued_on: full, amount: hidden, project_name: full }, invoice_no: "INV-9", issued_on: "2026-12-01", amount: null, project_name: "演练项目" });
  render(<ReverseButton kind="invoice" id={9} version={3} facts={facts} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "冲 销" }));
  const dialog = within(await screen.findByRole("dialog", { name: "确认冲销发票" }));
  expect(dialog.getByText(/改为「已冲销」.*不可恢复/)).toBeInTheDocument();
  expect(dialog.getByText("INV-9")).toBeInTheDocument();
  expect(dialog.getByText("演练项目")).toBeInTheDocument();
  expect(dialog.getByText("无权限")).toBeInTheDocument();
  expect(dialog.getByRole("button", { name: "确认冲销" })).toHaveClass("ant-btn-dangerous");
  expect(post).not.toHaveBeenCalled();
});
it("names the receipt line and its release effect before an allocation reversal is confirmed", async () => {
  const line = { id: 4, receivable_id: 5, invoice_no: "INV5", batch_title: "首批", amount: "10.00", status: "POSTED", version: 1, reason: "", evidence_url: "", can_reverse: true, field_access: { invoice_no: full, batch_title: full, amount: full } } as Receipt["allocations"][number];
  render(<ReverseButton kind="allocation" allowed id={4} version={1} facts={allocationReversalFacts(line, { field_access: { reference: full }, reference: "BANK-001" })} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "冲 销" }));
  const dialog = within(await screen.findByRole("dialog", { name: "冲销回款核销" }));
  expect(dialog.getByText(/回款恢复为未分配.*冲销不能撤销/)).toBeInTheDocument();
  for (const value of ["BANK-001", "INV5", "首批", "10.00"]) expect(dialog.getByText(value)).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("shows invoice risk banner, danger confirm button, and placeholders for invoice reversal", async () => {
  render(
    <ReverseButton
      kind="invoice"
      id={9}
      version={3}
      facts={invoiceReversalFacts({
        issued_on: "2026-12-01",
        invoice_no: "INV-2026-001",
        amount: "1280.50",
        project_name: "语音标注项目A",
        field_access: { issued_on: full, invoice_no: full, amount: full, project_name: full },
      })}
      onChanged={vi.fn()}
      onDenied={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "冲 销" }));
  const dialog = await screen.findByRole("dialog", { name: "确认冲销发票" });
  const alert = dialog.querySelector(".reverse-invoice-risk-alert");
  expect(alert).toBeTruthy();
  expect(alert).toHaveClass("ant-alert-error");
  expect(within(dialog).getByText("INV-2026-001")).toBeInTheDocument();
  expect(within(dialog).getByText("1280.50")).toBeInTheDocument();
  expect(within(dialog).getByText("语音标注项目A")).toBeInTheDocument();
  expect(within(dialog).getByText(/不可恢复.*应收.*退回/)).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "确认冲销" })).toHaveClass("ant-btn-dangerous");
  expect(within(dialog).getByLabelText("冲销原因")).toHaveAttribute("placeholder", expect.stringContaining("冲销原因"));
  expect(within(dialog).getByLabelText("冲销凭证链接")).toHaveAttribute("placeholder", expect.stringContaining("https://"));

  fireEvent.click(within(dialog).getByRole("button", { name: "取 消" }));
  await finishModalClose(dialog);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it("falls back empty invoice fields to '—' and respects hidden field access", async () => {
  const view = render(
    <ReverseButton
      kind="invoice"
      id={9}
      version={3}
      facts={invoiceReversalFacts({
        issued_on: "2026-12-01",
        invoice_no: "",
        amount: null,
        project_name: "   ",
        field_access: { issued_on: full, invoice_no: full, amount: full, project_name: full },
      })}
      onChanged={vi.fn()}
      onDenied={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "冲 销" }));
  let dialog = within(await screen.findByRole("dialog", { name: "确认冲销发票" }));
  expect(dialog.getAllByText("—")).toHaveLength(3);

  view.rerender(
    <ReverseButton
      kind="invoice"
      id={9}
      version={3}
      facts={invoiceReversalFacts({
        issued_on: "2026-12-01",
        invoice_no: "INV-2026-002",
        amount: null,
        project_name: null,
        field_access: { issued_on: full, invoice_no: full, amount: hidden, project_name: full },
      })}
      onChanged={vi.fn()}
      onDenied={vi.fn()}
    />,
  );
  dialog = within(await screen.findByRole("dialog", { name: "确认冲销发票" }));
  expect(dialog.getByText("INV-2026-002")).toBeInTheDocument();
  expect(dialog.getByText("无权限")).toBeInTheDocument();
  expect(dialog.getByText("—")).toBeInTheDocument();
});

it("keeps the allocation warning separate from invoice-only copy and placeholders", async () => {
  render(<ReverseButton kind="allocation" allowed id={4} version={1} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "冲 销" }));
  const dialog = await screen.findByRole("dialog", { name: "冲销回款核销" });
  expect(dialog.querySelector(".reverse-invoice-risk-alert")).toBeNull();
  expect(within(dialog).getByRole("button", { name: "确认冲销" })).toHaveClass("ant-btn-dangerous");
  expect(within(dialog).getByLabelText("冲销原因")).not.toHaveAttribute("placeholder");
  expect(within(dialog).getByLabelText("冲销凭证链接")).not.toHaveAttribute("placeholder");
});
