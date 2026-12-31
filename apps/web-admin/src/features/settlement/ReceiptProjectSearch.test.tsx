import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ReceiptLedger, ReceiptList, ReceivableList } from './FinanceLedgers';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { fullFinanceAccess } from '../../test/financeFixtures';
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
beforeEach(() => {
  vi.clearAllMocks(); window.history.replaceState(null, '', '/receipts');
  get.mockResolvedValue({ data: { items: [], count: 45 }, response: new Response() });
});
it.each([undefined, 42])('groups both receipt amounts for project scope %s', async projectId => {
  const receipt = { id: 1, amount: '17280.00', unallocated_amount: '1234.50', field_access: fullFinanceAccess('receipt') };
  get.mockResolvedValue({ data: { items: [receipt], count: 1 }, response: new Response() });
  render(<ReceiptList canRecord={false} projectId={projectId} />);
  expect(await screen.findByText('17,280.00')).toBeVisible();
  expect(screen.getByText('1,234.50')).toBeVisible();
});

it('keeps one page focus target and pins the active receipt tab and filters', async () => {
  const { container } = render(<ReceiptLedger canRecord={false} canViewReceipts canViewReceivables />);
  const page = screen.getByRole('region', { name: '回款' });
  expect(page).toHaveAttribute('tabindex', '-1');
  expect(screen.queryByRole('heading', { name: '回款' })).not.toBeInTheDocument();
  for (const [tab, heading] of [['回款记录', '流水号'], ['应收与逾期', '到期日']]) {
    fireEvent.click(screen.getByRole('tab', {name: tab}));
    const column = await screen.findByRole('columnheader', {name: heading});
    expect(page.querySelector('.erp-scroll-list-table')).toContainElement(column);
    expect(page.querySelector('.erp-scroll-list-pager')).toContainElement(screen.getByTitle('2'));
    expect([...container.querySelectorAll('#page-title')]).toEqual([page]);
    const filters = screen.getByRole('search');
    expect(page.querySelector('.erp-scroll-list-chrome')).toContainElement(filters);
    expect(filters).toContainElement(screen.getByPlaceholderText('项目名称或编号'));
  }
});

it('puts the authorized cash journal action after the receipt filters', async () => {
  const navigate = vi.fn();
  const capabilities = { ...EMPTY_CAPABILITIES, finance_access: true, operations: { 'annotation.create_cash_entry': true } };
  render(<ReceiptLedger canRecord canViewReceipts canViewReceivables capabilities={capabilities} navigate={navigate} />);
  const action = await screen.findByRole('button', { name: '前往日记账登记收入' });
  expect(screen.getByRole('search').lastElementChild).toBe(action);
  fireEvent.click(action);
  expect(navigate).toHaveBeenCalledWith('/workbench/cash');
  fireEvent.click(screen.getByRole('tab', { name: '应收与逾期' }));
  expect(await screen.findByRole('columnheader', { name: '到期日' })).toBeVisible();
  expect(screen.queryByRole('button', { name: '前往日记账登记收入' })).not.toBeInTheDocument();
});

