import { withFinanceFields } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { InvoiceLedger, ReceiptList } from "./FinanceLedgers";
import { InvoiceRecordPage, ReceiptRecordPage } from "./FinancialRecordPage";
import type { Invoice, Receipt } from "./api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data: withFinanceFields(data, "invoice"), response: new Response() });
const capabilities = { ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.view_settlement_invoice": true, "annotation.view_settlement_receipt": true } };
const invoice: Invoice = {
  id: 9, project_id: 7, project_name: "合成验收项目", invoice_no: "SYNTHETIC-INV9", issued_on: "2026-10-08", amount: "10.00", status: "ISSUED", currency: "CNY", version: 2,
  evidence_url: "", reason: "", reversal_evidence_url: "", can_reverse: false, allocations: [], invoice_file_id: 42, invoice_file_name: "invoice.pdf", invoice_type: "专票", invoice_serial_number: "SYNTHETIC-SERIAL9", unit_price_source: "", is_tax_inclusive: true, tax_rate: "6.00", net_amount: "9.43", tax_amount: "0.57", confirmed_at: null, can_record_receipt: false, can_view_receipts: false, confirmed_by_name: "财务甲",
};
const receipt: Receipt = { id: 3, project_id: 7, project_name: "合成验收项目", reference: "SYNTHETIC-R3", received_on: "2026-10-08", source_kind: "BANK_RECEIPT", amount: "100.00", currency: "CNY", unallocated_amount: "100.00", status: "POSTED", version: 1, evidence_url: "合成凭证说明", reason: "", reversal_evidence_url: "", can_allocate: false, can_reverse: false, allocations: [] };
beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/");
  get.mockResolvedValue(ok(invoice));
});

it("reads an invoice directly by its route identity and retains the four financial tabs", async () => {
  window.history.replaceState(null, "", "/invoices/9");
  render(<AppProviders><InvoiceRecordPage id={9} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "invoice.pdf" })).toBeVisible();
  for (const name of ["项目与验收", "开票信息", "回款信息", "责任人"]) expect(screen.getByRole("tab", { name })).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/settlement/invoices/{invoice_id}", expect.objectContaining({ params: { path: { invoice_id: 9 } }, signal: expect.any(AbortSignal) }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("returns to the exact invoice list tab, search and page that opened the detail", async () => {
  const source = "/invoices?invoice_tab=invoices&invoice_search=Acme&invoice_page=3";
  window.history.replaceState(null, "", `/invoices/9?return_to=${encodeURIComponent(source)}`);
  const navigate = vi.fn();
  render(<AppProviders><InvoiceRecordPage id={9} capabilities={capabilities} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "返回发票列表" }));
  expect(navigate).toHaveBeenCalledWith(source);
});

it.each(["loading", "failure"])("keeps a clear parent return available during %s", async state => {
  if (state === "loading") get.mockImplementation(() => new Promise(() => {}));
  else get.mockRejectedValue(new Error("临时读取失败"));
  const navigate = vi.fn();
  render(<AppProviders><InvoiceRecordPage id={9} capabilities={capabilities} navigate={navigate} /></AppProviders>);
  const back = screen.getByRole("button", { name: "返回发票列表" });
  if (state === "failure") await screen.findByText("临时读取失败");
  fireEvent.click(back);
  expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/^\/invoices(?:\?|$)/));
});

it("clears previously loaded invoice facts after a denied permissions refresh", async () => {
  render(<AppProviders><InvoiceRecordPage id={9} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("SYNTHETIC-SERIAL9")).toBeInTheDocument();
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByText("SYNTHETIC-SERIAL9")).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "invoice.pdf" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "返回发票列表" })).toBeInTheDocument();
});

it("does not show an old invoice while another route loads or accepts its late response", async () => {
  let finishOld!: (value: ReturnType<typeof ok>) => void;
  get.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve; }));
  get.mockResolvedValue(ok({ ...invoice, id: 10, invoice_no: "CURRENT-INV10", invoice_serial_number: "CURRENT-SERIAL10" }));
  const view = render(<AppProviders><InvoiceRecordPage id={9} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  view.rerender(<AppProviders><InvoiceRecordPage id={10} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("CURRENT-SERIAL10")).toBeInTheDocument();
  await act(async () => finishOld(ok({ ...invoice, invoice_serial_number: "OLD-PRIVATE-SERIAL" })));
  expect(screen.queryByText("OLD-PRIVATE-SERIAL")).not.toBeInTheDocument();
  expect(screen.getByText("CURRENT-SERIAL10")).toBeInTheDocument();
});

it("opens complete receipt facts on a direct route with an explicit parent return", async () => {
  get.mockResolvedValue({ data: withFinanceFields(receipt, "receipt"), response: new Response() });
  render(<AppProviders><ReceiptRecordPage id={3} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("合成凭证说明")).toBeInTheDocument();
  expect(screen.getAllByText("100.00 CNY")).toHaveLength(2);
  expect(screen.getByText("暂无核销记录")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "返回回款列表" })).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/settlement/receipts/{receipt_id}", expect.objectContaining({ params: { path: { receipt_id: 3 } }, signal: expect.any(AbortSignal) }));
  expect(post).not.toHaveBeenCalled();
});

