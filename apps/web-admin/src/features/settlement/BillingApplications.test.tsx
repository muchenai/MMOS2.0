import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from 'antd';
import { AppProviders } from "../../app/AppProviders";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { fillDateInput } from "../../test/dateInput";
import { BillingApplicationDetail, BillingApplications, BillingCandidates } from "./BillingApplications";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const company = { company_id: 31, short_name: "开票主体甲", full_name: "甲公司有限公司" };
const members = [1, 2, 3].map(id => ({ batch_id: id, acceptance_id: id, version: 2, project_id: id === 3 ? 11 : 10, project_name: id === 3 ? "乙项目" : "甲项目", project_code: `P${id}`, acceptance_no: `A${id}`, amount: "0.10", target_amount: "0.10", customer_id: 7, company_id: 31, company_snapshot: company, customer_name: "同一客户", customer_full_name: "同一购买方", taxpayer_id: "TAX", field_access: fullFinanceAccess("invoice") }));
const application = { id: 9, version: 4, status: "SUBMITTED", company_id: 31, company_snapshot: company, company_confirmed: true, company_confirmed_at: "2026-11-12T08:00:00Z", company_confirmed_by_id: 8, can_confirm_company: false, customer_name: "同一客户", total_amount: "0.30", members, application_history: [], can_return: true, can_create_invoice: true, can_cancel: true, field_access: fullFinanceAccess("invoice") };
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.resetAllMocks(); window.history.replaceState(null, "", "/invoices"); get.mockResolvedValue(ok(application)); post.mockResolvedValue(ok({ id: 20 })); });
it("submits three accepted batches as one previewed PMO application", async () => {
  get.mockResolvedValue(ok({ count: 3, items: members.map(row => ({ ...row, target_amount: "12000.10" })) }));
  render(<AppProviders><BillingCandidates allowed navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("A3");
  fireEvent.click(screen.getAllByRole("checkbox")[0]);
  fireEvent.click(screen.getByRole("button", { name: "预览开票申请" }));
  expect(within(screen.getByRole("dialog")).getByText("同一客户")).toBeInTheDocument();
  expect(within(screen.getByRole("dialog")).getAllByText("12,000.10")).toHaveLength(3);
  expect(screen.getByText("合计 36,000.30 元 · 3 个验收批次")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "确认提交申请" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body.items).toEqual([1, 2, 3].map(acceptance_id => ({ acceptance_id, version: 2 })));
});
it("discards a cancelled note for the same batch, another batch and another customer", async () => {
  get.mockResolvedValue(ok({ count: 3, items: members.map((row, i) => i < 2 ? row : { ...row, customer_id: 8, customer_name: "另一客户" }) }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><BillingCandidates allowed navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  const check = (id: number) => fireEvent.click(within(screen.getByRole('row', { name: new RegExp(`\\bA${id}\\b`) })).getByRole('checkbox'));
  await screen.findByText('A1');
  check(1);
  for (const [previous, next] of [[1, 1], [1, 2], [2, 3]]) {
    fireEvent.click(screen.getByRole('button', { name: '预览开票申请' }));
    const dialog = within(await screen.findByRole('dialog'));
    expect(dialog.getByLabelText('申请说明')).toHaveValue('');
    fireEvent.change(dialog.getByLabelText('申请说明'), { target: { value: `仅限批次 ${previous}` } });
    fireEvent.click(dialog.getByRole('button', { name: /^取\s*消$/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    if (previous !== next) { check(previous); check(next); }
  }
  fireEvent.click(screen.getByRole('button', { name: '预览开票申请' }));
  expect(within(await screen.findByRole('dialog')).getByText('另一客户')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '确认提交申请' }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ items: [{ acceptance_id: 3, version: 2 }], reason: '' });
});

it("retries an unchanged failed application with its original note and idempotency key", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [members[0]] }));
  post.mockRejectedValueOnce(new Error('网络中断'));
  render(<AppProviders><BillingCandidates allowed navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(within((await screen.findByText('A1')).closest('tr')!).getByRole('checkbox'));
  fireEvent.click(screen.getByRole('button', { name: '预览开票申请' }));
  fireEvent.change(screen.getByLabelText('申请说明'), { target: { value: '本批次说明' } });
  const submit = screen.getByRole('button', { name: '确认提交申请' });
  fireEvent.click(submit);
  await screen.findByText('网络中断');
  expect(screen.getByLabelText('申请说明')).toHaveValue('本批次说明');
  fireEvent.click(submit);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[0][1].body).toMatchObject({ reason: '本批次说明', idempotency_key: expect.any(String) });
  expect(post.mock.calls[1]).toEqual(post.mock.calls[0]);
});

