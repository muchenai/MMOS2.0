import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { Suspense } from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AppRoutes } from "../../app/AppRoutes";
import { buildNavigation } from "../../app/navigation";
import { activeNavigationKey } from "../../app/router";
import { buildBreadcrumbs } from "../../app/breadcrumbs";
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import type { Capabilities, Schema } from "../projects/api";
import type { FieldAccessMap } from '../../shared/finance/fieldAccess';
import { sourceDiagnostic } from "./presentation";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data: withFinanceFields(data, "finance_approval"), response: new Response() });
const viewer: Capabilities = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { finance_approval: fullFinanceAccess('finance_approval') }, operations: { "integration.view_finance_approval": true } };
const reader: Capabilities = { ...viewer, operations: { ...viewer.operations, "integration.read_finance_approval": true } };
const record: Schema["FinanceApprovalRecordOut"] = {
  field_access: fullFinanceAccess("finance_approval"),
  serial_number: "202611030104",
  id: 7, version: 2, approval_type: "PROJECT_PAYMENT", source_approval_code: "definition-A", source_instance_code: "instance-A", source_bound: true,
  conclusion: "APPROVED", approved_amount: "120.50", currency: "CNY", project_code: "P-7", project_name: "真实项目", project_match: "MATCHED", match_reason: "",
  invoice_number: "", invoice_confirmed: false, read_status: "FAILED", read_at: "2026-10-28T02:00:00Z", last_attempt_at: "2026-10-28T03:00:00Z", last_success_at: "2026-10-28T02:00:00Z", failure_reason: "finance_approval_rejected", can_retry: true,
  created_at: "2026-10-28T01:00:00Z", updated_at: "2026-10-28T03:00:00Z", paid_amount: null, unpaid_amount: null, payment_status: null, cost_status: null,
};
const detail: Schema["FinanceApprovalDetailOut"] = { ...record, application: { field_access: fullFinanceAccess("finance_approval"), reason: "真实申请内容", requested_amount: null, serial_number: null, source_status: null, reverted: null, payment_date: null, payment_details: [], source_fields_status: "unavailable" }, attachments: [{ field_access: fullFinanceAccess("finance_approval"), name: "结算资料.pdf", source_reference: "source-file-reference", source_field_id: "attachment-widget", status: "UNAVAILABLE", reason: "附件访问权限未取得" }], jobs: [] };
const listed: Schema["FinanceApprovalPage"] = { field_access: fullFinanceAccess("finance_approval"), count: 1, summary: { PROJECT_PAYMENT: 1, EXPENSE_CLAIM: 2, CORPORATE_PAYMENT: 0, LOAN_REQUEST: 0 }, connection: { state: "UNVERIFIED", reason: "尚未完成真实接口读取验证" }, items: [record] };
const navigate = vi.fn();
it.each(['hidden', 'missing'] as const)('opens an unfiltered neutral approval list with %s type metadata', async mode => {
  const access: FieldAccessMap = mode === 'missing' ? {} : { reason: { read: 'full', editable: false, exportable: false }, approval_type: { read: 'hidden', editable: false, exportable: false } };
  const caps = { ...viewer, finance_fields: { finance_approval: access } };
  window.history.replaceState(null, '', '/finance/approvals?approval_search=secret&approval_read_status=FAILED');
  get.mockResolvedValue({ data: { count: 1, items: [{ ...record, approval_type: null, reason: '可读事由', field_access: access }], field_access: access, summary: {}, connection: { state: 'UNVERIFIED', reason: '' } }, response: new Response() });
  page('/finance/approvals', caps);
  const list = await screen.findByRole('region', { name: '审批记录' });
  expect(list).toHaveAttribute('id', 'page-title');
  expect(within(list).queryByRole('heading', { name: '审批记录' })).not.toBeInTheDocument();
  const toolbar = within(within(list).getByRole('search', { name: '审批记录筛选' }));
  expect(toolbar.getByRole('combobox', { name: '同步状态' })).toBeVisible();
  expect(toolbar.getByRole('button', { name: /刷\s*新/ })).toBeVisible();
  await screen.findByRole('button', { name: '查看详情' });
  const query = get.mock.calls[0][1].params.query;
  expect(query.approval_type).toBeUndefined();
  expect(query.q).toBe(mode === 'missing' ? undefined : 'secret');
  expect(query.read_status).toBe('FAILED');
  if (mode === 'missing') expect(toolbar.queryByRole('searchbox')).not.toBeInTheDocument();
  else expect(toolbar.getByRole('searchbox', { name: '搜索审批记录' })).toHaveValue('secret');
  fireEvent.click(screen.getByRole('button', { name: '查看详情' }));
  expect(new URL(navigate.mock.calls[0][0], window.location.origin).pathname).toBe('/finance/approvals/records/7');
  const item = buildNavigation({ capabilities: caps, canReadAudit: false }).find(item => item.key === 'finance-management')?.children?.find(item => item.key === '/finance/approvals');
  expect(item?.children).toBeUndefined();
  const navigation = buildNavigation({ capabilities: caps, canReadAudit: false });
  expect(buildBreadcrumbs('/finance/approvals', 'MMOS', navigation).map(item => item.label)).not.toContain('项目付款');
  expect(activeNavigationKey('/finance/approvals', false)).toBe('/finance/approvals');
});
it('does not fetch a typed category when approval type is hidden', () => {
  page('/finance/approvals/expense-claim', { ...viewer, finance_fields: { finance_approval: {} } });
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByRole('region', { name: '费用报销' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看审批记录' }));
  expect(navigate).toHaveBeenCalledWith('/finance/approvals');
});
it('keeps a type-hidden neutral detail usable and returns to the neutral list', async () => {
  get.mockResolvedValue({ data: { ...detail, approval_type: null, field_access: { reason: { read: 'full', editable: false, exportable: false } }, application: { ...detail.application, field_access: {} }, attachments: [] }, response: new Response() });
  page('/finance/approvals/records/7', { ...viewer, finance_fields: { finance_approval: {} } });
  await screen.findByText('审批详情');
  await screen.findByText('原申请内容');
  expect(navigate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '返回审批列表' }));
  expect(navigate).toHaveBeenCalledWith('/finance/approvals');
});
it('renders compact list hidden composite facts as permission markers, preserving readable amounts', async () => {
  const access = Object.fromEntries(['serial_number', 'project_name', 'project_code', 'project_match', 'match_reason', 'payment_status', 'unpaid_amount', 'invoice_confirmed', 'invoice_number', 'currency'].map(key => [key, { read: 'hidden', editable: false, exportable: false }]));
  get.mockResolvedValue({ data: { ...listed, items: [{ ...record, serial_number: null, project_name: null, project_code: null, project_match: null, match_reason: null, payment_status: null, unpaid_amount: null, invoice_confirmed: null, invoice_number: null, paid_amount: '80.00', field_access: { ...access, paid_amount: { read: 'full', editable: false, exportable: false } } }] }, response: new Response() });
  page('/finance/approvals/expense-claim');
  await screen.findByRole('button', { name: '查看详情' });
  for (const text of ['项目待核对', '尚无可核对付款结果', '付款结果未接入', '待核实', '待确认']) expect(screen.queryByText(text)).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '查看项目匹配原因' })).not.toBeInTheDocument();
  expect(screen.getByText(/80.00/)).toBeVisible();
  expect(screen.getAllByText('无权限').length).toBeGreaterThanOrEqual(5);
});
it('does not offer a project-match popover when its reason is hidden', async () => {
  get.mockResolvedValue({ data: { ...listed, items: [{ ...record, project_match: 'UNMATCHED', match_reason: null, field_access: { project_match: { read: 'full', editable: false, exportable: false } } }] }, response: new Response() });
  page('/finance/approvals/expense-claim');
  await screen.findByRole('button', { name: '查看详情' });
  expect(screen.queryByRole('button', { name: '查看项目匹配原因' })).not.toBeInTheDocument();
});
it.each([
  { invoice_confirmed: false, invoice_number: '', label: '待核实' },
  { invoice_confirmed: false, invoice_number: 'INV', label: '待确认' },
  { invoice_confirmed: true, invoice_number: 'INV', label: '已确认' },
])('retains actual readable compact invoice result $label', async ({ label, ...facts }) => {
  get.mockResolvedValue({ data: { ...listed, items: [{ ...record, ...facts, field_access: { invoice_confirmed: { read: 'full', editable: false, exportable: false }, invoice_number: { read: 'full', editable: false, exportable: false }, payment_status: { read: 'full', editable: false, exportable: false }, paid_amount: { read: 'full', editable: false, exportable: false }, unpaid_amount: { read: 'full', editable: false, exportable: false } } }] }, response: new Response() });
  page('/finance/approvals/expense-claim');
  expect(await screen.findByText(label)).toBeVisible();
  expect(screen.getByText('尚无可核对付款结果')).toBeVisible();
});
it.each([true, false])('preserves readable invoice confirmation %s as an actual business state', async confirmed => {
  get.mockResolvedValue(ok({ ...detail, approval_type: 'EXPENSE_CLAIM', invoice_confirmed: confirmed }));
  page('/finance/approvals/expense-claim/records/7');
  expect(await screen.findByText(confirmed ? '已确认' : '未确认')).toBeVisible();
});
it.each([true, false])('distinguishes a revoked invoice confirmation and payment/project facts from genuine %s', async confirmed => {
  get.mockResolvedValue(ok({ ...detail, approval_type: 'EXPENSE_CLAIM', invoice_confirmed: confirmed, project_name: '', paid_amount: null,
    field_access: { ...fullFinanceAccess('finance_approval'), invoice_confirmed: { read: 'hidden', editable: false, exportable: false }, project_name: { read: 'hidden', editable: false, exportable: false }, paid_amount: { read: 'hidden', editable: false, exportable: false }, unpaid_amount: { read: 'hidden', editable: false, exportable: false }, payment_difference: { read: 'hidden', editable: false, exportable: false } } }));
  page('/finance/approvals/expense-claim/records/7');
  await screen.findByText('真实申请内容');
  expect(screen.queryByText(confirmed ? '已确认' : '未确认')).not.toBeInTheDocument();
  expect(screen.queryByText('未匹配')).not.toBeInTheDocument();
  expect(screen.queryByText('尚无可核对付款结果')).not.toBeInTheDocument();
  expect(screen.getAllByText('无权限').length).toBeGreaterThanOrEqual(5);
});
it('compacts expenses while preserving amount and failure evidence', async () => {
  page('/finance/approvals/expense-claim');
  await screen.findByText('202611030104');
  expect(screen.getAllByRole('columnheader')).toHaveLength(9);
  expect(screen.getByRole('columnheader', { name: '审批金额' })).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: '结算情况' })).toBeInTheDocument();
  expect(screen.queryByRole('columnheader', { name: '本次失败原因' })).not.toBeInTheDocument();
  expect(screen.getByText('120.50 CNY')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看同步失败原因' }));
  expect(await screen.findByText('飞书审批接口拒绝访问，请核对财务应用的授权和可访问范围。')).toBeInTheDocument();
});

