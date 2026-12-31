import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import type { CashEntry } from "./cashApi";
import { CashRefundDialog } from "./CashRefundDialog";
import { CashJournalEditor } from "./CashJournalEditor";
import { CashJournalPage } from "./CashJournalPage";
import { CashDetail, CashRecords } from "./CashRecords";
import { moneyRules } from "../settlement/validation";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
vi.mock("@mmos/ui", async importOriginal => ({ ...await importOriginal<typeof import("@mmos/ui")>(), DateInput: ({ value, onChange, ...props }: { value?: string; onChange?: (value: string) => void }) => <input {...props} value={value ?? ""} onChange={event => onChange?.(event.target.value)} /> }));
const ok = (data: unknown) => ({ data: withFinanceFields(data, "cash"), response: new Response() });
const target = { id: 21, kind: "RECEIVABLE", label: "发票 INV-A 验收 A", project_name: "甲项目", invoice_id: 10, invoice_no: "INV-A", currency: "CNY", available_amount: "10000.00", approval_type: "" };
const entry: CashEntry = { can_manage_transfer: false, can_correct: false, can_refund: false, can_repay: false, can_review_history: false, id: 1, version: 3, source_kind: "MANUAL", business_date: "2026-10-25", payer: "客户甲", summary: "合同回款", income: "10000.00", expense: "0.00", is_opening: false, remarks: "", status: "ACTIVE", allocations: [], created_at: "2026-10-30T01:00:00Z", updated_at: "2026-10-30T02:00:00Z", allocation_status: "partial", history: [], allocated_amount: "6000.00", unallocated_amount: "4000.00", balance: null, balance_status: "OPENING_UNCONFIRMED" };
beforeEach(() => { vi.clearAllMocks(); sessionStorage.clear(); window.history.replaceState(null, "", "/"); get.mockImplementation(async (path: string) => ok(path.endsWith("/bank-account-options") ? { items: [{ id: 1, name: "测试账户", status: "ACTIVE", field_access: fullFinanceAccess("bank") }], count: 1 } : path.endsWith("/targets") ? { items: [target], total: 1 } : path.includes("{entry_id}") ? entry : { items: [entry], total: 1 })); post.mockResolvedValue(ok(entry)); patch.mockResolvedValue(ok(entry)); });

it('shows signed cash amounts in one journal column and respects each row’s field access', async () => {
  const incomeOnly = { ...fullFinanceAccess('cash'), expense: { read: 'hidden' as const, editable: false, exportable: false } };
  const expenseOnly = { ...fullFinanceAccess('cash'), income: { read: 'hidden' as const, editable: false, exportable: false } };
  const items = [
    { ...entry, id: 1, summary: '收入样本', income: '17153.9', expense: '0', balance_before: '50000000000.00', balance: '50000017153.90' },
    { ...entry, id: 2, summary: '支出样本', income: '0', expense: '7' },
    { ...entry, id: 3, summary: '零额样本', income: '0', expense: '0.00' },
    { ...entry, id: 4, summary: '可见收入', income: '51', expense: '0', field_access: incomeOnly },
    { ...entry, id: 5, summary: '可见支出', income: '0', expense: '23.4', field_access: expenseOnly },
    { ...entry, id: 6, summary: '受限支出', income: '0', expense: '9876.54', field_access: incomeOnly },
    { ...entry, id: 7, summary: '受限收入', income: '5432.19', expense: '0', field_access: expenseOnly },
  ];
  get.mockImplementation(async (path: string) => ok(path.endsWith('/cash-journal') ? { items, total: items.length } : { items: [], count: 0 }));
  render(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess('cash')} /></AppProviders>);
  await screen.findByText('收入样本');
  expect(screen.getByText('50,000,000,000.00')).toBeInTheDocument();
  expect(screen.getByText('50,000,017,153.90')).toBeInTheDocument();
  const headers = screen.getAllByRole('columnheader');
  const amountColumn = headers.indexOf(screen.getByRole('columnheader', { name: '收支（元）' }));
  expect(screen.queryByRole('columnheader', { name: '收入（元）' })).not.toBeInTheDocument();
  expect(screen.queryByRole('columnheader', { name: '支出（元）' })).not.toBeInTheDocument();
  for (const [summary, value] of [
    ['收入样本', '+17,153.90'], ['支出样本', '-7.00'], ['零额样本', '0.00'],
    ['可见收入', '+51.00'], ['可见支出', '-23.40'],
    ['受限支出', '无权限'], ['受限收入', '无权限'],
  ]) {
    const row = screen.getByRole('row', { name: new RegExp(summary) });
    expect(within(row).getAllByRole('cell')[amountColumn].textContent).toBe(value);
  }
  expect(screen.queryByText(/9,?876\.54|5,?432\.19/)).not.toBeInTheDocument();
});

it('keeps the shared cash records table in separate income and expense columns by default', async () => {
  render(<AppProviders><CashRecords query={{}} canManage={false} /></AppProviders>);
  const row = await screen.findByRole('row', { name: /合同回款/ });
  const headers = screen.getAllByRole('columnheader');
  const data = within(row).getAllByRole('cell');
  expect(data[headers.indexOf(screen.getByRole('columnheader', { name: '收入（元）' }))].textContent).toBe('10,000.00');
  expect(data[headers.indexOf(screen.getByRole('columnheader', { name: '支出（元）' }))].textContent).toBe('0.00');
  expect(screen.queryByRole('columnheader', { name: '收支（元）' })).not.toBeInTheDocument();
});