it("does not query PMO candidates without explicit operation permission", () => {
  render(<AppProviders><BillingCandidates allowed={false} navigate={vi.fn()} /></AppProviders>);
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "预览开票申请" })).not.toBeInTheDocument();
});
it("invoices a fixed application without any financial batch or amount selector", async () => {
  post.mockResolvedValueOnce(ok({ file_id: 42, original_name: "invoice.pdf" })).mockResolvedValueOnce(ok({ id: 20 }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记发票" }));
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("票面金额（元）")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("购买方名称")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-11-10");
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["invoice"], "invoice.pdf", { type: "application/pdf" })] } });
  await screen.findByText("invoice.pdf");
  fireEvent.click(screen.getByRole("button", { name: "确认登记" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][0]).toContain("/invoices/from-billing-application");
  expect(post.mock.calls[1][1].body).toMatchObject({ application_id: 9, version: 4, invoice_file_id: 42, invoice_no: "ONE" });
  expect(post.mock.calls[1][1].body).not.toHaveProperty("allocations");
  expect(post.mock.calls[1][1].body).not.toHaveProperty("amount");
});
it("requires a rejection reason and retains application version when the server reports stale state", async () => {
  post.mockRejectedValue(new Error("申请版本已变更，请刷新"));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  const reject = await screen.findByRole("button", { name: "驳回申请" });
  expect(reject).toHaveClass("ant-btn-dangerous");
  fireEvent.click(reject);
  fireEvent.click(screen.getByRole("button", { name: "确认驳回" }));
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("驳回原因"), { target: { value: "购买方需核实" } });
  fireEvent.click(screen.getByRole("button", { name: "确认驳回" }));
  await screen.findByText("申请版本已变更，请刷新");
  expect(post.mock.calls[0][0]).toBe("/api/v1/annotation-projects/finance/billing-applications/{application_id}/return");
  expect(post.mock.calls[0][1].body).toMatchObject({ version: 4, reason: "购买方需核实" });
});
it("puts status and actions in the header, drops refresh and keeps the register action primary", async () => {
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  const header = within((await screen.findByRole("heading", { name: "开票申请 #9" })).closest("header")!);
  expect(header.getByText("待财务开票")).toBeInTheDocument();
  expect(header.getByRole("button", { name: "返回列表" })).toBeInTheDocument();
  const actions = header.getAllByRole("button").filter(button => button.closest(".erp-detail-header-actions"));
  expect(actions.map(button => button.textContent)).toEqual(["驳回申请", "登记发票"]);
  expect(actions[1]).toHaveClass("ant-btn-primary");
  expect(screen.queryByRole("button", { name: "刷新申请" })).not.toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "开票信息" })).queryByRole("button")).not.toBeInTheDocument();
});
it("summarises the application with a formatted amount, copyable tax id and only readable facts", async () => {
  get.mockResolvedValue(ok({ ...application, total_amount: "5300.00", reason: "合并开票", customer_full_name: "购买方甲", taxpayer_id: "TAX-COPY", invoice_project_name: "数据服务", tax_classification_code: "CODE-1", payment_terms_days: null, closed_reason: "" }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  const info = within(await screen.findByRole("region", { name: "开票信息" }));
  expect(info.getByText("同一客户")).toBeInTheDocument();
  expect(info.getByText("合并开票")).toBeInTheDocument();
  expect(info.getByLabelText("开票总金额")).toHaveTextContent("开票总金额¥5,300.00");
  expect(info.getByText("TAX-COPY").closest(".ant-typography")?.querySelector(".ant-typography-copy")).not.toBeNull();
  expect(info.getByText("开票主体甲 · 甲公司有限公司")).toBeInTheDocument();
  expect(info.queryByText("账期天数")).not.toBeInTheDocument();
  expect(info.queryByText("处理说明")).not.toBeInTheDocument();
  expect(screen.queryByText("无权查看")).not.toBeInTheDocument();
});
it("highlights a rejection reason only when one exists", async () => {
  get.mockResolvedValue(ok({ ...application, status: "RETURNED", closed_reason: "购买方税号有误", can_return: false, can_create_invoice: false }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  const info = within(await screen.findByRole("region", { name: "开票信息" }));
  expect(info.getByText("驳回原因")).toBeInTheDocument();
  expect(info.getByText("购买方税号有误")).toBeInTheDocument();
  expect(screen.getByText("已驳回")).toBeInTheDocument();
});
it("lists members in a counted card and the history as a newest-first timeline", async () => {
  get.mockResolvedValue(ok({ ...application, application_history: [
    { id: 1, action: "SUBMITTED", reason: "合并开票", created_at: "2026-11-10T08:00:00Z", field_access: fullFinanceAccess("invoice") },
    { id: 3, action: "RETURNED", reason: "税号有误", created_at: "2026-11-12T08:00:00Z", field_access: fullFinanceAccess("invoice") },
    { id: 2, action: "COMPANY_CONFIRMED", reason: "", created_at: "2026-11-11T08:00:00Z", field_access: fullFinanceAccess("invoice") },
  ] }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  const members = within(await screen.findByRole("region", { name: "开票明细" }));
  expect(members.getByText("共 3 项")).toBeInTheDocument();
  expect(members.getAllByRole("columnheader").map(cell => cell.textContent)).toEqual(["项目", "来源主体", "验收编号", "金额（元）", "验收资料"]);
  expect(members.getAllByText("0.10")[0].closest("td")).toHaveClass("billing-detail-money");
  expect(members.queryByRole("button")).not.toBeInTheDocument();
  const history = within(screen.getByRole("region", { name: "申请记录" }));
  expect(history.queryByRole("table")).not.toBeInTheDocument();
  expect(history.getAllByRole("listitem").map(item => item.querySelector("strong")?.textContent)).toEqual(["驳回申请", "确认主体", "提交申请"]);
  expect(history.getByText("税号有误")).toBeInTheDocument();
});
it("blocks mixed customer selection before creating an application", async () => {
  get.mockResolvedValue(ok({ count: 3, items: members.map((row, index) => ({ ...row, customer_id: index === 2 ? 99 : 7 })) }));
  render(<AppProviders><BillingCandidates allowed navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("A3");
  fireEvent.click(screen.getAllByRole("checkbox")[0]);
  expect(screen.getByRole("button", { name: "预览开票申请" })).toBeDisabled();
  expect(screen.getByText("只能合并同一客户的验收批次")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it.each([99, null])("allows different or absent company (%s) for the same customer", async companyId => {
  get.mockResolvedValue(ok({ count: 3, items: members.map((row, index) => ({ ...row, company_id: index === 2 ? companyId : 31 })) }));
  render(<AppProviders><BillingCandidates allowed navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("A3");
  fireEvent.click(screen.getAllByRole("checkbox")[0]);
  expect(screen.getByRole("button", { name: "预览开票申请" })).toBeEnabled();
  expect(post).not.toHaveBeenCalled();
});
it("requires explicit confirmation before invoice registration", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/companies") ? { count: 1, items: [{ company_id: 55, status: "ACTIVE", short_name: "主体乙", full_name: "乙公司", taxpayer_id: "TAX55", invoice_project_name: "服务乙", tax_classification_code: "CODE55", payment_terms_days: 0 }] } : { ...application, company_confirmed: false, company_confirmed_at: null, company_confirmed_by_id: null, can_confirm_company: true, can_create_invoice: false })));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("待确认")).toBeInTheDocument();
  const guide = screen.getByRole("region", { name: "确认开票主体" });
  const info = screen.getByRole("region", { name: "开票信息" });
  expect(guide.compareDocumentPosition(info) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(info).queryByText("公司主体")).not.toBeInTheDocument();
  expect(within(info).getByText("确认开票主体后显示购买方抬头信息。")).toBeInTheDocument();
  const register = screen.getByRole("button", { name: "登记发票" });
  expect(register).toBeDisabled();
  expect(register.closest(".erp-detail-header-actions")).not.toBeNull();
  fireEvent.mouseEnter(register.parentElement!);
  expect(await screen.findByText("请先确认开票主体")).toBeInTheDocument();
  fireEvent.mouseDown(await within(guide).findByRole("combobox", { name: "公司主体" }));
  fireEvent.click(await screen.findByText("主体乙 · 乙公司"));
  expect(screen.getByText("TAX55")).toBeInTheDocument();
  expect(screen.getByText("服务乙")).toBeInTheDocument();
  expect(screen.getByText("0")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "确认主体" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][0]).toBe("/api/v1/annotation-projects/finance/billing-applications/{application_id}/confirm-company");
  expect(post.mock.calls[0][1].body).toMatchObject({ company_id: 55, version: 4, idempotency_key: expect.any(String) });
});
it("requires a real invoice file even when all invoice fields are entered", async () => {
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-11-10");
  fireEvent.click(screen.getByRole("button", { name: "确认登记" }));
  await screen.findByText("请上传真实发票文件后确认开票");
  expect(post).not.toHaveBeenCalled();
});
it("keeps application amounts and invoice controls hidden without field metadata", async () => {
  get.mockResolvedValue(ok({ ...application, field_access: {}, members: members.map(row => ({ ...row, field_access: {} })) }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("开票申请 #9");
  expect(screen.queryByText("0.30")).not.toBeInTheDocument();
  expect(screen.queryByText("0.10")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "驳回申请" })).not.toBeInTheDocument();
});
it("completes zero amount applications with a reason instead of creating an invoice", async () => {
  get.mockResolvedValue(ok({ ...application, total_amount: "0.00", company_confirmed: false, company_id: null, can_create_invoice: false, can_complete_zero: true }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("无需绑定")).toBeInTheDocument();
  expect(screen.queryByText("待确认")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "无需开票" }));
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("处理原因"), { target: { value: "全部批次零金额" } });
  fireEvent.click(screen.getByRole("button", { name: "确认无需开票" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][0]).toContain("/complete-zero");
  expect(post.mock.calls[0][1].body).toMatchObject({ version: 4, reason: "全部批次零金额" });
});
it("keeps submitted billing applications available through their finance list", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [application] }));
  render(<AppProviders><BillingApplications finance access={fullFinanceAccess("invoice")} navigate={vi.fn()} /></AppProviders>);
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
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "驳回申请" })).not.toBeInTheDocument();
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
  expect(screen.getByRole("button", { name: finance ? "驳回申请" : "取消申请" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "无需开票" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it.each([0, 45])("shows confirmed buyer facts and terms (%s) and permits replacing the company", async terms => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/companies") ? { count: 0, items: [] } : { ...application, can_confirm_company: true, company_confirmed_by_name: "财务小陈", customer_full_name: "财务购买方", taxpayer_id: "FIN-TAX", invoice_project_name: "财务服务", tax_classification_code: "FIN-CODE", payment_terms_days: terms, application_history: [{ id: 1, action: "COMPANY_CONFIRMED", created_at: "2026-11-12T08:00:00Z", reason: "主体乙", actor_id: 8, field_access: fullFinanceAccess("invoice") }] })));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("财务购买方")).toBeInTheDocument();
  expect(screen.getByText("FIN-TAX")).toBeInTheDocument();
  expect(screen.getByText("FIN-CODE")).toBeInTheDocument();
  expect(screen.getByText(String(terms))).toBeInTheDocument();
  expect(screen.getByText("确认时间")).toBeInTheDocument();
  expect(screen.getByText("财务小陈")).toBeInTheDocument();
  expect(screen.queryByText("同一购买方")).not.toBeInTheDocument();
  // A confirmed company hides the guide; replacing it reopens the guide from the facts grid.
  expect(screen.queryByRole("combobox", { name: "公司主体" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "更换主体" }));
  expect(screen.getByRole("region", { name: "更换开票主体" })).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "公司主体" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认主体" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: "更换主体" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "取消更换" }));
  expect(screen.queryByRole("combobox", { name: "公司主体" })).not.toBeInTheDocument();
});

it("permits authorized invoice registration when confirmation audit time is hidden", async () => {
  get.mockResolvedValue(ok({ ...application, company_confirmed: true, company_confirmed_at: null, company_confirmed_by_id: null }));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "登记发票" })).toBeEnabled();
  expect(screen.queryByText("待确认")).not.toBeInTheDocument();
  expect(screen.queryByText("确认时间")).not.toBeInTheDocument();
});

it.each([false, true])("shows company preview only for changed financial facts (changed=%s)", async changed => {
  const facts = { full_name: "购买方甲", taxpayer_id: "TAX31", invoice_project_name: "服务甲", tax_classification_code: "CODE31", payment_terms_days: 0 };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/companies") ? { count: 1, items: [{ ...facts, company_id: 31, status: "ACTIVE", short_name: "主体甲", taxpayer_id: changed ? "NEW-TAX31" : facts.taxpayer_id }] } : { ...application, can_confirm_company: true, customer_full_name: facts.full_name, taxpayer_id: facts.taxpayer_id, invoice_project_name: facts.invoice_project_name, tax_classification_code: facts.tax_classification_code, payment_terms_days: 0 })));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "更换主体" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认主体" })).toBeEnabled());
  expect(screen.getAllByText("购买方甲")).toHaveLength(changed ? 2 : 1);
  if (changed) {
    expect(screen.getByText("NEW-TAX31")).toBeInTheDocument();
    expect(screen.getByText("待确认")).toBeInTheDocument();
  } else {
    expect(screen.queryByText("待确认")).not.toBeInTheDocument();
  }
});