it('groups expense details without losing invoice and technical information', async () => {
  get.mockResolvedValue(ok({ ...detail, approval_type: 'EXPENSE_CLAIM' }));
  page('/finance/approvals/expense-claim/records/7', reader);
  await screen.findByText('真实申请内容');
  for (const name of ['审批概况', '项目关联', '付款情况', '发票核验']) expect(screen.getByRole('region', { name })).toBeInTheDocument();
  expect(screen.queryByText('记录编号')).not.toBeInTheDocument();
  fireEvent.click(screen.getByText('读取记录与技术信息'));
  expect(screen.getByText('记录编号')).toBeInTheDocument();
});
it.each([['CORPORATE_PAYMENT', 'corporate-payment', '付款状态'], ['LOAN_REQUEST', 'loan-request', '放款状态']])('shows only relevant list fields for %s', async (type, slug, status) => {
  get.mockResolvedValue(ok({ ...listed, items: [{ ...record, approval_type: type, serial_number: '202611030104', reason: '真实事由', paid_amount: '80.00', unpaid_amount: '40.50', payment_status: 'PARTIAL' }] }));
  page(`/finance/approvals/${slug}`);
  await screen.findByText('202611030104');
  expect(screen.getByText('80.00 CNY')).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: status })).toBeInTheDocument();
  for (const name of ['项目名称', '项目编号', '项目匹配', '项目成本', '报销发票号码']) expect(screen.queryByRole('columnheader', { name })).not.toBeInTheDocument();
});

