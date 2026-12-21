import { fullFinanceAccess } from '../../test/financeFixtures';
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { InvoiceReceiptEditor } from "./InvoiceReceiptEditor";
import type { Invoice } from "./api";

const { post, get } = vi.hoisted(() => ({ post: vi.fn(), get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { POST: post, GET: get } }));
vi.mock("@mmos/ui", async importOriginal => ({ ...await importOriginal<typeof import("@mmos/ui")>(), DateInput: ({ value, onChange, ...props }: { value?: string; onChange?: (value: string) => void }) => <input {...props} value={value ?? ""} onChange={event => onChange?.(event.target.value)} /> }));
const invoice: Invoice = {
  id: 9, version: 2, can_record_receipt: true, can_reverse: false, reason: "", evidence_url: "", reversal_evidence_url: "", group_id: 3, project_id: null, project_name: "跨项目合票", currency: "CNY", amount: "1.00", invoice_no: "INV-ONE", status: "ISSUED", issued_on: "2026-10-28", invoice_file_id: 42, invoice_file_name: "invoice.pdf", invoice_type: "专票", invoice_serial_number: "SERIAL-ONE", quantity: "2.0000", unit_price: "0.5000", unit_price_source: "MANUAL", is_tax_inclusive: true, tax_rate: "6.00", net_amount: "0.94", tax_amount: "0.06", confirmed_by_name: "财务甲", can_view_receipts: true, received_amount: "0.10", outstanding_amount: "0.90", receipt_status: "PARTIAL",
  allocations: [
    { id: 1, batch_id: 11, receivable_id: 21, project_id: 5, project_name: "甲项目", project_code: "P-5", acceptance_no: "A-ONE", batch_title: "第一批", amount: "0.60", acceptance_url: "", parent_project_name: "", quantity_description: "", customer_full_name: "客户全名", taxpayer_id: "TAX-ONE", invoice_project_name: "甲项服务", tax_classification_code: "00123", ocr_remark: "", pm_name: "甲PM", previous_pm_name: "", mentor_pm_name: "", received_amount: "0.10", outstanding_amount: "0.50", due_date: null, evidence_file_id: null },
    { id: 2, batch_id: 12, receivable_id: 22, project_id: 6, project_name: "乙项目", project_code: "P-6", acceptance_no: "A-TWO", batch_title: "第二批", amount: "0.40", acceptance_url: "", parent_project_name: "", quantity_description: "", customer_full_name: "客户全名", taxpayer_id: "TAX-ONE", invoice_project_name: "乙项服务", tax_classification_code: "00123", ocr_remark: "", pm_name: "乙PM", previous_pm_name: "", mentor_pm_name: "", received_amount: "0.00", outstanding_amount: "0.40", due_date: null, evidence_file_id: null },
  ],
};
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue({ data: { items: [{ id: 1, name: "测试账户", status: "ACTIVE", field_access: fullFinanceAccess("bank") }], count: 1, field_access: fullFinanceAccess("bank") }, response: new Response() }); post.mockResolvedValue({ data: invoice, response: new Response() }); });
function input(label: string, value: string) { fireEvent.change(screen.getByLabelText(label), { target: { value } }); }
function openEditor() {
  fireEvent.click(screen.getByRole("button", { name: "登记回款" }));
  input("实际回款日期", "2026-10-25"); input("付款人", "客户甲");
}

it("sends cumulative manual allocations across projects and previews the exact delta", async () => {
  const changed = vi.fn();
  render(<AppProviders><InvoiceReceiptEditor invoice={invoice} allowed onChanged={changed} /></AppProviders>);
  openEditor(); input("整票累计回款（元）", "0.30"); input("甲项目 · A-ONE", "0.20"); input("乙项目 · A-TWO", "0.10");
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("本次新增收入 0.20 元"));
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/, { selector: ".ant-select-item-option-content" })); fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/settlement/invoices/{invoice_id}/receipts", expect.objectContaining({ params: { path: { invoice_id: 9 } }, body: { bank_account_id: 1, confirm_new_income: false, version: 2, cumulative_amount: "0.30", received_on: "2026-10-25", payer: "客户甲", summary: "发票 INV-ONE 回款", idempotency_key: expect.any(String), allocations: [{ receivable_id: 21, amount: "0.20" }, { receivable_id: 22, amount: "0.10" }] } }));
});

it("rejects allocation mismatch and cumulative decreases", async () => {
  render(<AppProviders><InvoiceReceiptEditor invoice={invoice} allowed onChanged={vi.fn()} /></AppProviders>);
  openEditor(); input("整票累计回款（元）", "0.30");
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/, { selector: ".ant-select-item-option-content" })); fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  expect(await screen.findByText("各验收累计分配合计必须等于整票累计回款")).toBeInTheDocument();
  input("整票累计回款（元）", "0.09"); await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/, { selector: ".ant-select-item-option-content" })); fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  expect(await screen.findByText("本期仅支持累计回款增加；调减更正待后续功能开放")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("keeps entered amounts and the same request identity after a failed save", async () => {
  post.mockResolvedValue({ error: { detail: "版本冲突，请刷新" }, response: new Response(null, { status: 409 }) });
  render(<AppProviders><InvoiceReceiptEditor invoice={invoice} allowed onChanged={vi.fn()} /></AppProviders>);
  openEditor(); input("整票累计回款（元）", "0.30"); input("甲项目 · A-ONE", "0.20"); input("乙项目 · A-TWO", "0.10");
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/, { selector: ".ant-select-item-option-content" })); fireEvent.click(screen.getByRole("button", { name: "保存回款" })); await screen.findByText(/版本冲突，请刷新/);
  expect(screen.getByLabelText("整票累计回款（元）")).toHaveValue("0.30");
  const request = post.mock.calls[0][1].body;
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/, { selector: ".ant-select-item-option-content" })); fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual(request);
});

