import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ReceiptLedger, ReceiptList, ReceivableList } from './FinanceLedgers';
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
beforeEach(() => {
  vi.clearAllMocks(); window.history.replaceState(null, '', '/receipts');
  get.mockResolvedValue({ data: { items: [], count: 45 }, response: new Response() });
});
it('keeps each receipt tab, active search and table header in the page scroll context', async () => {
  render(<ReceiptLedger canRecord={false} canViewReceipts canViewReceivables />);
  for (const [tab, heading] of [['收款记录', '流水号'], ['应收与逾期', '到期日']]) {
    fireEvent.click(screen.getByRole('tab', {name: tab}));
    const column = await screen.findByRole('columnheader', {name: heading});
    expect(column.closest('.ant-table-sticky-holder')).toBeInTheDocument();
    expect(screen.getByRole('tablist')).toHaveAttribute('data-sticky-layer');
    await waitFor(() => expect(screen.getByPlaceholderText('项目名称或编号').closest('.receipt-ledger-filters')).toHaveAttribute('data-sticky-layer'));
  }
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