it.each(['CORPORATE_PAYMENT', 'LOAN_REQUEST'])('omits project and expense invoice blocks on %s details', async type => {
  get.mockResolvedValue(ok({ ...detail, approval_type: type }));
  page('/finance/approvals/records/7');
  await screen.findByText('真实申请内容');
  for (const name of ['项目名称', '项目编号', '项目匹配结果', '成本归集', '报销发票号码', '发票确认']) expect(screen.queryByText(name)).not.toBeInTheDocument();
});
function page(path: string, capabilities: Capabilities = viewer) {
  return render(<AppProviders><Suspense fallback={<span>加载页面</span>}><AppRoutes path={path} user={{ id: 1, employee_no: "E1", display_name: "财务", permissions: [] }} capabilities={capabilities} capabilitiesFailed={false} canReadAudit={false} navigate={navigate} /></Suspense></AppProviders>);
}
beforeEach(() => {
  window.history.replaceState(null, "", "/");
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/{record_id}") ? detail : listed)));
  post.mockResolvedValue(ok({ id: 10, record_id: 7, generation: 3, state: "PENDING", trigger: "MANUAL", attempt_count: 0, error_code: "", event_status: "", created_at: "2026-10-28T04:00:00Z", last_attempt_at: null, next_attempt_at: null, completed_at: null }));
});

it.each(["LEGACY", "GRANULAR"] as const)("uses only the independent finance approval grant for navigation in %s", permissions_mode => {
  const menu = buildNavigation({ capabilities: { ...viewer, permissions_mode }, canReadAudit: false });
  expect(menu.find(item => item.key === "finance-management")?.children).toContainEqual(expect.objectContaining({ key: "/finance/approvals", label: "审批与付款" }));
  expect(JSON.stringify(buildNavigation({ capabilities: { ...EMPTY_CAPABILITIES, permissions_mode, can_view_projects: true, can_view_settlement: true, can_manage_settlement: true }, canReadAudit: false }))).not.toContain("/finance/approvals");
});