it("uses the shared row navigation without swallowing nested business buttons", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [invoice] }));
  const navigate = vi.fn();
  render(<AppProviders><InvoiceLedger embedded canManage={false} projectId={7} capabilities={capabilities} navigate={navigate} /></AppProviders>);
  const row = (await screen.findByText("SYNTHETIC-INV9")).closest("tr")!;
  fireEvent.click(within(row).getByText("10.00"));
  expect(navigate).toHaveBeenCalledTimes(1);
  expect(new URL(navigate.mock.calls[0][0], window.location.origin).pathname).toBe("/projects/7/finance/invoices/9");
  fireEvent.click(within(row).getByRole("button", { name: "查看详情" }));
  expect(navigate).toHaveBeenCalledTimes(2);
  fireEvent.keyDown(row, { key: "Enter" });
  expect(navigate).toHaveBeenCalledTimes(3);
});

it("includes the receipt list filters in the detail return address", async () => {
  const source = "/receipts?receipt_search=SYNTHETIC&receipt_page=2";
  window.history.replaceState(null, "", source);
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/receipts") ? { count: 21, items: [receipt] } : { count: 0, items: [] })));
  const navigate = vi.fn();
  render(<AppProviders><ReceiptList canRecord={false} capabilities={capabilities} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const destination = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(destination.pathname).toBe("/receipts/3");
  const returnedList = new URL(destination.searchParams.get("return_to")!, window.location.origin);
  expect(returnedList.pathname).toBe("/receipts");
  expect(returnedList.searchParams.get("receipt_search")).toBe("SYNTHETIC");
  expect(returnedList.searchParams.get("receipt_page")).toBe("2");
  expect(returnedList.searchParams.get("receipt_tab")).toBe("receipts");
});


it.each(["BANK_RECEIPT", "INTERNAL_TRANSFER"])("reverses only the selected %s allocation using its own version", async source => {
  const row = {
    ...receipt, source_kind: source, cash_entry_id: source === "BANK_RECEIPT" ? 12 : null,
    allocations: [{ id: 84, version: 3, status: "POSTED", amount: "100.00", invoice_no: "INV-84", can_reverse: true }],
  };
  const response = { data: withFinanceFields(row, "receipt"), response: new Response() };
  get.mockResolvedValue(response);
  post.mockResolvedValue(response);
  const canRelease = {
    ...capabilities, finance_access: true,
    operations: { ...capabilities.operations, "annotation.allocate_cash_entry": true, "annotation.reverse_settlement_allocation": true },
  };
  render(<AppProviders><ReceiptRecordPage id={3} capabilities={canRelease} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "冲 销" }));
  const dialog = within(await screen.findByRole("dialog", { name: "冲销回款核销" }));
  if (source === "INTERNAL_TRANSFER") {
    expect(dialog.getByText(/仅释放本次核销金额.*原银行收入和转预收关系保留/)).toBeInTheDocument();
    expect(dialog.queryByText(/日记账里的这笔业务关联同步解除/)).not.toBeInTheDocument();
  } else {
    expect(dialog.getByText(/日记账里的这笔业务关联同步解除/)).toBeInTheDocument();
  }
  fireEvent.change(screen.getByLabelText("冲销原因"), { target: { value: "报价调减" } });
  fireEvent.change(screen.getByLabelText("冲销凭证链接"), { target: { value: "https://example.com/reversal" } });
  fireEvent.click(screen.getByText("确认冲销"));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/settlement/allocations/{allocation_id}/reverse",
    expect.objectContaining({ params: { path: { allocation_id: 84 } }, body: expect.objectContaining({ version: 3 }) }),
  ));
});

it("opens the invoice reversal confirmation dialog from invoice detail with invoice facts and danger styling", async () => {
  const reversibleInvoice = { ...invoice, can_reverse: true };
  get.mockResolvedValue(ok(reversibleInvoice));
  post.mockResolvedValue(ok({ ...reversibleInvoice, status: "REVERSED", can_reverse: false }));
  const canReverse = {
    ...capabilities,
    finance_access: true,
    operations: { ...capabilities.operations, "annotation.reverse_settlement_invoice": true },
  };
  render(<AppProviders><InvoiceRecordPage id={9} capabilities={canReverse} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "冲 销" }));
  const dialog = await screen.findByRole("dialog", { name: "确认冲销发票" });
  expect(dialog.querySelector(".reverse-invoice-risk-alert")).toHaveClass("ant-alert-error");
  expect(within(dialog).getByText("SYNTHETIC-INV9")).toBeInTheDocument();
  expect(within(dialog).getByText("10.00")).toBeInTheDocument();
  expect(within(dialog).getByText("合成验收项目")).toBeInTheDocument();
  expect(within(dialog).getByText(/不可恢复.*应收.*退回/)).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "确认冲销" })).toHaveClass("ant-btn-dangerous");
  expect(within(dialog).getByLabelText("冲销原因")).toHaveAttribute("placeholder", expect.stringContaining("冲销原因"));
  expect(within(dialog).getByLabelText("冲销凭证链接")).toHaveAttribute("placeholder", expect.stringContaining("https://"));

  fireEvent.change(within(dialog).getByLabelText("冲销原因"), { target: { value: "开票抬头错误" } });
  fireEvent.change(within(dialog).getByLabelText("冲销凭证链接"), { target: { value: "https://example.com/invoice-reversal" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "确认冲销" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/settlement/invoices/{invoice_id}/reverse",
    expect.objectContaining({
      params: { path: { invoice_id: 9 } },
      body: { version: 2, reason: "开票抬头错误", evidence_url: "https://example.com/invoice-reversal" },
    }),
  ));
});
