import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fillDateInput } from "../../test/dateInput";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { GroupInvoiceEditor } from "./GroupInvoiceEditor";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const group = { id: 3, customer_name: "同一客户", current_target_amount: "0.30", can_create_invoice: true,
  members: [{ batch_id: 1, project_id: 10, project_name: "甲项目", acceptance_no: "A1", current_target_amount: "0.10" },
    { batch_id: 2, project_id: 11, project_name: "乙项目", acceptance_no: "A2", current_target_amount: "0.20" }] };
beforeEach(() => { vi.resetAllMocks(); get.mockResolvedValue(ok(group)); post.mockResolvedValue(ok({ id: 9 })); });

it("registers one exact-decimal invoice with every group allocation and reuses failed request identity", async () => {
  post.mockResolvedValueOnce(ok({ file_id: 42, original_name: "invoice.pdf" })).mockRejectedValueOnce(new Error("响应丢失"));
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "TICKET-ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-23");
  fireEvent.change(screen.getByLabelText("发票流水号"), { target: { value: "SERIAL-1" } });
  fireEvent.change(screen.getByLabelText("数量"), { target: { value: "3.0000" } });
  fireEvent.change(screen.getByLabelText("单价"), { target: { value: "0.1000" } });
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["invoice"], "invoice.pdf", { type: "application/pdf" })] } });
  await screen.findByText("invoice.pdf");
  expect(screen.getByLabelText("票面金额（CNY）")).toHaveValue("0.30");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  await screen.findByText("响应丢失");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(3));
  expect(post.mock.calls[1]).toEqual(post.mock.calls[2]);
  expect(post.mock.calls[1][1].body).toMatchObject({ group_id: 3, invoice_file_id: 42, invoice_serial_number: "SERIAL-1", quantity: "3.0000", unit_price: "0.1000", is_tax_inclusive: null, amount: "0.30", allocations: [
    { batch_id: 1, amount: "0.10" },
    { batch_id: 2, amount: "0.20" },
  ] });
  expect(post.mock.calls[1][1].body.evidence_url).toBe("");
  expect(post.mock.calls[1][1].body.allocations[0]).not.toHaveProperty("due_date");
});

it("requires a real uploaded invoice file before confirmation", async () => {
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "TICKET-ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-23");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  expect(await screen.findByText("请上传真实发票文件后确认开票")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("prefills the single buyer and submits invoice-only corrections", async () => {
  get.mockResolvedValue(ok({ ...group, current_target_amount: "0.10", members: [{ ...group.members[0], customer_full_name: "原客户全名", taxpayer_id: "TAX-1", invoice_project_name: "原项目", tax_classification_code: "123" }] }));
  post.mockResolvedValueOnce(ok({ file_id: 42, original_name: "invoice.pdf" }));
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  expect(screen.getByLabelText("购买方名称")).toHaveValue("原客户全名");
  fireEvent.change(screen.getByLabelText("购买方名称"), { target: { value: "本票购买方" } });
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "TICKET-ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-23");
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["invoice"], "invoice.pdf", { type: "application/pdf" })] } });
  await screen.findByText("invoice.pdf");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.allocations[0]).toMatchObject({ customer_full_name: "本票购买方", taxpayer_id: "TAX-1", invoice_project_name: "原项目", tax_classification_code: "123" });
  expect(post.mock.calls[1][0]).toContain("/invoices/from-group");
});

it("removes the open invoice form when actual group permission is revoked", async () => {
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  get.mockResolvedValue(ok({ ...group, can_create_invoice: false }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByLabelText("发票号码")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});