it.each(["annotation.view_settlement_invoice", "annotation.view_settlement_receipt", "integration.view_approval_events", "integration.read_finance_approval"])("does not read finance approvals with only %s", operation => {
  page("/finance/approvals/records/7", { ...EMPTY_CAPABILITIES, finance_access: true, operations: { [operation]: true } });
  expect(screen.getByText("对象不存在或当前账号无权访问")).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it("opens the single project payment list from the grouped approval landing page", async () => {
  page("/finance/approvals");
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/finance/approvals/project-payment", { replace: true }));
  expect(get).not.toHaveBeenCalled();
});

it("preserves a bookmarked record and its return filters for a module-only reader", async () => {
  window.history.replaceState(null, '', '/finance/part-time-settlements/7?return_to=%2Ffinance%2Fpart-time-settlements%3Fapproval_page%3D2');
  page('/finance/part-time-settlements/7', { ...EMPTY_CAPABILITIES, operations: { 'annotation.view_part_time_settlements_all': true } });
  expect(navigate).toHaveBeenCalledWith('/finance/approvals/project-payment/records/7?return_to=%2Ffinance%2Fapprovals%2Fproject-payment%3Fapproval_page%3D2', { replace: true });
  expect(get).not.toHaveBeenCalled();
});

it("offers four independent child menus and preserves category breadcrumbs and selection", () => {
  const menu = buildNavigation({ capabilities: viewer, canReadAudit: false });
  const children = menu.find(item => item.key === "finance-management")?.children?.find(item => item.key === "/finance/approvals")?.children;
  expect(children?.map(item => [item.key, item.label])).toEqual([
    ["/finance/approvals/project-payment", "项目付款"], ["/finance/approvals/expense-claim", "费用报销"],
    ["/finance/approvals/corporate-payment", "对公付款"], ["/finance/approvals/loan-request", "借款"],
  ]);
  for (const child of children ?? []) {
    expect(activeNavigationKey(child.key)).toBe(child.key);
    expect(activeNavigationKey(`${child.key}/records/7`)).toBe(child.key);
    expect(buildBreadcrumbs(child.key, "MMOS", menu).map(item => item.label)).toEqual(["MMOS", "财务", "审批与付款", child.label]);
    expect(buildBreadcrumbs(`${child.key}/records/7`, "MMOS", menu).map(item => item.label)).toEqual(["MMOS", "财务", "审批与付款", child.label, "审批详情"]);
  }
});

it("hides successful source notices but retains row failures", async () => {
  get.mockResolvedValue(ok({ ...listed, connection: { state: "READ_SUCCEEDED", reason: "最近一次审批读取成功" } }));
  page("/finance/approvals/expense-claim");
  await screen.findByRole("columnheader", { name: "飞书审批单号" });
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.getByText("读取失败")).toBeInTheDocument();
});

it.each(["NOT_CONFIGURED", "READ_FAILED"])("retains actionable source warning for %s", async state => {
  get.mockResolvedValue(ok({ ...listed, connection: { state, reason: "finance_approval_rejected" } }));
  page("/finance/approvals/expense-claim");
  expect(await screen.findByRole("alert")).toHaveTextContent("飞书审批接口拒绝访问");
});

it("opens expense detail URLs and returns to the record's category", async () => {
  get.mockResolvedValue(ok({ ...detail, approval_type: 'EXPENSE_CLAIM' }));
  page("/finance/approvals/expense-claim/records/7");
  await screen.findByText("真实申请内容");
  fireEvent.click(screen.getByRole("button", { name: "返回审批列表" }));
  expect(navigate).toHaveBeenCalledWith("/finance/approvals/expense-claim");
});

it.each(["/finance/approvals/records/7", "/finance/approvals/loan-request/records/7"])("canonicalizes %s using the loaded record type without losing return filters", async path => {
  window.history.replaceState(null, "", path + "?return_to=%2Ffinance%2Fapprovals%2Fproject-payment%3Fapproval_page%3D2");
  page(path);
  await screen.findByText("真实申请内容");
  expect(navigate).toHaveBeenCalledWith("/finance/approvals/project-payment/records/7" + window.location.search, { replace: true });
});

it("uses the category URL and search when loading a paginated list", async () => {
  page("/finance/approvals/expense-claim");
  await screen.findByRole("columnheader", { name: "飞书审批单号" });
  expect(get).toHaveBeenCalledWith("/api/v1/integrations/finance-approvals", expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: "EXPENSE_CLAIM", offset: 0, limit: 20 }) } }));
  const list = screen.getByRole("region", { name: "费用报销" });
  expect(within(list).queryByRole("heading", { name: "费用报销" })).not.toBeInTheDocument();
  const toolbar = within(within(list).getByRole("search", { name: "费用报销筛选" }));
  expect(toolbar.getByRole("combobox", { name: "同步状态" })).toBeVisible();
  expect(toolbar.getByRole("button", { name: /刷\s*新/ })).toBeVisible();
  const search = toolbar.getByRole("searchbox", { name: "搜索审批记录" });
  fireEvent.change(search, { target: { value: "P-7" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/integrations/finance-approvals", expect.objectContaining({ params: { query: expect.objectContaining({ q: "P-7", offset: 0 }) } })));
});

it("retains the successful source facts while clearly displaying the failed latest attempt", async () => {
  get.mockResolvedValue(ok({ ...detail, project_match: "NOT_APPLICABLE" }));
  page("/finance/approvals/records/7");
  expect(await screen.findByText("真实申请内容")).toBeInTheDocument();
  expect(screen.getAllByText("120.50 CNY").length).toBeGreaterThan(0);
  expect(screen.getByText("本次读取失败，保留上次成功内容。")).toBeInTheDocument();
  // A view-only user sees the failure notice but not the read diagnostics or Feishu coordinates.
  expect(screen.queryByText("读取记录与技术信息")).not.toBeInTheDocument();
  expect(screen.queryByText("最后成功读取时间")).not.toBeInTheDocument();
  expect(screen.queryByText("source-file-reference")).not.toBeInTheDocument();
  expect(screen.queryByText("instance-A")).not.toBeInTheDocument();
  expect(screen.getByText("不适用")).toBeInTheDocument();
  expect(screen.queryByText("NOT_APPLICABLE")).not.toBeInTheDocument();
  expect(screen.queryByText("尚未接入")).not.toBeInTheDocument();
  expect(screen.getByText("未知")).toBeInTheDocument();
  expect(screen.queryByText("0.00")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /付款|审批通过|驳回/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "重新读取" })).not.toBeInTheDocument();
});