it('marks voided postings and their historical allocations without discarding amounts', async () => {
  const original = {
    ...entry, status: 'VOIDED', inclusion_state: 'POSTED',
    allocations: [{ id: 'line-1', category: 'INVOICE', receivable_id: 21, amount: '6000.00' }],
  };
  get.mockImplementation(async (path: string) => ok(path.includes('{entry_id}') ? original : { items: [original], total: 1 }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <CashRecords query={{}} canManage journalView />
  </ConfigProvider></AppProviders>);
  const row = within(await screen.findByRole('row', { name: /合同回款/ }));
  expect(row.getByText('已冲销')).toBeVisible();
  expect(row.getByText('已作废')).toBeVisible();
  expect(row.getByText('历史关联')).toBeVisible();
  expect(row.queryByText(/已记账|部分关联/)).not.toBeInTheDocument();
  fireEvent.click(row.getByRole('button', { name: '查看明细' }));
  const allocations = within(await screen.findByRole('region', { name: '关联业务' }));
  await waitFor(() => expect(allocations.getByText('已冲销')).toBeVisible());
  expect(allocations.getByText('6,000.00')).toBeVisible();
  expect(screen.getByText('原已关联（元）')).toBeVisible();
  expect(screen.queryByRole('button', { name: '关联业务' })).not.toBeInTheDocument();
});

it('ignores a saved posted filter without status access and retains other filters', async () => {
  window.history.replaceState(null, '', '/workbench/cash?state=POSTED');
  const fields = fullFinanceAccess('cash');
  fields.status = { read: 'hidden', editable: false, exportable: false };
  const restricted = { ...entry, status: 'VOIDED', inclusion_state: 'POSTED', field_access: fields };
  get.mockResolvedValue(ok({ items: [restricted], total: 1 }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <CashJournalPage fieldAccess={fields} />
  </ConfigProvider></AppProviders>);
  const row = within(await screen.findByRole('row', { name: /合同回款/ }));
  expect(row.queryByText(/已冲销|已作废|有效|已记账/)).not.toBeInTheDocument();
  const query = () => get.mock.calls.find(([path]) => path.endsWith('/cash-journal'))?.[1].params.query;
  expect(query().inclusion_state).toBeUndefined();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选记账状态' }));
  await waitFor(() => expect(screen.getByText('不计入资金', { selector: '.ant-select-item-option-content' })).toBeVisible());
  expect(screen.queryByText('已记账', { selector: '.ant-select-item-option-content' })).not.toBeInTheDocument();
});

it.each(['journal', 'shared'] as const)('shows allocation status tag colors for the %s table', async context => {
  const statuses = [
    ['linked', '已关联', 'green'],
    ['partial', '部分关联', 'warning'],
    ['unlinked', '未关联', 'red'],
    ['pending_check', '关联待核对', 'orange'],
  ] as const;
  const items = statuses.map(([allocation_status], index) => ({ ...entry, id: index + 1, allocation_status }));
  get.mockImplementation(async (path: string) => ok(path.endsWith('/cash-journal') ? { items, total: items.length } : { items: [], count: 0 }));
  render(<AppProviders>{context === 'journal'
    ? <CashJournalPage fieldAccess={fullFinanceAccess('cash')} />
    : <CashRecords query={{}} canManage={false} />}
  </AppProviders>);
  for (const [status, label, color] of statuses) {
    const tag = await screen.findByText(label, { selector: '.ant-tag' });
    if (context === 'journal' || status === 'pending_check') {
      expect(tag).toHaveClass(`ant-tag-${color}`);
    } else {
      expect(tag.className).not.toMatch(/\bant-tag-(green|warning|red|orange)\b/);
    }
  }
});

it.each([true, false])('shows bank provenance only with source field access %s', async allowed => {
  const fields = fullFinanceAccess('cash');
  fields.source_kind = { read: allowed ? 'full' : 'hidden', editable: false, exportable: false };
  get.mockResolvedValue(ok({ ...entry, source_kind: 'BANK_IMPORT', purpose: 'UNCLASSIFIED', bank_import_batch_id: 71, bank_import_row_id: 81, field_access: fields }));
  render(<AppProviders><CashDetail entryId={1} canManage={false} onClose={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('未分类')).toBeInTheDocument();
  if (allowed) {
    get.mockImplementation(async (path: string) => path.includes('bank-imports') ? { error: { detail: '无权查看导入批次' }, response: new Response(null, { status: 403 }) } : ok({ ...entry, source_kind: 'BANK_IMPORT', purpose: 'UNCLASSIFIED', bank_import_batch_id: 71, bank_import_row_id: 81, field_access: fields }));
    fireEvent.click(screen.getByRole('button', { name: '查看来源' }));
    // The batch opens over the entry instead of navigating away from it (antd shares one test label id, so match titles).
    expect(await screen.findByText('导入批次 #71')).toBeInTheDocument();
    expect(screen.getByText('收支详情')).toBeInTheDocument();
    expect(screen.getAllByRole('dialog')).toHaveLength(2);
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-imports/{batch_id}', expect.objectContaining({ params: { path: { batch_id: 71 } } })));
    expect(screen.queryByText('原始行 #81')).not.toBeInTheDocument();
  } else {
    expect(screen.queryByRole('button', { name: '查看来源' })).not.toBeInTheDocument();
    expect(screen.queryByText('原始行 #81')).not.toBeInTheDocument();
  }
});

it('does not link an imported entry back to the batch already on screen', async () => {
  get.mockResolvedValue(ok({ ...entry, source_kind: 'BANK_IMPORT', bank_import_batch_id: 71 }));
  render(<AppProviders><CashDetail entryId={1} canManage={false} readOnly currentBatchId={71} onClose={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('合同回款')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '查看来源' })).not.toBeInTheDocument();
});

it.each([true, false])('keeps entry actions out of read-only browsing and points to the journal (read-only %s)', async readOnly => {
  get.mockResolvedValue(ok({ ...entry, can_refund: true, can_correct: true }));
  render(<AppProviders><CashDetail entryId={1} canManage={false} readOnly={readOnly} onClose={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('合同回款')).toBeInTheDocument();
  if (readOnly) {
    expect(screen.queryByRole('button', { name: '登记退款' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '更正流水' })).not.toBeInTheDocument();
    expect(screen.getByText(/此处仅供查看/)).toBeInTheDocument();
  } else {
    expect(screen.getByRole('button', { name: '登记退款' })).toBeInTheDocument();
    expect(screen.queryByText(/此处仅供查看/)).not.toBeInTheDocument();
  }
});

it('shows no journal hint in read-only browsing when the entry offers no actions', async () => {
  render(<AppProviders><CashDetail entryId={1} canManage={false} readOnly onClose={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('合同回款')).toBeInTheDocument();
  expect(screen.queryByText(/此处仅供查看/)).not.toBeInTheDocument();
});

it.each([true, false])('filters a bank account only with full account-field permission %s', async allowed => {
  const fields = fullFinanceAccess('cash');
  fields.bank_account_id = { read: allowed ? 'full' : 'masked', editable: false, exportable: false };
  window.history.replaceState(null, '', '/workbench/cash?bank_account_id=1');
  try {
    render(<AppProviders><CashJournalPage fieldAccess={fields} /></AppProviders>);
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/cash-journal', expect.objectContaining({ params: { query: expect.objectContaining({ bank_account_id: allowed ? 1 : undefined }) } })));
    if (!allowed) expect(screen.queryByRole('combobox', { name: '筛选银行账户' })).not.toBeInTheDocument();
  } finally {
    window.history.replaceState(null, '', '/');
  }
});

it('keeps journal controls in the fixed chrome above the scrolling records', async () => {
  render(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate /></AppProviders>);
  const page = screen.getByRole("region", { name: "现金日记账" });
  const column = await screen.findByRole("columnheader", { name: "实际收付日期" });
  const filters = page.querySelector(".erp-scroll-list-filters")!;
  expect(page).toHaveClass("erp-scroll-list");
  const [dateFrom] = screen.getAllByRole("textbox", { name: "财务日期范围" });
  expect(filters).toContainElement(dateFrom);
  expect(filters).toContainElement(screen.getByRole("toolbar", { name: "日记账操作" }));
  expect(filters).toContainElement(screen.getByRole("combobox", { name: "筛选银行账户" }));
  expect(dateFrom.closest(".cash-filters")).toHaveClass("cash-filters--compact");
  expect(column.closest(".erp-scroll-list-table")).toBeInTheDocument();
  expect(column.closest(".ant-table-sticky-holder")).toBeNull();
});

it('filters the journal through one date range and lists every date once the range is cleared', async () => {
  const journalQuery = () => get.mock.calls.filter(([path]) => path === "/api/v1/annotation-projects/cash-journal").at(-1)?.[1].params.query;
  render(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate /></AppProviders>);
  const [from, to] = screen.getAllByRole("textbox", { name: "财务日期范围" });
  expect(from.closest(".ant-picker-range")).toContainElement(to);
  expect(screen.queryByLabelText("财务开始日期")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("财务结束日期")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "全部日期" })).not.toBeInTheDocument();
  await waitFor(() => expect(journalQuery()?.date_from).toEqual(expect.any(String)));
  fireEvent.change(from, { target: { value: "2026-10-01" } });
  fireEvent.keyDown(from, { key: "Enter" });
  fireEvent.change(to, { target: { value: "2026-10-31" } });
  fireEvent.keyDown(to, { key: "Enter" });
  await waitFor(() => expect(journalQuery()).toEqual(expect.objectContaining({ date_from: "2026-10-01", date_to: "2026-10-31" })));
  fireEvent.mouseDown(from.closest(".ant-picker-range")!.querySelector(".ant-picker-clear")!);
  fireEvent.click(from.closest(".ant-picker-range")!.querySelector(".ant-picker-clear")!);
  await waitFor(() => expect([journalQuery()?.date_from, journalQuery()?.date_to]).toEqual([undefined, undefined]));
  expect(from).toHaveValue("");
  expect(to).toHaveValue("");
});

it('keeps the pager and total outside the scrolling journal table', async () => {
  const base = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, ...rest: unknown[]) => path === "/api/v1/annotation-projects/cash-journal" ? ok({ items: [entry], total: 41 }) : base(path, ...rest));
  render(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate /></AppProviders>);
  const page = screen.getByRole("region", { name: "现金日记账" });
  await screen.findByRole("columnheader", { name: "实际收付日期" });
  const pager = page.querySelector(".erp-scroll-list-pager")!;
  expect(await within(pager as HTMLElement).findByText("共 41 条")).toBeInTheDocument();
  expect(pager.querySelector(".ant-pagination-mini")).toBeInTheDocument();
  expect(page.querySelector(".erp-scroll-list-table .ant-pagination")).toBeNull();
});