it("keeps a pending company visible to PMO viewers who cannot confirm it", async () => {
  get.mockResolvedValue(ok({ ...application, company_confirmed: false, company_confirmed_at: null, company_confirmed_by_id: null, can_confirm_company: false, can_create_invoice: false }));
  render(<AppProviders><BillingApplicationDetail id={9} canManage navigate={vi.fn()} /></AppProviders>);
  const info = within(await screen.findByRole("region", { name: "开票信息" }));
  expect(info.getByText("公司主体")).toBeInTheDocument();
  expect(info.getByText("待确认")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "确认开票主体" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "取消申请" })).not.toHaveClass("ant-btn-dangerous");
});

it("rejects zero or oversized quantity/unit price, trims tax rate, and clears stale errors on modal reopen", async () => {
  post.mockRejectedValueOnce(new Error("开票服务暂时不可用"));
  render(<AppProviders><BillingApplicationDetail id={9} finance canManage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "驳回申请" }));
  fireEvent.change(screen.getByLabelText("驳回原因"), { target: { value: "首次失败" } });
  fireEvent.click(screen.getByRole("button", { name: "确认驳回" }));
  await screen.findByText("开票服务暂时不可用");
  fireEvent.click(screen.getByRole("button", { name: /^取\s*消$/ }));
  fireEvent.click(screen.getByRole("button", { name: "驳回申请" }));
  expect(screen.queryByText("开票服务暂时不可用")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /^取\s*消$/ }));

  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  fireEvent.change(screen.getByLabelText("数量"), { target: { value: "0" } });
  fireEvent.change(screen.getByLabelText("单价"), { target: { value: "9".repeat(30) } });
  fireEvent.change(screen.getByLabelText("开票税点（%）"), { target: { value: " 6 " } });
  fireEvent.click(screen.getByRole("button", { name: "确认登记" }));
  expect((await screen.findAllByText(/请输入大于 0 的数字/)).length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByText("税率须为 0—100")).not.toBeInTheDocument();
});