it("words every read and configuration diagnostic in terms of the Feishu approval, not an internal 来源", () => {
  const codes = ["finance_approval_not_configured", "finance_approval_rejected", "finance_approval_unavailable", "finance_approval_source_invalid",
    "finance_approval_fields_unconfirmed", "finance_approval_source_unconfigured", "finance_approval_observation_not_configured",
    "finance_approval_queue_unavailable", "finance_approval_read_unavailable", "finance_approval_read_exhausted", "finance_approval_source_changed",
    "finance_approval_event_conflict", "finance_approval_amount_missing", "finance_approval_fields_invalid", "finance_approval_currency_unconfirmed",
    "finance_approval_attachment_unconfirmed", "part_time_attachment_changed"];
  for (const code of codes) {
    const text = sourceDiagnostic(code);
    expect(text, code).not.toBe(code);
    expect(text, code).not.toContain("来源");
  }
  expect(sourceDiagnostic("finance_approval_source_changed")).toBe("飞书审批读取配置已变更，请核对后重新读取。");
});

it("keeps unavailable attachment references without treating them as download links", async () => {
  page("/finance/approvals/records/7", reader);
  expect(await screen.findByText("结算资料.pdf")).toBeInTheDocument();
  const attachments = within(screen.getByRole("region", { name: "附件" }));
  expect(attachments.getByRole("heading", { name: "附件" })).toBeInTheDocument();
  expect(attachments.getByText("结算资料.pdf")).toBeInTheDocument();
  expect(screen.queryByText("来源附件")).not.toBeInTheDocument();
  // Feishu coordinates moved out of the attachment table into the collapsed diagnostics panel.
  expect(attachments.queryByRole("button", { name: "展开行" })).not.toBeInTheDocument();
  expect(screen.queryByText("source-file-reference")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("读取记录与技术信息"));
  const references = within(screen.getByRole("region", { name: "附件引用" }));
  expect(references.getByText("source-file-reference")).toBeInTheDocument();
  expect(references.getByText("attachment-widget")).toBeInTheDocument();
  expect(references.getByRole("columnheader", { name: "飞书控件编码" })).toBeInTheDocument();
  expect(references.getByRole("columnheader", { name: "飞书附件引用" })).toBeInTheDocument();
  expect(screen.queryByText(/来源(字段|引用)/)).not.toBeInTheDocument();
  expect(screen.getByText("附件访问权限未取得")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "结算资料.pdf" })).not.toBeInTheDocument();
  expect(document.querySelector('a[href="source-file-reference"]')).toBeNull();
});

it("shows the payment projection separately from the unchanged approval amount", async () => {
  get.mockResolvedValue(ok({ ...detail, paid_amount: "80.00", unpaid_amount: "40.50", payment_status: "PARTIAL" }));
  page("/finance/approvals/records/7");
  expect(await screen.findByText("80.00 CNY")).toBeInTheDocument();
  expect(screen.getByText("40.50 CNY")).toBeInTheDocument();
  expect(screen.getByText("部分付款")).toBeInTheDocument();
  expect(screen.getByText("120.50 CNY")).toBeInTheDocument();
});



it("submits one versioned retry and reports queued rather than successful reading", async () => {
  page("/finance/approvals/records/7", reader);
  const retry = await screen.findByRole("button", { name: "重新读取" });
  fireEvent.click(retry); fireEvent.click(retry);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenCalledWith("/api/v1/integrations/finance-approvals/{record_id}/retry", expect.objectContaining({ params: { path: { record_id: 7 } }, body: { version: 2, idempotency_key: expect.any(String) } }));
  expect(await screen.findByText("读取任务已提交，请刷新查看处理结果。")).toBeInTheDocument();
  expect(screen.queryByText("读取成功")).not.toBeInTheDocument();
});

it("keeps the same retry identity after a transport failure and preserves source facts", async () => {
  post.mockRejectedValueOnce(new Error("网络暂不可用"));
  page("/finance/approvals/records/7", reader);
  fireEvent.click(await screen.findByRole("button", { name: "重新读取" }));
  expect(await screen.findByText("网络暂不可用")).toBeInTheDocument();
  expect(screen.getByText("真实申请内容")).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "重新读取" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[0]).toEqual(post.mock.calls[1]);
});

it("clears private facts on MMOS denial and does not reload them on the denial notification", async () => {
  post.mockResolvedValue({ error: { detail: "拒绝读取" }, response: new Response(null, { status: 403 }) });
  const view = page("/finance/approvals/records/7", reader);
  fireEvent.click(await screen.findByRole("button", { name: "重新读取" }));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByText("真实申请内容")).not.toBeInTheDocument();
  const count = get.mock.calls.length;
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)));
  expect(get).toHaveBeenCalledTimes(count);
  view.unmount();
});

