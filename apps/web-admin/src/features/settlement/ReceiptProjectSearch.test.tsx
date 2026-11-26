import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ReceiptLedger, ReceiptList, ReceivableList } from './FinanceLedgers';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
beforeEach(() => {
  vi.clearAllMocks(); window.history.replaceState(null, '', '/receipts');
  get.mockResolvedValue({ data: { items: [], count: 45 }, response: new Response() });
});
it('keeps one page focus target and pins the active receipt tab and filters', async () => {
  const { container } = render(<ReceiptLedger canRecord={false} canViewReceipts canViewReceivables />);
  const page = screen.getByRole('region', { name: '收款台账' });
  expect(page).toHaveAttribute('tabindex', '-1');
  expect(screen.queryByRole('heading', { name: '收款台账' })).not.toBeInTheDocument();
  for (const [tab, heading] of [['收款记录', '流水号'], ['应收与逾期', '到期日']]) {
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
  expect(screen.queryByRole('tab', { name: '收款记录' })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith('/receipts'))).toBe(false);
});

it.each(['receipt', 'receivable'])('searches %s projects only after submit, preserves business search and pages applied filters', async kind => {
  render(kind === 'receipt' ? <ReceiptList canRecord={false} /> : <ReceivableList />);
  await screen.findByTitle('2');
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /刷\s*新/ })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '上一页' })).not.toBeInTheDocument();
  const input = screen.getByPlaceholderText('项目名称或编号');
  const count = get.mock.calls.length;
  fireEvent.change(input, { target: { value: ' FIN-1 ' } });
  expect(get.mock.calls).toHaveLength(count);
  fireEvent.click(screen.getByRole('button', { name: /搜\s*索/ }));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ project_search: 'FIN-1', offset: 0 }));
  const business = screen.getByLabelText('搜索台账');
  fireEvent.change(business, { target: { value: 'INV' } });
  fireEvent.keyDown(business, { key: 'Enter', code: 'Enter', charCode: 13, keyCode: 13 });
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ project_search: 'FIN-1', search: 'INV' }));
  fireEvent.change(input, { target: { value: '未提交' } });
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ project_search: 'FIN-1', offset: 20 }));
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', charCode: 13, keyCode: 13 });
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ project_search: '', offset: 0, search: 'INV' }));
  expect(get.mock.calls.some(([path]) => path.endsWith('/projects'))).toBe(false);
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
  fireEvent.click(screen.getByRole('button', { name: /搜\s*索/ }));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query.offset).toBe(0));
  const count = get.mock.calls.length;
  fireEvent.click(screen.getByRole('button', { name: /搜\s*索/ }));
  await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(count));
});