it('opens only the permitted receipt view for a bookmarked hidden tab', async () => {
  window.history.replaceState(null, '', '/receipts?receipt_tab=receipts');
  render(<ReceiptLedger canRecord={false} canViewReceipts={false} canViewReceivables />);
  await screen.findByRole('columnheader', { name: '到期日' });
  expect(screen.getByRole('tab', { name: '应收与逾期' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.queryByRole('tab', { name: '回款记录' })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith('/receipts'))).toBe(false);
});

const receivableCapabilities = (access = fullFinanceAccess('receivable')) => ({ ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { receivable: access } });

it('keeps one icon search box for receivables that also matches 发票号 and pages the submitted keyword', async () => {
  render(<ReceivableList capabilities={receivableCapabilities()} />);
  await screen.findByTitle('2');
  const filters = screen.getByRole('search', { name: '应收与逾期筛选' });
  expect(within(filters).getAllByRole('searchbox')).toHaveLength(1);
  expect(screen.queryByLabelText('搜索台账')).not.toBeInTheDocument();
  // No separate project picker: the only dropdown is the 待收/逾期 scope.
  expect(within(filters).getAllByRole('combobox')).toEqual([within(filters).getByRole('combobox', { name: '应收范围' })]);
  expect(screen.queryByRole('button', { name: /刷\s*新/ })).not.toBeInTheDocument();
  const input = screen.getByRole('searchbox', { name: '搜索应收记录' });
  expect(input).toHaveAttribute('placeholder', '项目名称、编号或发票号');
  const button = within(filters).getByRole('button', { name: 'search' });
  expect(button).not.toHaveTextContent(/搜\s*索/);
  const count = get.mock.calls.length;
  fireEvent.change(input, { target: { value: ' INV-1 ' } });
  expect(get.mock.calls).toHaveLength(count);
  fireEvent.click(button);
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ search: 'INV-1', offset: 0 }));
  expect(get.mock.lastCall?.[1].params.query).not.toHaveProperty('project_search');
  expect(new URLSearchParams(window.location.search).get('receivable_search')).toBe('INV-1');
  fireEvent.change(input, { target: { value: '未提交' } });
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ search: 'INV-1', offset: 20 }));
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', charCode: 13, keyCode: 13 });
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ offset: 0 }));
  expect(get.mock.lastCall?.[1].params.query).not.toHaveProperty('search');
  expect(get.mock.calls.some(([path]) => path.endsWith('/projects'))).toBe(false);
});

it('falls back to project-only receivable search without full 发票号 access and restores old bookmarks', async () => {
  window.history.replaceState(null, '', '/receipts?receipt_tab=receivables&receivable_project_search=FIN&receivable_page=2');
  const masked = { ...fullFinanceAccess('receivable'), invoice_no: { read: 'masked' as const, editable: false, exportable: false } };
  render(<ReceivableList capabilities={receivableCapabilities(masked)} />);
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ project_search: 'FIN', offset: 20 }));
  const input = screen.getByRole('searchbox', { name: '搜索应收记录' });
  expect(input).toHaveAttribute('placeholder', '项目名称或编号');
  expect(input).toHaveValue('FIN');
  fireEvent.change(input, { target: { value: 'YY-001' } });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', charCode: 13, keyCode: 13 });
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ project_search: 'YY-001', offset: 0 }));
  expect(get.mock.lastCall?.[1].params.query).not.toHaveProperty('search');
});

it('keeps project-owned receivables on their single ledger search box', async () => {
  render(<ReceivableList projectId={7} capabilities={receivableCapabilities()} />);
  await screen.findByTitle('2');
  expect(screen.getByLabelText('搜索台账')).toBeInTheDocument();
  expect(screen.queryByRole('searchbox', { name: '搜索应收记录' })).not.toBeInTheDocument();
  expect(get.mock.lastCall?.[1].params.path).toEqual({ project_id: 7 });
});
it('keeps project-owned ledgers locked to their route', async () => {
  render(<ReceiptList canRecord={false} projectId={7} />);
  await screen.findByTitle('2');
  expect(screen.queryByPlaceholderText('项目名称或编号')).not.toBeInTheDocument();
  expect(get.mock.lastCall?.[1].params.path).toEqual({ project_id: 7 });
});

it('restores submitted keywords and refreshes when searching the same term again', async () => {
  window.history.replaceState(null, '', '/receipts?receipt_project_search=FIN&receipt_page=2');
  render(<ReceiptList canRecord={false} />);
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ project_search: 'FIN', offset: 20 }));
  expect(screen.getByPlaceholderText('项目名称或编号')).toHaveValue('FIN');
  fireEvent.click(screen.getByRole('button', { name: 'search' }));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query.offset).toBe(0));
  const count = get.mock.calls.length;
  fireEvent.click(screen.getByRole('button', { name: 'search' }));
  await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(count));
});

