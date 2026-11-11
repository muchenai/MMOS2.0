import { fullFinanceAccess } from "../../test/financeFixtures";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi, beforeEach, afterEach } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import type { Invoice } from "./api";
import { InvoiceDetail } from "./InvoiceDetail";

const get = vi.hoisted(() => vi.fn());
// PDF canvas rendering is covered in the real-browser file-preview flow.
vi.mock("../../../../../packages/ui/src/feedback/PdfPreview", () => ({ default: ({ name, url }: { name: string; url: string }) => <div title={`预览 ${name}`} data-url={url} /> }));
vi.mock("../../shared/api/client", async importOriginal => ({ ...await importOriginal<typeof import("../../shared/api/client")>(), erpApi: { GET: get } }));
beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL = vi.fn(() => "blob:invoice-preview");
    static revokeObjectURL = vi.fn();
  });
});
afterEach(() => vi.unstubAllGlobals());

const invoice: Invoice = {
  field_access: fullFinanceAccess("invoice"),
  id: 9, version: 1, can_reverse: false, reason: "", evidence_url: "", reversal_evidence_url: "", group_id: 3, project_id: null, project_name: "跨项目合票", currency: "CNY", amount: "100.00", invoice_no: "INV-ONE", status: "ISSUED", issued_on: "2026-10-28", invoice_file_id: 42, invoice_file_name: "invoice.pdf", invoice_type: "专票", invoice_serial_number: "SERIAL-ONE", quantity: "2.0000", unit_price: "50.0000", unit_price_source: "MANUAL", is_tax_inclusive: true, tax_rate: "6.00", net_amount: "94.34", tax_amount: "5.66", confirmed_by_name: "财务甲", can_record_receipt: false, can_view_receipts: true, received_amount: "40.00", outstanding_amount: "60.00", receipt_status: "PARTIAL",
  allocations: [
    { field_access: fullFinanceAccess("invoice"), id: 1, batch_id: 11, receivable_id: 21, project_id: 5, project_name: "甲项目", project_code: "P-5", acceptance_no: "A-ONE", batch_title: "第一批", amount: "60.00", acceptance_url: "", parent_project_name: "", quantity_description: "", customer_full_name: "客户全名", taxpayer_id: "TAX-ONE", invoice_project_name: "甲项服务", tax_classification_code: "00123", ocr_remark: "OCR-ONE", pm_name: "甲PM", previous_pm_name: "", mentor_pm_name: "带教甲", received_amount: "30.00", outstanding_amount: "30.00", due_date: "2026-11-28", evidence_file_id: 50 },
    { field_access: fullFinanceAccess("invoice"), id: 2, batch_id: 12, receivable_id: 22, project_id: 6, project_name: "乙项目", project_code: "P-6", acceptance_no: "A-TWO", batch_title: "第二批", amount: "40.00", acceptance_url: "", parent_project_name: "", quantity_description: "", customer_full_name: "客户全名", taxpayer_id: "TAX-ONE", invoice_project_name: "乙项服务", tax_classification_code: "00123", ocr_remark: "", pm_name: "乙PM", previous_pm_name: "", mentor_pm_name: "", received_amount: "10.00", outstanding_amount: "30.00", due_date: null, evidence_file_id: null },
  ],
};

it("shows one invoice and its distinct acceptance allocations in four tabs", () => {
  render(<AppProviders><InvoiceDetail invoice={invoice} /></AppProviders>);
  for (const name of ["项目与验收", "开票信息", "回款信息", "责任人"]) expect(screen.getByRole("tab", { name })).toBeInTheDocument();
  expect(screen.getByText("A-ONE")).toBeInTheDocument();
  expect(screen.getByText("A-TWO")).toBeInTheDocument();
  const row = screen.getByText("A-ONE").closest("tr")!;
  expect(within(row).getByText("60.00")).toBeInTheDocument();
  expect(within(row).queryByText("100.00")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "开票信息" }));
  expect(screen.getByRole("button", { name: "invoice.pdf" })).toBeVisible();
  expect(screen.getByText("SERIAL-ONE")).toBeInTheDocument();
  expect(screen.getByText("6.00%")).toBeInTheDocument();
  expect(screen.getByText("OCR-ONE")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "回款信息" }));
  expect(screen.getByText("部分回款")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "责任人" }));
  expect(screen.getByText("财务甲")).toBeInTheDocument();
  expect(screen.getByText("甲PM")).toBeInTheDocument();
  expect(screen.getByText("带教甲")).toBeInTheDocument();
});

it("does not turn unavailable receipt facts into zero or display amounts without receipt authority", () => {
  render(<AppProviders><InvoiceDetail invoice={{ ...invoice, can_view_receipts: false }} /></AppProviders>);
  fireEvent.click(screen.getByRole("tab", { name: "回款信息" }));
  expect(screen.getByText("当前账号无权查看回款明细。")).toBeInTheDocument();
  expect(screen.queryByText("部分回款")).not.toBeInTheDocument();
  expect(screen.queryByRole("columnheader", { name: "已收（CNY）" })).not.toBeInTheDocument();
});


it("keeps the original evidence reference on historical invoices without a controlled file", () => {
  render(<AppProviders><InvoiceDetail invoice={{ ...invoice, invoice_file_id: null, invoice_file_name: "", evidence_url: "https://example.com/legacy-invoice" }} initialTab="invoice" /></AppProviders>);
  expect(screen.getByRole("link", { name: "查看历史凭证" })).toHaveAttribute("href", "https://example.com/legacy-invoice");
  expect(screen.getByText("历史凭证链接")).toBeInTheDocument();
});

it("preserves a source acceptance link even when the acceptance has no uploaded file", () => {
  render(<AppProviders><InvoiceDetail invoice={{ ...invoice, allocations: [{ ...invoice.allocations[0], evidence_file_id: null, acceptance_file_id: null, acceptance_url: "https://example.com/acceptance-source" }] }} /></AppProviders>);
  expect(screen.getByRole("link", { name: "验收链接" })).toHaveAttribute("href", "https://example.com/acceptance-source");
});


it("opens the invoice attachment in the preview dialog using its controlled file ID", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/info") ? { name: "invoice.pdf", content_type: "application/pdf", size: 120, preview_kind: "pdf" } : new Blob(["%PDF-1.7"], { type: "application/pdf" }), response: new Response() }));
  render(<AppProviders><InvoiceDetail invoice={invoice} initialTab="invoice" /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "invoice.pdf" }));
  expect(await screen.findByTitle("预览 invoice.pdf")).toHaveAttribute("data-url", "blob:invoice-preview");
  expect(get).toHaveBeenCalledWith("/api/v1/integrations/files/{file_id}/preview", expect.objectContaining({ params: { path: { file_id: 42 } }, parseAs: "blob" }));
  expect(get).toHaveBeenCalledWith("/api/v1/integrations/files/{file_id}/info", expect.objectContaining({ params: { path: { file_id: 42 } } }));
});

it("does not load evidence or invoice images from download URLs before preview is requested", () => {
  const { container } = render(<AppProviders><InvoiceDetail invoice={{ ...invoice, invoice_file_name: "invoice.png" }} initialTab="invoice" /></AppProviders>);
  expect(container.querySelector('img[src*="/download"]')).not.toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});
