import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { invoiceWorkFixture } from "../../test/invoiceWorkFixture";
import { InvoiceWorkFacts } from "./InvoiceWorkFacts";

it("denies missing financial field metadata and never copies a hidden identifier", () => {
  render(<AppProviders><InvoiceWorkFacts member={{ ...invoiceWorkFixture.members[0], taxpayer_id: "HIDDEN-TAX-9876", field_access: {} }} /></AppProviders>);
  expect(screen.queryByText("HIDDEN-TAX-9876")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("复制购买方税号")).not.toBeInTheDocument();
});

it("shows twelve full fields in the processing page and copies actual values including zero", async () => {
  const clipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
  try {
    render(<AppProviders><InvoiceWorkFacts member={invoiceWorkFixture.members[0]} /></AppProviders>);
    for (const label of ["发票流水号", "发票类型", "是否含税", "购买方名称", "购买方税号", "OCR备注", "开票项目名称", "税收编码", "数量", "单价", "金额", "税率"]) {
      expect(screen.getByText(({ 数量: "整票数量", 单价: "整票单价", 金额: "本验收金额" } as Record<string, string>)[label] ?? label, { exact: true })).toBeInTheDocument();
      expect(screen.getByLabelText(`复制${label}`)).toBeInTheDocument();
    }
    expect(screen.getByText("系统验收编号：SYSTEM-A1")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("复制发票流水号"));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("SERIAL-ONE"));
    fireEvent.click(screen.getByLabelText("复制税率"));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("0.00"));
  } finally {
    if (clipboard) Object.defineProperty(navigator, "clipboard", clipboard);
    else Reflect.deleteProperty(navigator, "clipboard");
  }
});

it("keeps missing OCR and invoice values uncopyable in the processing page", () => {
  render(<AppProviders><InvoiceWorkFacts member={{ ...invoiceWorkFixture.members[0], invoice_serial_number: "", ocr_remark: "待识别", quantity: null }} /></AppProviders>);
  expect(screen.getByText("待识别", { exact: true })).toBeInTheDocument();
  expect(screen.queryByLabelText("复制OCR备注")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("复制发票流水号")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("复制数量")).not.toBeInTheDocument();
});
