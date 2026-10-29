import { useState } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fillDateInput } from "../../test/dateInput";
import { projectFixture } from "../../test/fixtures";
import { ProjectDetail } from "../projects/ProjectDetail";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import type { Capabilities, Project, Schema } from "../projects/api";
import type { Invoice } from "./api";
import { ProjectFinance } from "./ProjectFinance";
import { InvoiceRecordPage } from "./FinancialRecordPage";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const invoice: Invoice = {
  id: 9, project_id: 7, project_name: "项目", invoice_no: "I9", issued_on: "2026-10-08",
  amount: "10.00", status: "POSTED", currency: "CNY", version: 2, evidence_url: "",
  reason: "", reversal_evidence_url: "", can_reverse: true, allocations: [],
  invoice_file_id: null, invoice_file_name: "", invoice_type: "", invoice_serial_number: "", unit_price_source: "", is_tax_inclusive: true,
  tax_rate: null, net_amount: null, tax_amount: null, confirmed_at: null, can_view_receipts: false, confirmed_by_name: "",
};
const request: Schema["BillingRequestOut"] = {
  id: 7, project_id: 7, project_code: "P7", project_name: "项目", customer_name: "客户", pm_name: "PM",
  customer_id: 3, customer_full_name: "客户有限公司", taxpayer_id: "91310000TEST",
  invoice_project_name: "开票项目", tax_classification_code: "3040101", payment_terms_days: null,
  batch_id: 8, acceptance_no: "2610000001", amount: "0.00", is_final: true,
  period_start: "2026-10-01", period_end: "2026-10-07", approved_at: "2026-10-08T00:00:00Z",
  evidence_file_id: 31, status: "PENDING", created_at: "2026-10-08T00:00:00Z", completed_at: null,
  can_complete_zero: true, invoice_status: "PENDING", receipt_status: "NOT_APPLICABLE",
};
const adjustment: Schema["QuotationAdjustmentOut"] = {
  id: 4, project_id: 7, batch_id: 8, amendment_id: 6, version: 2, status: "OPEN",
  target_amount: "10.00", invoiced_amount: "10.00", received_amount: "10.00",
  invoice_difference: "0.00", receipt_difference: "0.00", can_resolve: true, resolutions: [],
};
beforeEach(() => vi.clearAllMocks());

function mount(initialStatus: Project["status"], billingAmount = "0.00", withAdjustment = false) {
  let status = initialStatus;
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/projects/{project_id}")) return ok({
      ...projectFixture, project_id: 7, status, commercial_workflow_version: 2,
      can_view_settlement_invoice: true, can_view_settlement_receipt: true,
      can_create_acceptance: false,
      quotation_summary: withAdjustment ? {
        quote_id: 21, quote_round: 1, latest_quote_status: "SUCCEEDED", has_newer_quote: false,
      } : null,
    });
    if (path.endsWith("/invoices/{invoice_id}")) return ok(invoice);
    if (path.endsWith("/invoices")) return ok({ count: 1, items: [invoice] });
    if (path.endsWith("/receipts")) return ok({ count: 0, items: [] });
    if (path.endsWith("/invoice-options")) return ok({ count: 1, items: [{ id: 8, sequence: 1, title: "最终批次", available_amount: "10.00" }] });
    if (path.endsWith("/billing-requests")) return ok({ count: 1, summary: { PENDING: 1 }, items: [{ ...request, amount: billingAmount, can_complete_zero: billingAmount === "0.00" }] });
    if (path.endsWith("/quotation-adjustments")) return ok({ count: 1, items: [adjustment] });
    if (path.endsWith("/resolution-context")) return ok({ adjustment, max_outgoing_amount: "0.00", receipts: [], receipt_count: 0, transfer_projects: [], transfer_project_count: 0 });
    throw new Error(`Unexpected request: ${path}`);
  });
  post.mockImplementation(async (path: string) => {
    if (path.endsWith("/integrations/files")) return ok({ file_id: 42, original_name: "invoice.pdf" });
    if (path.endsWith("/reverse")) status = "DELIVERY_COMPLETED";
    else if (path.endsWith("/complete-zero") || path.endsWith("/invoices") || path.endsWith("/resolve")) status = "CLOSED";
    return ok({});
  });
  const capabilities: Capabilities = {
    ...EMPTY_CAPABILITIES, operations: {
      "annotation.view_project": true, "annotation.create_acceptance": true,
      "annotation.view_settlement_invoice": true, "annotation.view_settlement_receipt": true,
      "annotation.create_settlement_invoice": true, "annotation.reverse_settlement_invoice": true,
      "annotation.create_settlement_receipt": true,
      "annotation.view_quotation": withAdjustment,
    },
  };
  window.history.replaceState({}, "", "/projects/7/finance");
  function Harness() {
    const [path, setPath] = useState("/projects/7/finance");
    const navigate = (next: string) => { window.history.replaceState({}, "", next); setPath(next); };
    return path.startsWith("/invoices/")
      ? <InvoiceRecordPage id={9} capabilities={capabilities} navigate={navigate} />
      : <ProjectDetail id={7} section="finance" manageAll={false} navigate={navigate} capabilities={capabilities} />;
  }
  render(<AppProviders><Harness /></AppProviders>);
}