it("clears the page when the independent view grant is revoked", async () => {
  const view = page("/finance/approvals/records/7", viewer);
  await screen.findByText("真实申请内容");
  view.rerender(<AppProviders><Suspense fallback={null}><AppRoutes path="/finance/approvals/records/7" user={{ id: 1, employee_no: "E1", display_name: "财务", permissions: [] }} capabilities={EMPTY_CAPABILITIES} capabilitiesFailed={false} canReadAudit={false} navigate={navigate} /></Suspense></AppProviders>);
  expect(screen.queryByText("真实申请内容")).not.toBeInTheDocument();
  expect(screen.getByText("对象不存在或当前账号无权访问")).toBeInTheDocument();
});

it("does not replace a missing approval amount with zero", async () => {
  get.mockResolvedValue(ok({ ...detail, approved_amount: null, application: {} }));
  page("/finance/approvals/records/7");
  await screen.findByText("审批通过金额");
  expect(screen.queryByText("0.00")).not.toBeInTheDocument();
  expect(screen.getAllByText("未提供").length).toBeGreaterThan(0);
});

it("paginates within a category and resets the offset when search changes", async () => {
  get.mockResolvedValue(ok({ ...listed, count: 41 }));
  page("/finance/approvals/corporate-payment");
  await screen.findByRole("columnheader", { name: "飞书审批单号" });
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/integrations/finance-approvals", expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: "CORPORATE_PAYMENT", offset: 20 }) } })));
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索审批记录" }), { target: { value: "instance-A" } });
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索审批记录" }), { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/integrations/finance-approvals", expect.objectContaining({ params: { query: expect.objectContaining({ q: "instance-A", offset: 0 }) } })));
});

it("does not offer retry when the server says the source is not eligible", async () => {
  get.mockResolvedValue(ok({ ...detail, source_bound: false, can_retry: false }));
  page("/finance/approvals/records/7", reader);
  await screen.findByText("真实申请内容");
  expect(screen.queryByRole("button", { name: "重新读取" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("preserves successful facts and requires refresh after a version conflict", async () => {
  post.mockResolvedValue({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) });
  page("/finance/approvals/records/7", reader);
  fireEvent.click(await screen.findByRole("button", { name: "重新读取" }));
  expect(await screen.findByText(/版本冲突/)).toBeInTheDocument();
  expect(screen.getByText("真实申请内容")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /刷\s*新/ })).toBeInTheDocument();
});

it("ignores a late response from a different approval record", async () => {
  let finishOld!: (value: unknown) => void;
  get.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve; }));
  const view = page("/finance/approvals/records/7", reader);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  get.mockResolvedValue(ok({ ...detail, id: 8, source_instance_code: "instance-B", application: { reason: "当前审批内容" } }));
  view.rerender(<AppProviders><Suspense fallback={null}><AppRoutes path="/finance/approvals/records/8" user={{ id: 1, employee_no: "E1", display_name: "财务", permissions: [] }} capabilities={reader} capabilitiesFailed={false} canReadAudit={false} navigate={navigate} /></Suspense></AppProviders>);
  expect(await screen.findByText("当前审批内容")).toBeInTheDocument();
  await act(async () => finishOld(ok(detail)));
  expect(screen.queryByText("真实申请内容")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("读取记录与技术信息"));
  expect(screen.getByText("instance-B")).toBeInTheDocument();
});

it("shows read-job outcomes while excluding unregistered raw source content", async () => {
  get.mockResolvedValue(ok({ ...detail, application: { 原申请内容: '<script>alert("source")</script>' }, jobs: [{ id: 9, record_id: 7, generation: 2, state: "FAILED", trigger: "EVENT", attempt_count: 2, error_code: "finance_approval_source_invalid", event_status: "APPROVED", created_at: "2026-10-28T01:00:00Z", last_attempt_at: "2026-10-28T03:00:00Z", next_attempt_at: null, completed_at: "2026-10-28T03:00:00Z" }] }));
  page("/finance/approvals/records/7", reader);
  await screen.findByText("原申请内容");
  expect(screen.queryByText('<script>alert("source")</script>')).not.toBeInTheDocument();
  expect(document.querySelector("script")).toBeNull();
  fireEvent.click(screen.getByText("读取记录与技术信息"));
  expect(screen.getByText("飞书审批推送")).toBeInTheDocument();
  expect(screen.getByText("飞书审批单内容不完整或格式不符合要求，已保留此前成功读取的内容。")).toBeInTheDocument();
});