const receiptCapabilities = (access = fullFinanceAccess('receipt')) => ({ ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { receipt: access } });
const hide = (key: string) => ({ ...fullFinanceAccess('receipt'), [key]: { read: 'masked' as const, editable: false, exportable: false } });

it('keeps one icon search box that also matches 流水号 and submits only on search', async () => {
  render(<ReceiptList canRecord={false} capabilities={receiptCapabilities()} />);
  await screen.findByTitle('2');
  const filters = screen.getByRole('search', { name: '回款记录筛选' });
  expect(within(filters).getAllByRole('searchbox')).toHaveLength(1);
  expect(screen.queryByLabelText('搜索台账')).not.toBeInTheDocument();
  const input = screen.getByRole('searchbox', { name: '搜索回款记录' });
  expect(input).toHaveAttribute('placeholder', '项目名称、编号或流水号');
  const button = within(filters).getByRole('button', { name: 'search' });
  expect(button).not.toHaveTextContent(/搜\s*索/);
  const count = get.mock.calls.length;
  fireEvent.change(input, { target: { value: ' CASH-26 ' } });
  expect(get.mock.calls).toHaveLength(count);
  fireEvent.click(button);
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ search: 'CASH-26', offset: 0 }));
  expect(get.mock.lastCall?.[1].params.query).not.toHaveProperty('project_search');
  expect(new URLSearchParams(window.location.search).get('receipt_search')).toBe('CASH-26');
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', charCode: 13, keyCode: 13 });
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).not.toHaveProperty('search'));
  expect(window.location.search).not.toContain('receipt_search');
});

it('falls back to project-only search when 流水号 is not fully readable', async () => {
  render(<ReceiptList canRecord={false} capabilities={receiptCapabilities(hide('reference'))} />);
  const input = await screen.findByRole('searchbox', { name: '搜索回款记录' });
  expect(input).toHaveAttribute('placeholder', '项目名称或编号');
  fireEvent.change(input, { target: { value: 'FIN' } });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', charCode: 13, keyCode: 13 });
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ project_search: 'FIN', offset: 0 }));
  expect(get.mock.lastCall?.[1].params.query).not.toHaveProperty('search');
});

it('filters receipts by status, resets paging and keeps the choice in the URL', async () => {
  window.history.replaceState(null, '', '/receipts?receipt_page=2');
  render(<ReceiptList canRecord={false} capabilities={receiptCapabilities()} />);
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ offset: 20 }));
  const status = screen.getByRole('combobox', { name: '回款状态' });
  expect(screen.getByRole('search', { name: '回款记录筛选' })).toContainElement(status);
  fireEvent.mouseDown(status);
  expect(screen.getByTitle('已登记')).toBeInTheDocument();
  fireEvent.click(screen.getByTitle('已冲销'));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ status: 'REVERSED', offset: 0 }));
  expect(new URLSearchParams(window.location.search).get('receipt_status')).toBe('REVERSED');
  expect(new URLSearchParams(window.location.search).get('receipt_page')).toBeNull();
});

it('restores a bookmarked status but never sends it without full status access', async () => {
  window.history.replaceState(null, '', '/receipts?receipt_status=POSTED');
  const view = render(<ReceiptList canRecord={false} capabilities={receiptCapabilities()} />);
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ status: 'POSTED' }));
  expect(screen.getByRole('combobox', { name: '回款状态' }).closest('.ant-select')).toHaveTextContent('已登记');
  view.unmount();
  get.mockClear();
  render(<ReceiptList canRecord={false} capabilities={receiptCapabilities(hide('status'))} />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(get.mock.lastCall?.[1].params.query.status).toBeUndefined();
  expect(screen.queryByRole('combobox', { name: '回款状态' })).not.toBeInTheDocument();
});