it("distinguishes hidden cash fields from authorized zero and false", async () => {
  const fields = fullFinanceAccess("cash");
  fields.income = { read: "hidden", editable: false, exportable: false };
  fields.is_opening = { read: "hidden", editable: false, exportable: false };
  get.mockResolvedValue(ok({ ...entry, field_access: fields }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><CashDetail entryId={1} canManage={false} onClose={vi.fn()} onChanged={vi.fn()} /></ConfigProvider></AppProviders>);
  await waitFor(() => expect(screen.getByText("金额不可查看")).toBeVisible());
  expect(screen.queryByText(/10,?000\.00/)).not.toBeInTheDocument();
  expect(screen.queryByText("否", { exact: true })).not.toBeInTheDocument();
  expect(screen.queryByText(/收入 ¥|支出 ¥/)).not.toBeInTheDocument();
});

async function selectTarget() {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "关联业务" }));
  fireEvent.click(await screen.findByTitle("发票 INV-A 验收 A · 甲项目 · 待关联 10,000.00 CNY"));
}
function input(label: string, value: string) { fireEvent.change(screen.getByLabelText(label), { target: { value } }); }

it("creates one actual income with a controlled allocation and retains the unallocated part", async () => {
  const saved = vi.fn();
  render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess("cash")} open canManage direction="income" onClose={vi.fn()} onSaved={saved} /></AppProviders>);
  input("实际收付日期", "2026-10-25"); input("摘要", "客户回款"); input("付款人", "客户甲"); input("本次实际收入（元）", "10000");
  await selectTarget(); input("本次关联金额（元）", "6000");
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("保存后未关联：4,000.00 元"));
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled());
  fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/));
  fireEvent.click(screen.getByRole("button", { name: "保存日记账" }));
  await waitFor(() => expect(saved).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/cash-journal", expect.objectContaining({ body: expect.objectContaining({ business_date: "2026-10-25", income: "10000", payer: "客户甲", allocations: [{ receivable_id: 21, amount: "6000" }] }) }));
  expect(screen.queryByLabelText("支出（元）")).not.toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
});