it("shows a genuine unconfigured empty source without inventing approval records", async () => {
  get.mockResolvedValue(ok({ ...listed, count: 0, items: [], connection: { state: "NOT_CONFIGURED", reason: "finance_approval_not_configured" } }));
  page("/finance/approvals/loan-request");
  expect(await screen.findByText("暂无借款审批记录")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("配置");
  expect(screen.queryByRole("button", { name: "查看详情" })).not.toBeInTheDocument();
  expect(screen.queryByText("读取成功")).not.toBeInTheDocument();
});

it("presents registered canonical facts and excludes arbitrary widget values", async () => {
  get.mockResolvedValue(ok({ ...detail, application: { fields: [{ id: "reason-widget", name: "报销事由", type: "textarea", value: "真实差旅说明" }], reason: "测试事由", requested_amount: "120.50", source_status: "APPROVED", reverted: false, serial_number: "FS-20261028" } }));
  page("/finance/approvals/records/7");
  await screen.findByText("测试事由");
  expect(screen.queryByText("真实差旅说明")).not.toBeInTheDocument();
  expect(screen.getAllByText("申请金额").length).toBeGreaterThan(0);
  expect(screen.queryByText("报销事由")).not.toBeInTheDocument();
  expect(screen.getAllByText("飞书审批单号").length).toBeGreaterThan(0);
  expect(screen.queryByText("requested_amount")).not.toBeInTheDocument();
  // Feishu's raw state and the revert flag are shown in plain words.
  const source = within(screen.getByRole("region", { name: "原申请登记字段" }));
  expect(source.getByText("飞书审批状态").nextElementSibling ?? source.getByText("审批通过")).toHaveTextContent("审批通过");
  expect(source.getByText("未撤销")).toBeInTheDocument();
  expect(source.queryByText("APPROVED")).not.toBeInTheDocument();
});

it("does not claim previous success for a first read that is still pending", async () => {
  get.mockResolvedValue(ok({ ...detail, read_status: "PENDING", last_success_at: null, application: {}, attachments: [], failure_reason: "" }));
  page("/finance/approvals/records/7");
  expect(await screen.findByText("本次读取尚未完成，尚无成功读取内容。")).toBeInTheDocument();
  expect(screen.queryByText("本次读取尚未完成；已有成功内容继续保留。")).not.toBeInTheDocument();
});

it("shows source payment date and distinct project payment line amounts", async () => {
  get.mockResolvedValue(ok({ ...detail, approved_amount: "100.30", application: { payment_date: "2026-10-30", payment_details: [
    { source_line_no: 1, project_name: "甲项目", project_code: "P-A", reason: "一期费用", amount: "80.10" },
    { source_line_no: 2, project_name: "乙项目", project_code: "P-B", reason: "二期费用", amount: "20.20" },
  ] } }));
  page("/finance/approvals/records/7");
  expect(await screen.findByText("申请单付款日期")).toBeInTheDocument();
  expect(screen.getByText("2026-10-30")).toBeInTheDocument();
  const table = screen.getByRole("columnheader", { name: "行号" }).closest("table")!;
  const first = within(table).getByText("甲项目").closest("tr")!;
  expect(within(first).getByText("80.10")).toBeInTheDocument();
  expect(within(first).queryByText("100.30")).not.toBeInTheDocument();
  expect(within(table).getByText("20.20")).toBeInTheDocument();
  expect(screen.queryByText("payment_details")).not.toBeInTheDocument();
});


it("displays a foreign approval amount in its original currency", async () => {
  get.mockResolvedValue(ok({ ...detail, approved_amount: "123.45", currency: "USD" }));
  page("/finance/approvals/records/7");
  expect(await screen.findByText("123.45 USD")).toBeInTheDocument();
  expect(screen.queryByText("123.45 CNY")).not.toBeInTheDocument();
});


it("shows download failures in place and keeps the saved approval facts", async () => {
  get.mockImplementation((path: string) => path.endsWith("/{attachment_index}")
    ? Promise.resolve({ error: { detail: "飞书附件已过期，请重新读取后重试" }, response: new Response(null, { status: 409 }) })
    : Promise.resolve(ok({ ...detail, attachments: [{ ...detail.attachments[0], status: "CONTROLLED", download_path: "/api/v1/integrations/finance-approvals/7/attachments/0" }] })));
  page("/finance/approvals/records/7");
  fireEvent.click(await screen.findByRole("button", { name: "下载附件" }));
  expect(await screen.findByText(/飞书附件已过期，请重新读取后重试/)).toBeInTheDocument();
  expect(screen.getByText("真实申请内容")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/integrations/finance-approvals/{record_id}/attachments/{attachment_index}", expect.objectContaining({ params: { path: { record_id: 7, attachment_index: 0 } }, parseAs: "blob" }));
});

it("downloads only the generated authenticated endpoint, never a supplied external URL", async () => {
  const create = vi.fn(() => "blob:controlled-download");
  const revoke = vi.fn();
  vi.stubGlobal("URL", class extends URL { static createObjectURL = create; static revokeObjectURL = revoke; });
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  get.mockImplementation((path: string) => path.endsWith("/{attachment_index}")
    ? Promise.resolve(ok(new Blob(["test-file"])))
    : Promise.resolve(ok({ ...detail, attachments: [{ ...detail.attachments[0], status: "CONTROLLED", download_path: "https://example.com/untrusted" }] })));
  try {
    page("/finance/approvals/records/7");
    fireEvent.click(await screen.findByRole("button", { name: "下载附件" }));
    await waitFor(() => expect(click).toHaveBeenCalledOnce());
    expect(create).toHaveBeenCalledOnce();
    expect(screen.queryByRole("link", { name: "下载附件" })).not.toBeInTheDocument();
  } finally { click.mockRestore(); vi.unstubAllGlobals(); }
});


it("restores approval list filters and opens details by row or keyboard with the source route", async () => {
  const source = "/finance/approvals/corporate-payment?approval_search=instance&approval_page=2&approval_read_status=FAILED";
  window.history.replaceState(null, "", source);
  get.mockResolvedValue(ok({ ...listed, count: 41 }));
  page("/finance/approvals/corporate-payment");
  const row = (await screen.findByText("202611030104")).closest("tr")!;
  expect(get).toHaveBeenCalledWith("/api/v1/integrations/finance-approvals", expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: "CORPORATE_PAYMENT", q: "instance", read_status: "FAILED", offset: 20 }) } }));
  fireEvent.click(screen.getByText("202611030104"));
  fireEvent.keyDown(row, { key: "Enter" });
  expect(navigate).toHaveBeenCalledTimes(2);
  const destination = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(destination.pathname).toBe("/finance/approvals/corporate-payment/records/7");
  expect(destination.searchParams.get("return_to")).toBe(source);
  fireEvent.click(within(row).getByRole("button", { name: "查看详情" }));
  expect(navigate).toHaveBeenCalledTimes(3);
});