it("refreshes the project end state after explicit zero-amount billing completion", async () => {
  mount("DELIVERY_COMPLETED");
  fireEvent.click(await screen.findByRole("tab", { name: "待开票事项" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认无需开票" }));
  fireEvent.change(screen.getByLabelText("处理原因"), { target: { value: "零金额无需开票" } });
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: /^确\s*定$/ }));
  expect(await screen.findByText("项目结束")).toBeVisible();
  expect(screen.queryByRole("button", { name: "发起验收" })).not.toBeInTheDocument();
});

it("refreshes the closed project to delivery completed after invoice reversal", async () => {
  mount("CLOSED");
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(await screen.findByRole("heading", { name: "发票详情 · I9" })).toBeVisible();
  fireEvent.click(await screen.findByRole("button", { name: /^冲\s*销$/ }));
  fireEvent.change(screen.getByLabelText("冲销原因"), { target: { value: "发票错误" } });
  fireEvent.change(screen.getByLabelText("冲销凭证链接"), { target: { value: "https://example.com/reversal" } });
  fireEvent.click(screen.getByRole("button", { name: "确认冲销" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/reverse"), expect.objectContaining({ body: expect.objectContaining({ reason: "发票错误" }) })));
  fireEvent.click(screen.getByRole("button", { name: "返回项目财务" }));
  expect(await screen.findByText("业务交付完成")).toBeVisible();
  expect(screen.queryByText("项目结束")).not.toBeInTheDocument();
});

it("allows finance to invoice from the pending billing request and refreshes project closure", async () => {
  mount("DELIVERY_COMPLETED", "10.00");
  fireEvent.click(await screen.findByRole("tab", { name: "待开票事项" }));
  fireEvent.click(await screen.findByRole("button", { name: "登记发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "INV7" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-22");
  fireEvent.change(screen.getByLabelText("发票金额（CNY）"), { target: { value: "10.00" } });
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["invoice"], "invoice.pdf", { type: "application/pdf" })] } });
  await screen.findByText("invoice.pdf");
  fireEvent.click(screen.getByRole("button", { name: "添加分配" }));
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "验收批次" }));
  fireEvent.click(await screen.findByText("第 1 批 · 最终批次 · CNY 10.00"));
  fireEvent.change(screen.getByLabelText("本次分配金额（CNY）"), { target: { value: "10.00" } });
  fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
  expect(await screen.findByText("项目结束")).toBeVisible();
});

it("keeps authorized receipts available after a V2 project has ended", async () => {
  mount("CLOSED");
  fireEvent.click(await screen.findByRole("tab", { name: "收款台账" }));
  fireEvent.click(await screen.findByRole("button", { name: "登记收款" }));
  fireEvent.change(screen.getByLabelText("收款流水号"), { target: { value: "R7" } });
  fillDateInput(screen.getByLabelText("收款日期"), "2026-10-22");
  fireEvent.change(screen.getByLabelText("收款金额（CNY）"), { target: { value: "10.00" } });
  fireEvent.change(screen.getByLabelText("凭证链接"), { target: { value: "https://example.com/receipt" } });
  fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/receipts"), expect.objectContaining({ body: expect.objectContaining({ project_id: 7, reference: "R7", amount: "10.00" }) })));
  expect(screen.getByText("项目结束")).toBeVisible();
});

it("refreshes project closure without leaving the selected quotation difference tab", async () => {
  mount("DELIVERY_COMPLETED", "10.00", true);
  fireEvent.click(await screen.findByRole("tab", { name: "报价财务差额" }));
  fireEvent.click(await screen.findByRole("button", { name: "登记差额处理" }));
  fireEvent.change(await screen.findByLabelText("凭证链接"), { target: { value: "https://example.com/reconciliation" } });
  fireEvent.change(screen.getByLabelText("处理凭证编号"), { target: { value: "RECONCILE-7" } });
  fireEvent.change(screen.getByLabelText("处理说明"), { target: { value: "票款已匹配，无剩余预收" } });
  fireEvent.click(screen.getByRole("button", { name: "保存处理凭证" }));
  expect(await screen.findByText("项目结束")).toBeVisible();
  expect(screen.getByRole("tab", { name: "报价财务差额" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByRole("region", { name: "报价财务差额" })).toBeVisible();
});

it.each([
  ["PENDING", "待开票"],
  ["COMPLETED", "开票事项已完成"],
])("shows V2 %s billing independently of outstanding receipt adjustments", async (status, label) => {
  get.mockResolvedValue(ok({
    project_id: 7, project_status: "CLOSED", invoice_status: status,
    receipt_status: "ADJUSTMENT_PENDING", quotation_adjustment_pending: true, batches: [],
  }));
  render(<AppProviders><ProjectFinance projectId={7} permissions={{
    ...projectFixture, can_view_settlement_summary: true,
  }} /></AppProviders>);
  expect(await screen.findByText(label)).toBeVisible();
  expect(screen.getByText("差额待处理")).toBeVisible();
  expect(screen.getByRole("alert")).toHaveTextContent("报价调整有未处理财务差额");
  expect(screen.queryByText(/完成票款处理后方可/)).not.toBeInTheDocument();
});