it.each([[false, ''], [false, '   '], [true, ''], [true, '   ']] as const)('only requires and submits a source for a nonblank voucher (%s, %j)', async (hasVoucher, source) => {
  const saved = vi.fn();
  render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess('cash')} open canManage canAllocate={false} onClose={vi.fn()} onSaved={saved} /></AppProviders>);
  input('实际收付日期', '2026-10-25'); input('摘要', '合成收入'); input('付款人', '合成客户'); input('本次实际收入（元）', '10.50'); input('收付依据', '合成回单');
  await waitFor(() => expect(screen.getByLabelText('银行账户')).toBeEnabled());
  fireEvent.mouseDown(screen.getByLabelText('银行账户')); fireEvent.click(await screen.findByText(/测试账户/));
  input('交易凭证号', hasVoucher ? '  REF-01  ' : '   ');
  input('凭证来源', source);
  const submit = screen.getByRole('button', { name: '保存日记账' });
  fireEvent.click(submit);
  if (hasVoucher) {
    await screen.findByText('请填写交易凭证的来源');
    expect(post).not.toHaveBeenCalled();
    input('凭证来源', '  银行回单  '); fireEvent.click(submit);
  }
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
  const body = post.mock.calls[0][1].body;
  expect(body.income).toBe('10.50');
  if (hasVoucher) expect(body).toMatchObject({ transaction_reference: 'REF-01', reference_scope: '银行回单' });
  else { expect(body).not.toHaveProperty('transaction_reference'); expect(body).not.toHaveProperty('reference_scope'); }
});

it.each([
  ['REFUND', 'full', '999999999999.98', '999999999999.99', true],
  ['LOAN_REPAYMENT', 'full', '0.00', '0.01', true],
  ['REFUND', 'full', '0.01', '0.01', false],
  ['REFUND', 'masked', '0.01', '9.99', false],
  ['REFUND', 'hidden', '0.01', '9.99', false],
  ['LOAN_REPAYMENT', 'full', null, '9.99', false],
] as const)('checks %s against a %s balance of %s on input and submit', async (kind, read, remaining, amount, blocked) => {
  const key = kind === 'REFUND' ? 'refundable_amount' : 'repayable_amount';
  const field_access = { ...fullFinanceAccess('cash'), [key]: { read, editable: false, exportable: false } };
  render(<AppProviders><CashRefundDialog kind={kind} entry={{ ...entry, refundable_amount: '0.00', repayable_amount: '0.00', [key]: remaining, field_access }} onSaved={vi.fn()} onDenied={vi.fn()} onClose={vi.fn()} /></AppProviders>);
  await waitFor(() => expect(screen.getByLabelText('银行账户')).toBeEnabled());
  fireEvent.mouseDown(screen.getByLabelText('银行账户')); fireEvent.click(await screen.findByText(/测试账户/));
  input('实际收付日期', '2026-10-25'); input('摘要', '测试'); input('处理原因', '测试'); input('收付依据', '测试回单'); input('实际金额（元）', amount);
  const error = kind === 'REFUND' ? '实际金额不能超过剩余可退金额' : '实际金额不能超过剩余可还金额';
  if (blocked) expect(await screen.findByText(error)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '确认实际收付' }));
  if (blocked) {
    await waitFor(() => expect(screen.getByLabelText('实际金额（元）')).toHaveAttribute('aria-invalid', 'true'));
    expect(post).not.toHaveBeenCalled();
  } else {
    await waitFor(() => expect(post).toHaveBeenCalledOnce());
    expect(post.mock.calls[0][1].body).toMatchObject({ kind, amount });
    expect(screen.queryByText(error)).not.toBeInTheDocument();
  }
});