it("hides receipt registration without explicit permission", () => {
  render(<AppProviders><InvoiceReceiptEditor invoice={invoice} allowed={false} onChanged={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("button", { name: "登记回款" })).not.toBeInTheDocument();
});


it("links an existing bank income by id and version without creating a second receipt", async () => {
  get.mockImplementation(async (path: string) => ({
    data: path.endsWith("/cash-journal")
      ? { items: [{ id: 77, version: 4, source_kind: "BANK_IMPORT", unallocated_amount: "0.20", payer: "银行来款", summary: "到账回单", field_access: fullFinanceAccess("cash") }], total: 1 }
      : { items: [{ id: 1, name: "测试账户", status: "ACTIVE", field_access: fullFinanceAccess("bank") }], count: 1 },
    response: new Response(),
  }));
  render(<AppProviders><InvoiceReceiptEditor invoice={invoice} allowed onChanged={vi.fn()} /></AppProviders>);
  openEditor();
  input("整票累计回款（元）", "0.30");
  input("甲项目 · A-ONE", "0.30");
  await waitFor(() => expect(screen.getByLabelText("银行账户")).toBeEnabled());
  fireEvent.mouseDown(screen.getByLabelText("银行账户"));
  fireEvent.click(await screen.findByText(/测试账户/, { selector: ".ant-select-item-option-content" }));
  fireEvent.mouseDown(await screen.findByLabelText("收入流水"));
  fireEvent.click(await screen.findByText(/#77.*银行来款/, { selector: ".ant-select-item-option-content" }));
  expect(screen.getByLabelText("付款人")).toHaveValue("银行来款");
  fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ cash_entry_id: 77, cash_entry_version: 4, cumulative_amount: "0.30", bank_account_id: 1 });
  expect(post.mock.calls[0][1].body.confirm_new_income).toBe(false);
});


it.each(["loading", "error", "partial", "split"])("does not silently add income while existing credits are %s", async state => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/cash-journal")) {
      if (state === "loading") return new Promise(() => {});
      if (state === "error") throw new Error("候选收入读取失败");
      const amounts = state === "split" ? ["0.30", "0.50"] : ["1.00"];
      return {
        data: { items: amounts.map((amount, i) => ({ id: 31 + i, version: 3, income: amount, unallocated_amount: amount, payer: "银行付款", field_access: fullFinanceAccess("cash") })), total: amounts.length },
        response: new Response(),
      };
    }
    return { data: { items: [{ id: 1, name: "测试账户", status: "ACTIVE", field_access: fullFinanceAccess("bank") }], count: 1 }, response: new Response() };
  });
  render(<AppProviders><InvoiceReceiptEditor invoice={invoice} allowed onChanged={vi.fn()} /></AppProviders>);
  openEditor();
  input("整票累计回款（元）", "0.90");
  input("甲项目 · A-ONE", "0.60");
  input("乙项目 · A-TWO", "0.30");
  await waitFor(() => expect(screen.getByLabelText("银行账户")).toBeEnabled());
  fireEvent.mouseDown(screen.getByLabelText("银行账户"));
  fireEvent.click(await screen.findByText(/测试账户/, { selector: ".ant-select-item-option-content" }));
  const source = await screen.findByLabelText("收入流水");
  if (state === "error") await screen.findByText("候选收入读取失败");
  fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  await screen.findByText("请选择已有收入或确认新增一笔交易");
  expect(post).not.toHaveBeenCalled();
  fireEvent.mouseDown(source);
  fireEvent.click(await screen.findByText("确认新增一笔收入", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ confirm_new_income: true, cumulative_amount: "0.90" });
});

it("blocks silent new income when multiple existing credits together cover the delta (F03)", async () => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/cash-journal")) {
      return {
        data: {
          items: [
            { id: 41, version: 1, income: "0.10", unallocated_amount: "0.10", payer: "客户甲", summary: "首笔", field_access: fullFinanceAccess("cash") },
            { id: 42, version: 1, income: "0.10", unallocated_amount: "0.10", payer: "客户甲", summary: "次笔", field_access: fullFinanceAccess("cash") },
          ],
          total: 2,
        },
        response: new Response(),
      };
    }
    return { data: { items: [{ id: 1, name: "测试账户", status: "ACTIVE", field_access: fullFinanceAccess("bank") }], count: 1 }, response: new Response() };
  });
  render(<AppProviders><InvoiceReceiptEditor invoice={invoice} allowed onChanged={vi.fn()} /></AppProviders>);
  openEditor();
  input("整票累计回款（元）", "0.30");
  input("甲项目 · A-ONE", "0.20");
  input("乙项目 · A-TWO", "0.10");
  await waitFor(() => expect(screen.getByLabelText("银行账户")).toBeEnabled());
  fireEvent.mouseDown(screen.getByLabelText("银行账户"));
  fireEvent.click(await screen.findByText(/测试账户/, { selector: ".ant-select-item-option-content" }));
  const source = await screen.findByLabelText("收入流水");
  fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  await screen.findByText("请选择已有收入或确认新增一笔交易");
  expect(post).not.toHaveBeenCalled();
  fireEvent.mouseDown(source);
  fireEvent.click(await screen.findByText("确认新增一笔收入", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: "保存回款" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ confirm_new_income: true, cumulative_amount: "0.30" });
});