it("keeps the approval back action available on an unreadable record and restores the source category", async () => {
  const source = "/finance/approvals/expense-claim?approval_search=P-7&approval_page=2";
  window.history.replaceState(null, "", `/finance/approvals/records/7?return_to=${encodeURIComponent(source)}`);
  get.mockResolvedValue({ error: { detail: "denied" }, response: new Response(null, { status: 403 }) });
  page("/finance/approvals/records/7");
  fireEvent.click(await screen.findByRole("button", { name: "返回审批列表" }));
  expect(navigate).toHaveBeenCalledWith(source);
});
it('separates loan cash, repayment, offset and outstanding balances', async () => {
  const { ApprovalDetailSections } = await import('./ApprovalDetailSections');
  render(<AppProviders><ApprovalDetailSections row={{ ...detail, approval_type: 'LOAN_REQUEST', paid_amount: '100.00', net_paid_amount: '100.00', repaid_amount: '20.00', offset_amount: '30.00', outstanding_amount: '50.00' }} /></AppProviders>);
  expect(screen.getByText('已还款金额')).toBeVisible();
  expect(screen.getByText('抵扣金额')).toBeVisible();
  expect(screen.getByText('未结清金额')).toBeVisible();
  expect(screen.getByText('20.00 CNY')).toBeVisible();
  expect(screen.getByText('30.00 CNY')).toBeVisible();
  expect(screen.getByText('50.00 CNY')).toBeVisible();
});
it('calls fully offset expenses settled without claiming a cash payment', async () => {
  const { ApprovalDetailSections } = await import('./ApprovalDetailSections');
  render(<AppProviders><ApprovalDetailSections row={{ ...detail, approval_type: 'EXPENSE_CLAIM', paid_amount: '0.00', unpaid_amount: '0.00', offset_amount: '120.50', payment_status: 'PAID' }} /></AppProviders>);
  expect(screen.getByText('结算状态')).toBeVisible();
  expect(screen.getByText('已结清')).toBeVisible();
  expect(screen.queryByText('已付款')).not.toBeInTheDocument();
});

it('renders the flat all-types approval list for grouped accounts when scope=all is requested', async () => {
  window.history.replaceState(null, '', '/finance/approvals?scope=all');
  get.mockResolvedValue(ok(listed));
  page('/finance/approvals', viewer);
  expect(await screen.findByRole('columnheader', { name: '审批类型' })).toBeVisible();
  expect(get.mock.calls[0][1].params.query.approval_type).toBeUndefined();
});

it('preserves original attachment indices after filtering hidden rows and uses a sanitized filename', async () => {
  const hiddenAccess = { ...fullFinanceAccess('finance_approval'), attachments: { read: 'hidden' as const, editable: false, exportable: false } };
  const fullAccess = fullFinanceAccess('finance_approval');
  const downloads = vi.fn().mockResolvedValue(new Blob(['pdf']));
  const { financeApprovalApi } = await import('./api');
  const spy = vi.spyOn(financeApprovalApi, 'download').mockImplementation(downloads);
  const createUrl = vi.fn(() => 'blob:test');
  const revokeUrl = vi.fn();
  vi.stubGlobal('URL', { ...URL, createObjectURL: createUrl, revokeObjectURL: revokeUrl });
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
  const originalCreateElement = document.createElement.bind(document);
  let anchorRef: HTMLAnchorElement | undefined;
  const createEl = vi.spyOn(document, 'createElement').mockImplementation(((tag: string) => {
    const el = originalCreateElement(tag);
    if (tag === 'a') anchorRef = el as HTMLAnchorElement;
    return el;
  }) as typeof document.createElement);
  try {
    get.mockResolvedValue(ok({
      ...detail,
      attachments: [
        { field_access: hiddenAccess, name: '隐藏附件.pdf', source_reference: 'ref-0', source_field_id: 'f0', status: 'CONTROLLED', reason: '', download_path: '/api/v1/integrations/finance-approvals/7/attachments/0/download' },
        { field_access: fullAccess, name: '结算单_2026.pdf', source_reference: 'ref-1', source_field_id: 'f1', status: 'CONTROLLED', reason: '', download_path: '/api/v1/integrations/finance-approvals/7/attachments/1/download' },
      ],
    }));
    page('/finance/approvals/records/7', viewer);
    fireEvent.click(await screen.findByRole('button', { name: '下载附件' }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith(7, 1));
    expect(anchorRef?.download).toBe('结算单_2026.pdf');
  } finally {
    spy.mockRestore(); click.mockRestore(); createEl.mockRestore(); vi.unstubAllGlobals();
  }
});