it("rejects over-allocation before sending a request", async () => {
  render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess("cash")} open canManage entry={entry} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  await selectTarget(); input("本次关联金额（元）", "4000.01");
  fireEvent.click(screen.getByRole("button", { name: "保存追加关联" }));
  expect(await screen.findByText("关联金额合计不能超过本次可用金额")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("blocks empty amount with a single required error and rejects leading zeros or >12-digit amounts", async () => {
  render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess("cash")} open canManage canAllocate={false} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "保存日记账" }));
  expect(await screen.findByText("请输入金额")).toBeInTheDocument();
  expect(screen.queryByText(/金额必须大于零/)).not.toBeInTheDocument();
  for (const invalid of ["00010.50", "9999999999999999.99"]) {
    input("本次实际收入（元）", invalid);
    fireEvent.click(screen.getByRole("button", { name: "保存日记账" }));
    expect(await screen.findByText(/不支持前导零，最多 12 位整数/)).toBeInTheDocument();
  }
  expect(post).not.toHaveBeenCalled();
});

it("preserves a failed append and its idempotency key while guarding duplicate clicks", async () => {
  post.mockResolvedValue({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) });
  render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess("cash")} open canManage entry={entry} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  await selectTarget(); input("本次关联金额（元）", "3000");
  fireEvent.click(screen.getByRole("button", { name: "保存追加关联" }));
  await screen.findByText(/版本冲突/);
  expect(screen.getByLabelText("本次关联金额（元）")).toHaveValue("3000");
  const body = post.mock.calls[0][1].body;
  expect(body).toEqual({ version: 3, idempotency_key: expect.any(String), allocations: [{ receivable_id: 21, amount: "3000" }] });
  post.mockReturnValue(new Promise(() => {}));
  fireEvent.click(screen.getByRole("button", { name: "保存追加关联" }));
  fireEvent.click(screen.getByRole("button", { name: "保存追加关联" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual(body);
});

it("shows dates, balances and append in a centered detail while preserving cash facts", async () => {
  render(<AppProviders><CashDetail entryId={1} canManage onClose={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  expect(await screen.findAllByText("期初未确认")).toHaveLength(1);
  expect(screen.getByRole("dialog", { name: "收支详情" }).closest(".ant-modal-wrap")).toHaveClass("ant-modal-centered");
  expect(screen.getByText("2026-10-25")).toBeInTheDocument();
  expect(screen.queryByText("登记时间")).not.toBeInTheDocument();
  expect(screen.queryByText("最近操作时间")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "关联业务" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "更正流水" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "作废" })).not.toBeInTheDocument();
});

it("shows current business links without exposing historical snapshots", async () => {
  const business = { kind: "INVOICE" as const, label: "INV-A", detail_path: "/invoices/10", project_name: "甲项目", project_code: "PRJ-A", acceptance_no: "ACC-A", approval_type: "" };
  const allocation = { id: "line-1", category: "INVOICE", object_key: "receivable/21", receivable_id: 21, amount: "6000.00", business };
  get.mockResolvedValue(ok({ ...entry, allocations: [allocation], history: [{
    version: 1, actor_id: 9, action: "created", reason: "初次登记", created_at: entry.created_at,
    snapshot: { ...entry, version: 1, allocations: [{ ...allocation, amount: "4000.00" }] },
  }] }));
  render(<AppProviders><CashDetail entryId={1} canManage onClose={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  const current = await screen.findByRole("region", { name: "关联业务" });
  expect(within(current).getByRole("link", { name: "INV-A（新页打开）" })).toHaveAttribute("href", "/invoices/10");
  expect(within(current).getByText("6,000.00")).toBeInTheDocument();
  expect(screen.queryByText("操作历史")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "版本 1 的业务分配" })).not.toBeInTheDocument();
  expect(screen.queryByText("receivable/21")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it.each(["返回列表", "关闭"])("closes the detail through %s without writing any cash data", async action => {
  const close = vi.fn();
  const changed = vi.fn();
  render(<AppProviders><CashDetail entryId={1} canManage onClose={close} onChanged={changed} /></AppProviders>);
  await screen.findAllByText("期初未确认");
  const detail = screen.getByRole("dialog", { name: "收支详情" });
  fireEvent.click(within(detail).getByRole("button", { name: action }));
  expect(close).toHaveBeenCalledTimes(1);
  expect(changed).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});

it("keeps legacy cash read only while its historical source is unverified", async () => {
  get.mockResolvedValue(ok({ ...entry, source_kind: "LEGACY" }));
  render(<AppProviders><CashDetail entryId={1} canManage onClose={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("待核对")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "关联业务" })).not.toBeInTheDocument();
  expect(screen.getByText("收入 ¥10,000.00")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("starts the journal chrome with the query controls, without a list heading or workbench shortcut", () => {
  render(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate canAllocate /></AppProviders>);
  const page = screen.getByRole("region", { name: "现金日记账" });
  expect(within(page).queryByRole("heading")).not.toBeInTheDocument();
  expect(within(page).queryByRole("button", { name: "返回工作台" })).not.toBeInTheDocument();
  expect(page.querySelector(".cash-filters")?.firstElementChild).toHaveClass("cash-filter-bank");
  expect(page).toHaveAttribute("id", "page-title");
  expect(page).toHaveAttribute("tabindex", "-1");
});

it("places import after expense and hides unauthorized journal actions", async () => {
  const view = render(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate canAllocate canImport /></AppProviders>);
  const toolbar = screen.getByRole("toolbar", { name: "日记账操作" });
  const income = within(toolbar).getByRole("button", { name: "登记收入" });
  const expense = within(toolbar).getByRole("button", { name: "登记支出" });
  const status = screen.getByRole("combobox", { name: "筛选记账状态" });
  expect(status.closest(".cash-filters")).toContainElement(toolbar);
  expect(status.compareDocumentPosition(income) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const importButton = within(toolbar).getByRole("button", { name: "导入流水" });
  expect(within(toolbar).getAllByRole("button")).toEqual([income, expense, importButton]);
  expect(importButton).not.toHaveClass("ant-btn-primary");
  expect(income).toHaveClass("ant-btn-primary");
  expect(expense).not.toHaveClass("ant-btn-primary");
  const firstColumn = await screen.findByRole("columnheader", { name: "实际收付日期" });
  expect(toolbar.compareDocumentPosition(firstColumn) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
  view.rerender(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate={false} canAllocate={false} /></AppProviders>);
  expect(screen.queryByRole("button", { name: "登记收入" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记支出" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "导入流水" })).not.toBeInTheDocument();
});

async function previewStatement() {
  fireEvent.click(screen.getByRole("button", { name: "导入流水" }));
  expect(screen.getByRole("button", { name: "下一步" })).toBeDisabled();
  const accounts = screen.getByRole("combobox", { name: "银行账户" });
  await waitFor(() => expect(accounts).toBeEnabled());
  fireEvent.mouseDown(accounts);
  fireEvent.click(await screen.findByTitle(/测试账户/));
  fireEvent.click(screen.getByRole("button", { name: "下一步" }));
  expect(screen.queryByRole("checkbox", { name: "确认本方账户" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("流水文件"), { target: { files: [new File(["synthetic"], "statement.xlsx")] } });
  fireEvent.click(screen.getByRole("button", { name: /^预\s*览$/ }));
}

it.each([true, false])("imports to an explicitly selected account without manual entry rights (bank page access: %s)", async canViewBankAccounts => {
  post.mockResolvedValue(ok({ id: 9, status: "CONFIRMED", warnings: [], field_access: fullFinanceAccess("bank_import") }));
  render(<AppProviders><CashJournalPage canImport canViewBankAccounts={canViewBankAccounts} /></AppProviders>);
  const toolbar = within(screen.getByRole("toolbar", { name: "日记账操作" }));
  expect(toolbar.getAllByRole("button")).toEqual([toolbar.getByRole("button", { name: "导入流水" })]);
  await previewStatement();
  await screen.findByRole("button", { name: /^完\s*成$/ });
  expect(post).toHaveBeenCalledOnce();
  const options = post.mock.calls[0][1];
  expect(options.body.account_id).toBe(1);
  expect(options.bodySerializer().has("confirm_account")).toBe(false);
  expect(Boolean(screen.queryByText(/银行账户 → 账户详情 → 导入记录/))).toBe(canViewBankAccounts);
});

it("keeps the batch in preview after confirming the account opening", async () => {
  const preview = { id: 9, version: 1, account_id: 1, status: "PREVIEW", opening_confirmed: false, can_open: true, rows: [], capabilities: { can_confirm: true }, field_access: fullFinanceAccess("bank_import") };
  const account = { id: 1, version: 1, field_access: fullFinanceAccess("bank") };
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation((path: string, options: unknown) => path.endsWith("/bank-accounts/{account_id}") ? Promise.resolve(ok(account))
    : path.endsWith("/bank-imports/{batch_id}") ? Promise.resolve(ok({ ...preview, opening_confirmed: true })) : originalGet(path, options));
  post.mockResolvedValueOnce(ok(preview)).mockResolvedValueOnce(ok(account));
  render(<AppProviders><CashJournalPage canImport /></AppProviders>);
  await previewStatement();
  fireEvent.click(await screen.findByRole("button", { name: "确认期初" }));
  await screen.findByLabelText("期初日期");
  input("期初日期", "2026-10-01"); input("期初余额", "0.00"); input("凭证依据", "测试回单"); input("处理原因", "首次入账");
  fireEvent.click(screen.getByRole("button", { name: /^确\s*认$/ }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "确认期初" })).not.toBeInTheDocument());
  expect(screen.getByRole("button", { name: "确认入账" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^完\s*成$/ })).not.toBeInTheDocument();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/cash-journal"))).toHaveLength(1);
});

it("promotes expense to the single primary action when income cannot be recorded", () => {
  render(<AppProviders><CashJournalPage fieldAccess={{ ...fullFinanceAccess("cash"), income: { read: "full", editable: false, exportable: false } }} canCreate canAllocate /></AppProviders>);
  const toolbar = screen.getByRole("toolbar", { name: "日记账操作" });
  expect(within(toolbar).queryByRole("button", { name: "登记收入" })).not.toBeInTheDocument();
  expect(within(toolbar).getByRole("button", { name: "登记支出" })).toHaveClass("ant-btn-primary");
});

it.each([
  ["income", "receivable_id", "登记收入"],
  ["expense", "finance_approval_id", "登记支出"],
])("keeps the permitted %s action when every journal filter is hidden", async (amount, target, label) => {
  const fields = fullFinanceAccess("cash");
  render(<AppProviders><CashJournalPage fieldAccess={{ [amount]: fields[amount], [target]: fields[target] }} canCreate /></AppProviders>);
  const toolbar = screen.getByRole("toolbar", { name: "日记账操作" });
  const action = within(toolbar).getByRole("button", { name: label });
  expect(within(toolbar).getAllByRole("button")).toEqual([action]);
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  expect(action.closest(".erp-scroll-list-filters")).toBeInTheDocument();
  await screen.findByRole("columnheader", { name: "实际收付日期" });
});

it.each([
  { action: "登记收入", amount: "本次实际收入（元）", counterparty: "付款人", otherAmount: "本次实际支出（元）" },
  { action: "登记支出", amount: "本次实际支出（元）", counterparty: "收款人", otherAmount: "本次实际收入（元）" },
])("opens $action in a centered form and cancellation neither saves nor retains draft values", async ({ action, amount, counterparty, otherAmount }) => {
  render(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate canAllocate /></AppProviders>);
  fireEvent.click(within(screen.getByRole("toolbar", { name: "日记账操作" })).getByRole("button", { name: action }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(action, { exact: true })).toBeInTheDocument();
  expect(dialog.closest(".ant-modal-wrap")).toHaveClass("ant-modal-centered");
  expect(within(dialog).getByText("请选择银行账户")).toBeInTheDocument();
  expect(within(dialog).getByLabelText("摘要")).toHaveAttribute("placeholder", "请输入摘要");
  expect(within(dialog).getByLabelText(amount)).toHaveAttribute("placeholder", action === "登记收入" ? "请输入收入金额" : "请输入支出金额");
  expect(within(dialog).getByLabelText(counterparty)).toHaveAttribute("placeholder", `请输入${counterparty}`);
  expect(within(dialog).queryByLabelText(otherAmount)).not.toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText("摘要"), { target: { value: "尚未提交的草稿" } });
  fireEvent.click(within(dialog).getByRole("button", { name: /取\s*消/ }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(within(screen.getByRole("toolbar", { name: "日记账操作" })).getByRole("button", { name: action }));
  const reopened = await screen.findByRole("dialog");
  expect(within(reopened).getByLabelText("摘要")).toHaveValue("");
});

it("blocks a deferred valid form submission after maintenance permission is revoked", async () => {
  const moneyRule = moneyRules.find(rule => rule.validator)!;
  const original = moneyRule.validator!;
  let defer = false;
  let started = false;
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const validator = vi.spyOn(moneyRule, "validator").mockImplementation(async (rule, value) => {
    await original(rule, value);
    if (defer) { started = true; await gate; }
  });
  try {
    const props = { open: true, entry, onClose: vi.fn(), onSaved: vi.fn() };
    const view = render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess("cash")} {...props} canManage /></AppProviders>);
    await selectTarget(); input("本次关联金额（元）", "3000");
    await waitFor(() => expect(validator).toHaveBeenCalled());
    defer = true;
    fireEvent.click(screen.getByRole("button", { name: "保存追加关联" }));
    await waitFor(() => expect(started).toBe(true));
    view.rerender(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess("cash")} {...props} canManage={false} /></AppProviders>);
    await act(async () => { release(); await gate; });
    expect(post).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "保存追加关联" })).not.toBeInTheDocument();
  } finally { release(); validator.mockRestore(); }
});

it("allows allocation-only users to inspect entries without offering cash creation", async () => {
  render(<AppProviders><CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate={false} canAllocate /></AppProviders>);
  expect(screen.queryByRole("button", { name: "登记收入" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记支出" })).not.toBeInTheDocument();
});

it("unlinks an expense allocation through the shared journal editor", async () => {
  const allocation = { id: 'c83bf4f2-3789-4855-9dd6-739ce94208dd', finance_approval_id: 31, amount: '6000.00', category: 'PROJECT_PAYMENT', field_access: fullFinanceAccess('cash') };
  render(<AppProviders><CashJournalEditor open canManage entry={withFinanceFields({ ...entry, income: '0.00', expense: '10000.00', allocations: [allocation] }, 'cash')} allocation={allocation} unlink onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByRole('textbox', { name: '更正原因' }), { target: { value: '分配撤回' } });
  fireEvent.click(screen.getByRole('button', { name: '解除关联' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/cash-journal/{entry_id}/allocations/{allocation_id}/unlink', expect.objectContaining({ params: { path: { entry_id: 1, allocation_id: allocation.id } }, body: expect.objectContaining({ version: 3, reason: '分配撤回' }) })));
});


it("changes the existing expense allocation with the released capacity", async () => {
  const allocation = { id: 'c83bf4f2-3789-4855-9dd6-739ce94208dd', finance_approval_id: 31, amount: '6000.00', category: 'PROJECT_PAYMENT', field_access: fullFinanceAccess('cash') };
  render(<AppProviders><CashJournalEditor open canManage entry={withFinanceFields({ ...entry, income: '0.00', expense: '10000.00', allocations: [allocation] }, 'cash')} allocation={allocation} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByRole('textbox', { name: '更正原因' }), { target: { value: '分配更正' } });
  fireEvent.change(screen.getByRole('textbox', { name: '本次关联金额（元）' }), { target: { value: '5000.00' } });
  fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/v1/annotation-projects/cash-journal/{entry_id}/allocations/{allocation_id}', expect.objectContaining({ body: expect.objectContaining({ version: 3, finance_approval_id: 31, amount: '5000.00', reason: '分配更正' }) })));
});

it("preselects the approval context in the existing append editor", async () => {
  render(<AppProviders><CashJournalEditor open canManage entry={withFinanceFields({ ...entry, income: '0.00', expense: '10000.00' }, 'cash')} approvalContext={{ id: 32, label: '合成审批' }} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(screen.getByText('合成审批')).toBeInTheDocument();
  fireEvent.change(screen.getByRole('textbox', { name: '本次关联金额（元）' }), { target: { value: '1000.00' } });
  fireEvent.click(screen.getByRole('button', { name: '保存追加关联' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/cash-journal/{entry_id}/allocations', expect.objectContaining({ body: expect.objectContaining({ allocations: [{ finance_approval_id: 32, amount: '1000.00' }] }) })));
});

it.each([1, null])('offers allocation corrections only for bank-owned expense facts %s', async bankAccount => {
  const allocation = { id: 'c83bf4f2-3789-4855-9dd6-739ce94208dd', finance_approval_id: 31, amount: '6000.00', category: 'PROJECT_PAYMENT' };
  get.mockResolvedValue(ok({ ...entry, income: '0.00', expense: '10000.00', bank_account_id: bankAccount, inclusion_state: 'POSTED', allocations: [allocation] }));
  render(<AppProviders><CashDetail entryId={1} canManage onClose={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('支出 ¥10,000.00')).toBeInTheDocument();
  if (bankAccount) {
    expect(screen.getByRole('button', { name: '修改关联' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '解除关联' })).toBeInTheDocument();
  } else {
    expect(screen.queryByRole('button', { name: '修改关联' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '解除关联' })).not.toBeInTheDocument();
  }
});

it("persists cash journal filters across bare-path return, honors explicit URL overrides and popstate, and clears cleanly", async () => {
  const base = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, ...rest: unknown[]) =>
    path === "/api/v1/annotation-projects/cash-journal" ? ok({ items: [entry], total: 41 }) : base(path, ...rest),
  );
  const journalQuery = () => get.mock.calls.filter(([path]) => path === "/api/v1/annotation-projects/cash-journal").at(-1)?.[1].params.query;
  window.history.replaceState(null, "", "/workbench/cash");
  const view = render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/workbench/cash">
        <CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("合同回款");
  const payerInput = screen.getByRole("searchbox", { name: "筛选收付款方" });
  fireEvent.change(payerInput, { target: { value: "客户甲" } });
  fireEvent.keyDown(payerInput, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(journalQuery()).toEqual(expect.objectContaining({ payer: "客户甲" })));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选记账状态" }));
  fireEvent.click(await screen.findByText("已记账", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(journalQuery()).toEqual(expect.objectContaining({ inclusion_state: "POSTED", payer: "客户甲" })));
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(journalQuery()).toEqual(expect.objectContaining({ offset: 20, inclusion_state: "POSTED", payer: "客户甲" })));
  expect(new URLSearchParams(window.location.search).get("state")).toBe("POSTED");
  expect(new URLSearchParams(window.location.search).get("payer")).toBe("客户甲");
  expect(new URLSearchParams(window.location.search).get("cash_page")).toBe("2");
  view.unmount();

  // Bare path restores saved filters and mirrors them into the URL.
  window.history.replaceState(null, "", "/workbench/cash");
  const restored = render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/workbench/cash">
        <CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await waitFor(() => expect(journalQuery()).toEqual(expect.objectContaining({ offset: 20, inclusion_state: "POSTED", payer: "客户甲" })));
  expect(screen.getByRole("searchbox", { name: "筛选收付款方" })).toHaveValue("客户甲");
  expect(new URLSearchParams(window.location.search).get("state")).toBe("POSTED");
  expect(new URLSearchParams(window.location.search).get("cash_page")).toBe("2");

  // Same-path popstate deep link overrides filters immediately.
  window.history.replaceState(null, "", "/workbench/cash?state=EXCLUDED&payer=%E5%AE%A2%E6%88%B7%E4%B9%99");
  act(() => { window.dispatchEvent(new PopStateEvent("popstate")); });
  await waitFor(() => expect(journalQuery()).toEqual(expect.objectContaining({ inclusion_state: "EXCLUDED", payer: "客户乙", offset: 0 })));
  expect(screen.getByRole("searchbox", { name: "筛选收付款方" })).toHaveValue("客户乙");

  // Clear filters resets ControlledSearchInput visible value and URL params.
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "筛选收付款方" })).toHaveValue(""));
  expect(new URLSearchParams(window.location.search).get("state")).toBeNull();
  expect(new URLSearchParams(window.location.search).get("payer")).toBeNull();
  restored.unmount();
});


it.each(["REFUND", "LOAN_REPAYMENT"] as const)("only lists relevant approval lines for %s", async kind => {
  const allocations: CashEntry["allocations"] = [
    { id: "one", finance_approval_id: 1, amount: "40.00", business: { kind: "FINANCE_APPROVAL", approval_type: "LOAN_REQUEST", label: "借款单" } },
    { id: "two", finance_approval_id: 2, amount: "60.00", business: { kind: "FINANCE_APPROVAL", approval_type: "EXPENSE_CLAIM", label: "报销单" } },
  ];
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <CashRefundDialog kind={kind} entry={{ ...entry, allocations, income: "0.00", expense: "100.00" }} onSaved={vi.fn()} onDenied={vi.fn()} onClose={vi.fn()} />
  </ConfigProvider></AppProviders>);
  await waitFor(() => expect(screen.getByText(kind === "REFUND" ? "报销单" : "借款单")).toBeVisible());
  expect(screen.queryByText(kind === "REFUND" ? "借款单" : "报销单")).toBeNull();
});
