import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fillDateInput } from "../../test/dateInput";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { GroupInvoiceEditor } from "./GroupInvoiceEditor";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data: withFinanceFields(data, "invoice"), response: new Response() });
const group = { id: 3, customer_name: "同一客户", current_target_amount: "0.30", can_create_invoice: true,
  members: [{ batch_id: 1, project_id: 10, project_name: "甲项目", acceptance_no: "A1", current_target_amount: "0.10", customer_full_name: "同一客户全名", taxpayer_id: "TAX-1" },
    { batch_id: 2, project_id: 11, project_name: "乙项目", acceptance_no: "A2", current_target_amount: "0.20", customer_full_name: "同一客户全名", taxpayer_id: "TAX-1" }] };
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
  expect(post.mock.calls[1][1].body).toMatchObject({ group_id: 3, invoice_file_id: 42, invoice_serial_number: "SERIAL-1", quantity: "3.0000", unit_price: "0.1000", amount: "0.30", allocations: [
    { batch_id: 1, amount: "0.10" },
    { batch_id: 2, amount: "0.20" },
  ] });
  expect(post.mock.calls[1][1].body).not.toHaveProperty("evidence_url");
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
  expect(post.mock.calls[1][1].body.allocations[0]).toEqual({ batch_id: 1, amount: "0.10", customer_full_name: "本票购买方" });
  expect(post.mock.calls[1][0]).toContain("/invoices/from-group");
});

it.each(["full", "masked", "hidden"] as const)("retains %s source values without making optional buyer overrides mandatory or submitting them", async read => {
  const access = { ...fullFinanceAccess("invoice"), customer_full_name: { read: "full" as const, editable: false, exportable: false }, taxpayer_id: { read, editable: false, exportable: false } };
  get.mockResolvedValue(ok({ ...group, current_target_amount: "0.10", members: [{ ...group.members[0], taxpayer_id: read === "masked" ? "TAX-***" : "TAX-1", field_access: access }] }));
  post.mockResolvedValueOnce(ok({ file_id: 42, original_name: "invoice.pdf" }));
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  expect(screen.getByLabelText("购买方名称")).toHaveValue("同一客户全名");
  expect(screen.getByLabelText("购买方名称")).toHaveAttribute("readonly");
  if (read !== "hidden") expect(screen.getByLabelText("购买方税号")).toHaveValue(read === "masked" ? "TAX-***" : "TAX-1");
  else expect(screen.queryByLabelText("购买方税号")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "READONLY-SOURCE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-23");
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["invoice"], "invoice.pdf", { type: "application/pdf" })] } });
  await screen.findByText("invoice.pdf");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.allocations).toEqual([{ batch_id: 1, amount: "0.10" }]);
});

it("removes the open invoice form when actual group permission is revoked", async () => {
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  get.mockResolvedValue(ok({ ...group, can_create_invoice: false }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByLabelText("发票号码")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});


it("provides four detail tabs and validates invoice fields even from another tab", async () => {
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  for (const name of ["项目与验收", "开票信息", "回款信息", "责任人"]) expect(screen.getByRole("tab", { name })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "TICKET-ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-23");
  fireEvent.change(screen.getByLabelText("开票税点（%）"), { target: { value: "100.01" } });
  fireEvent.click(screen.getByRole("tab", { name: "项目与验收" }));
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  expect(await screen.findByText("税率须在 0%—100% 之间，最多两位小数")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("lets finance correct each allocation while preserving the same buyer", async () => {
  post.mockResolvedValueOnce(ok({ file_id: 42, original_name: "invoice.pdf" }));
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  expect(screen.getByLabelText("购买方名称（A1）")).toHaveValue("同一客户全名");
  fireEvent.change(screen.getByLabelText("开票项目名称（A1）"), { target: { value: "第一项服务" } });
  fireEvent.change(screen.getByLabelText("开票项目名称（A2）"), { target: { value: "第二项服务" } });
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "MERGED-ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-23");
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["invoice"], "invoice.pdf", { type: "application/pdf" })] } });
  await screen.findByText("invoice.pdf");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.allocations).toEqual([
    { batch_id: 1, amount: "0.10", invoice_project_name: "第一项服务" },
    { batch_id: 2, amount: "0.20", invoice_project_name: "第二项服务" },
  ]);
});

it("rejects different buyers inside one invoice before submitting", async () => {
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.change(screen.getByLabelText("购买方名称（A2）"), { target: { value: "另一购买方" } });
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "MERGED-ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-23");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  expect(await screen.findByText("同一张发票的购买方名称和税号必须一致")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("discards unsaved invoice input and uploaded file after cancel", async () => {
  post.mockResolvedValueOnce(ok({ file_id: 42, original_name: "invoice.pdf" }));
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "UNSAVED" } });
  fireEvent.change(screen.getByLabelText("开票税点（%）"), { target: { value: "6" } });
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["invoice"], "invoice.pdf", { type: "application/pdf" })] } });
  await screen.findByText("invoice.pdf");
  fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));
  fireEvent.click(screen.getByRole("button", { name: "登记整组发票" }));
  expect(screen.getByLabelText("发票号码")).toHaveValue("");
  expect(screen.getByLabelText("开票税点（%）")).toHaveValue("");
  expect(screen.queryByText("invoice.pdf")).not.toBeInTheDocument();
  expect(post).toHaveBeenCalledTimes(1);
});

it("discards an open form when switching records", async () => {
  const view = render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "OLD-RECORD" } });
  get.mockResolvedValue(ok({ ...group, id: 4 }));
  view.rerender(<AppProviders><GroupInvoiceEditor groupId={4} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByLabelText("发票号码")).not.toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  expect(screen.getByLabelText("发票号码")).toHaveValue("");
  expect(post).not.toHaveBeenCalled();
});

it("discards an open form after identity changes even when invoice permission remains", async () => {
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "OLD-IDENTITY" } });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByLabelText("发票号码")).not.toBeInTheDocument());
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  expect(screen.getByLabelText("发票号码")).toHaveValue("");
  expect(post).not.toHaveBeenCalled();
});


it("shows the actual PM of each acceptance in the responsibility tab", async () => {
  get.mockResolvedValue(ok({ ...group, members: group.members.map((member, index) => ({ ...member, pm_name: index === 0 ? "甲项目真实PM" : "乙项目真实PM" })) }));
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.click(screen.getByRole("tab", { name: "责任人" }));
  expect(screen.getByText("甲项目真实PM")).toBeInTheDocument();
  expect(screen.getByText("乙项目真实PM")).toBeInTheDocument();
  expect(screen.getByText("待确认")).toBeInTheDocument();
});


it("uses each project's mentor when available and keeps unassigned mentors explicit", async () => {
  get.mockResolvedValue(ok({ ...group, members: group.members.map((member, index) => ({ ...member, pm_name: `项目PM${index}`, mentor_pm_name: index === 0 ? "甲项目带教PM" : "" })) }));
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.click(screen.getByRole("tab", { name: "责任人" }));
  expect(screen.getByText("甲项目带教PM")).toBeInTheDocument();
  const rows = screen.getByRole("table", { name: "验收项目责任人" }).querySelectorAll("tbody tr");
  expect(rows[1]).toHaveTextContent("未设置");
  expect(rows[1]).not.toHaveTextContent("甲项目带教PM");
  expect(post).not.toHaveBeenCalled();
});
