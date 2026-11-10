import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { fillDateInput } from "../../test/dateInput";
import { BillingApplicationDetail, BillingApplications, BillingCandidates } from "./BillingApplications";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import { InvoiceLedger } from "./FinanceLedgers";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const company = { company_id: 31, short_name: "开票主体甲", full_name: "甲公司有限公司" };
const members = [1, 2, 3].map(id => ({ batch_id: id, acceptance_id: id, version: 2, project_id: id === 3 ? 11 : 10, project_name: id === 3 ? "乙项目" : "甲项目", project_code: `P${id}`, acceptance_no: `A${id}`, amount: "0.10", target_amount: "0.10", customer_id: 7, company_id: 31, company_snapshot: company, customer_name: "同一客户", customer_full_name: "同一购买方", taxpayer_id: "TAX", field_access: fullFinanceAccess("invoice") }));
const application = { id: 9, version: 4, status: "SUBMITTED", company_id: 31, company_snapshot: company, customer_name: "同一客户", total_amount: "0.30", members, application_history: [], can_return: true, can_create_invoice: true, can_cancel: true, field_access: fullFinanceAccess("invoice") };
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.resetAllMocks(); window.history.replaceState(null, "", "/invoices"); get.mockResolvedValue(ok(application)); post.mockResolvedValue(ok({ id: 20 })); });
it("submits three accepted batches as one previewed PMO application", async () => {
  get.mockResolvedValue(ok({ count: 3, items: members }));
  render(<AppProviders><BillingCandidates allowed navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("A3");
  fireEvent.click(screen.getAllByRole("checkbox")[0]);
  fireEvent.click(screen.getByRole("button", { name: "预览开票申请" }));
  expect(within(screen.getByRole("dialog")).getByText("开票主体甲 · 甲公司有限公司")).toBeInTheDocument();
  expect(screen.getByText("合计 CNY 0.30 · 3 个验收批次" )).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "确认提交申请" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body.items).toEqual([1, 2, 3].map(acceptance_id => ({ acceptance_id, version: 2 })));
});
it("does not query PMO candidates without explicit operation permission", () => {
  render(<AppProviders><BillingCandidates allowed={false} navigate={vi.fn()} /></AppProviders>);
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "预览开票申请" })).not.toBeInTheDocument();
});
it("invoices a fixed application without any financial batch or amount selector", async () => {
  post.mockResolvedValueOnce(ok({ file_id: 42, original_name: "invoice.pdf" })).mockResolvedValueOnce(ok({ id: 20 }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记申请发票" }));
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("票面金额（CNY）")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("购买方名称")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-11-10");
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["invoice"], "invoice.pdf", { type: "application/pdf" })] } });
  await screen.findByText("invoice.pdf");
  fireEvent.click(screen.getByRole("button", { name: "确认登记发票" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][0]).toContain("/invoices/from-billing-application");
  expect(post.mock.calls[1][1].body).toMatchObject({ application_id: 9, version: 4, invoice_file_id: 42, invoice_no: "ONE" });
  expect(post.mock.calls[1][1].body).not.toHaveProperty("allocations");
  expect(post.mock.calls[1][1].body).not.toHaveProperty("amount");
});
it("requires a return reason and retains application version when the server reports stale state", async () => {
  post.mockRejectedValue(new Error("申请版本已变更，请刷新"));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "退回 PMO" }));
  fireEvent.click(screen.getByRole("button", { name: "确认退回" }));
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("退回原因"), { target: { value: "购买方需核实" } });
  fireEvent.click(screen.getByRole("button", { name: "确认退回" }));
  await screen.findByText("申请版本已变更，请刷新");
  expect(post.mock.calls[0][1].body).toMatchObject({ version: 4, reason: "购买方需核实" });
});
it("blocks mixed customer selection before creating an application", async () => {
  get.mockResolvedValue(ok({ count: 3, items: members.map((row, index) => ({ ...row, customer_id: index === 2 ? 99 : 7 })) }));
  render(<AppProviders><BillingCandidates allowed navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("A3");
  fireEvent.click(screen.getAllByRole("checkbox")[0]);
  expect(screen.getByRole("button", { name: "预览开票申请" })).toBeDisabled();
  expect(screen.getByText("只能合并同一客户、同一公司主体且购买方名称、税号一致的验收批次；缺少主体时请先完成归属核对")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it.each([99, null])("blocks a different or missing company (%s) even when the customer and buyer snapshot match", async companyId => {
  get.mockResolvedValue(ok({ count: 3, items: members.map((row, index) => ({ ...row, company_id: index === 2 ? companyId : 31 })) }));
  render(<AppProviders><BillingCandidates allowed navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("A3");
  fireEvent.click(screen.getAllByRole("checkbox")[0]);
  expect(screen.getByRole("button", { name: "预览开票申请" })).toBeDisabled();
  expect(screen.getByText("只能合并同一客户、同一公司主体且购买方名称、税号一致的验收批次；缺少主体时请先完成归属核对")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("shows the frozen company identity in application details without a finance company selector", async () => {
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  expect((await screen.findAllByText("开票主体甲 · 甲公司有限公司")).length).toBeGreaterThan(0);
  expect(screen.queryByRole("combobox", { name: "公司主体" })).not.toBeInTheDocument();
});
it("requires a real invoice file even when all invoice fields are entered", async () => {
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记申请发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-11-10");
  fireEvent.click(screen.getByRole("button", { name: "确认登记发票" }));
  await screen.findByText("请上传真实发票文件后确认开票");
  expect(post).not.toHaveBeenCalled();
});
it("keeps application amounts and invoice controls hidden without field metadata", async () => {
  get.mockResolvedValue(ok({ ...application, field_access: {}, members: members.map(row => ({ ...row, field_access: {} })) }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("开票申请 #9");
  expect(screen.queryByText("0.30")).not.toBeInTheDocument();
  expect(screen.queryByText("0.10")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记申请发票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "退回 PMO" })).not.toBeInTheDocument();
});
it("completes zero amount applications with a reason instead of creating an invoice", async () => {
  get.mockResolvedValue(ok({ ...application, total_amount: "0.00", can_create_invoice: false, can_complete_zero: true }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "确认无需开票" }));
  expect(screen.queryByRole("button", { name: "登记申请发票" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("处理原因"), { target: { value: "全部批次零金额" } });
  fireEvent.click(screen.getByRole("button", { name: "确认零金额处理" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][0]).toContain("/complete-zero");
  expect(post.mock.calls[0][1].body).toMatchObject({ version: 4, reason: "全部批次零金额" });
});
it("opens submitted billing applications by default in the invoice ledger", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [application] }));
  render(<AppProviders><InvoiceLedger canManage capabilities={{ ...EMPTY_CAPABILITIES, finance_fields: { invoice: fullFinanceAccess("invoice") } }} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("当前条件共 1 份申请");
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/billing-applications", expect.objectContaining({ params: { query: expect.objectContaining({ status: "SUBMITTED" }) } }));
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
});
it("does not send hidden financial filters from a bookmarked query", async () => {
  window.history.replaceState(null, "", "/invoices?application_status=SUBMITTED&application_search=secret");
  get.mockResolvedValue(ok({ count: 0, items: [] }));
  render(<AppProviders><BillingApplications finance access={{}} /></AppProviders>);
  await screen.findByText("当前条件共 0 份申请");
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/billing-applications", expect.objectContaining({ params: { query: { status: undefined, search: undefined, offset: 0, limit: 20 } } }));
  expect(screen.queryByRole("searchbox", { name: "搜索开票申请" })).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "开票申请状态" })).not.toBeInTheDocument();
});
it("retains a read-only application when the finance viewer cannot register invoices", async () => {
  render(<AppProviders><BillingApplicationDetail id={9} finance navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("开票申请 #9");
  expect(screen.getByText("0.30")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记申请发票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "退回 PMO" })).not.toBeInTheDocument();
});
it("identifies historical accepted batches that never had an acceptance number", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...members[0], acceptance_no: "" }] }));
  render(<AppProviders><BillingCandidates allowed navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("历史批次 #1")).toBeInTheDocument();
  expect(screen.queryByText(/undefined/)).not.toBeInTheDocument();
});
it.each([true, false])("warns before processing a changed application and retains the %s correction action", async finance => {
  get.mockResolvedValue(ok({ ...application, needs_reconfirmation: true, reconfirmation_reason: "验收金额已变化，请由 PMO 重新安排开票。", can_create_invoice: false, can_complete_zero: false }));
  render(<AppProviders><BillingApplicationDetail id={9} finance={finance} canManage navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("申请内容已变更，需要重新安排开票")).toBeInTheDocument();
  expect(screen.getByText("验收金额已变化，请由 PMO 重新安排开票。")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: finance ? "退回 PMO" : "取消申请" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记申请发票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认无需开票" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
