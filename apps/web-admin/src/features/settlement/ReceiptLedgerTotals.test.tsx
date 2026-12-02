import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ReceiptLedger, ReceivableList } from './FinanceLedgers';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { fullFinanceAccess } from '../../test/financeFixtures';
import type { FieldAccessMap } from '../../shared/finance/fieldAccess';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));

const RECEIPTS = '/api/v1/annotation-projects/settlement/receipts/summary';
const RECEIVABLES = '/api/v1/annotation-projects/settlement/receivables/summary';
const masked = { read: 'masked' as const, editable: false, exportable: false };
const capabilities = (receivable: FieldAccessMap = fullFinanceAccess('receivable')) =>
  ({ ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { receipt: fullFinanceAccess('receipt'), receivable } });
const totals = {
  [RECEIPTS]: { month_received_amount: '1234.5', partial: false, as_of: '2026-11-29' },
  [RECEIVABLES]: { outstanding_amount: '187.00', overdue_amount: '110.00', partial: false, as_of: '2026-11-29' },
};
/** Serves the two totals by path and an empty 45-row page for every list. */
function serve(overrides: Partial<Record<string, object | Response>> = {}) {
  const bodies: Record<string, object | Response> = { ...totals, ...overrides };
  get.mockImplementation((path: string) => {
    const body = bodies[path];
    if (body instanceof Response) return Promise.resolve({ error: { detail: '失败' }, response: body });
    return Promise.resolve({ data: body ?? { items: [], count: 45 }, response: new Response() });
  });
}
const listQuery = () => get.mock.calls.filter(([path]) => path.endsWith('/settlement/receivables')).at(-1)?.[1].params.query;

beforeEach(() => { vi.clearAllMocks(); window.history.replaceState(null, '', '/receipts'); serve(); });

it('shows the receipt and receivable totals between the tabs and the filters', async () => {
  const view = render(<ReceiptLedger canRecord={false} canViewReceipts canViewReceivables capabilities={capabilities()} />);
  const received = await screen.findByLabelText('本月回款');
  await waitFor(() => expect(received).toHaveTextContent('1,234.50元'));
  const chrome = view.container.querySelector('.erp-scroll-list-chrome')!;
  const slot = received.closest('.erp-scroll-list-summary')!;
  expect(chrome).toContainElement(slot as HTMLElement);
  expect(slot.compareDocumentPosition(screen.getByRole('search')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(received.closest('.commercial-stat')).toHaveClass('commercial-stat-positive');
  // Receipts this month only describe a figure; the receivable totals open their filtered list.
  expect(received.closest('button')).toBeNull();
  expect(within(slot as HTMLElement).getByRole('button', { name: '应收待收 187.00元' })).toBeVisible();
  const overdue = within(slot as HTMLElement).getByRole('button', { name: '逾期金额 110.00元' });
  expect(overdue).toHaveClass('commercial-stat-warning');
  expect(screen.queryByText('仅含可查看金额的项目')).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(RECEIPTS, { signal: expect.any(AbortSignal) });
  expect(get).toHaveBeenCalledWith(RECEIVABLES, { signal: expect.any(AbortSignal) });
  // Switching tabs keeps the same totals instead of reloading them.
  fireEvent.click(screen.getByRole('tab', { name: '应收与逾期' }));
  await screen.findByRole('columnheader', { name: '到期日' });
  expect(get.mock.calls.filter(([path]) => path.endsWith('/summary'))).toHaveLength(2);
});

it('opens the overdue and outstanding receivables from their cards and keeps the scope in the URL', async () => {
  window.history.replaceState(null, '', '/receipts?receivable_page=3');
  render(<ReceiptLedger canRecord={false} canViewReceipts canViewReceivables capabilities={capabilities()} />);
  fireEvent.click(await screen.findByRole('button', { name: '逾期金额 110.00元' }));
  expect(await screen.findByRole('tab', { name: '应收与逾期', selected: true })).toBeVisible();
  await waitFor(() => expect(listQuery()).toMatchObject({ overdue_only: true, offset: 0 }));
  expect(listQuery()).not.toHaveProperty('outstanding_only');
  const query = new URLSearchParams(window.location.search);
  expect([query.get('receipt_tab'), query.get('receivable_scope'), query.get('receivable_page')]).toEqual(['receivables', 'overdue', null]);
  expect(screen.getByRole('combobox', { name: '应收范围' }).closest('.ant-select')).toHaveTextContent('已逾期');

  // A second card click while the receivables are open still applies its own scope.
  fireEvent.click(screen.getByRole('button', { name: '应收待收 187.00元' }));
  await waitFor(() => expect(listQuery()).toMatchObject({ outstanding_only: true, offset: 0 }));
  expect(listQuery()).not.toHaveProperty('overdue_only');
  expect(screen.getByRole('combobox', { name: '应收范围' }).closest('.ant-select')).toHaveTextContent('待收');
});

it('lets the scope filter be changed or cleared from the receivable filters', async () => {
  render(<ReceivableList capabilities={capabilities()} />);
  await waitFor(() => expect(listQuery()).toMatchObject({ offset: 0 }));
  const scope = screen.getByRole('combobox', { name: '应收范围' });
  expect(screen.getByRole('search', { name: '应收与逾期筛选' })).toContainElement(scope);
  fireEvent.mouseDown(scope);
  fireEvent.click(screen.getByTitle('待收'));
  await waitFor(() => expect(listQuery()).toMatchObject({ outstanding_only: true }));
  expect(new URLSearchParams(window.location.search).get('receivable_scope')).toBe('outstanding');
  fireEvent.mouseDown(scope);
  fireEvent.click(screen.getByTitle('已逾期'));
  await waitFor(() => expect(listQuery()).toMatchObject({ overdue_only: true }));
  expect(listQuery()).not.toHaveProperty('outstanding_only');
  fireEvent.click(scope.closest('.ant-select')!.querySelector('.ant-select-clear')!);
  await waitFor(() => expect(listQuery()).not.toHaveProperty('overdue_only'));
  expect(listQuery()).not.toHaveProperty('outstanding_only');
  expect(window.location.search).not.toContain('receivable_scope');
});

it('explains withheld and partial totals and never offers a filter the list would reject', async () => {
  serve({
    [RECEIPTS]: { month_received_amount: null, partial: false, as_of: '2026-11-29' },
    [RECEIVABLES]: { outstanding_amount: '80.00', overdue_amount: null, partial: true, as_of: '2026-11-29' },
  });
  window.history.replaceState(null, '', '/receipts?receipt_tab=receivables&receivable_scope=overdue');
  render(<ReceiptLedger canRecord={false} canViewReceipts canViewReceivables capabilities={capabilities({ ...fullFinanceAccess('receivable'), overdue_amount: masked })} />);
  await waitFor(() => expect(screen.getByLabelText('本月回款').textContent).toBe('无权限'));
  expect(screen.getByLabelText('逾期金额').textContent).toBe('无权限');
  expect(screen.queryByRole('button', { name: /逾期金额/ })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '应收待收 80.00元' })).toHaveTextContent('仅含可查看金额的项目');
  // A bookmarked overdue scope is dropped when 逾期 cannot be read in full.
  await waitFor(() => expect(listQuery()).toMatchObject({ offset: 0 }));
  expect(listQuery()).not.toHaveProperty('overdue_only');
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '应收范围' }));
  expect(screen.getByTitle('待收')).toBeInTheDocument();
  expect(screen.queryByTitle('已逾期')).not.toBeInTheDocument();
});

it('keeps the outstanding card informational without full 待收 access', async () => {
  render(<ReceiptLedger canRecord={false} canViewReceipts={false} canViewReceivables capabilities={capabilities({ ...fullFinanceAccess('receivable'), outstanding_amount: masked, overdue_amount: masked })} />);
  await waitFor(() => expect(screen.getByLabelText('应收待收')).toHaveTextContent('187.00元'));
  expect(screen.queryByRole('button', { name: /应收待收|逾期金额/ })).not.toBeInTheDocument();
  expect(screen.queryByRole('combobox', { name: '应收范围' })).not.toBeInTheDocument();
});

it('loads only the totals the viewer may list and keeps zero overdue neutral', async () => {
  serve({ [RECEIVABLES]: { outstanding_amount: '50.00', overdue_amount: '0.00', partial: false, as_of: '2026-11-29' } });
  render(<ReceiptLedger canRecord={false} canViewReceipts={false} canViewReceivables capabilities={capabilities()} />);
  const overdue = await screen.findByRole('button', { name: '逾期金额 0.00元' });
  expect(overdue).not.toHaveClass('commercial-stat-warning');
  expect(screen.queryByLabelText('本月回款')).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path === RECEIPTS)).toBe(false);
});

it('shows a failed total as not loaded without blocking the ledger', async () => {
  serve({ [RECEIPTS]: new Response(null, { status: 500 }) });
  render(<ReceiptLedger canRecord={false} canViewReceipts canViewReceivables={false} capabilities={capabilities()} />);
  await waitFor(() => expect(screen.getByLabelText('本月回款').textContent).toBe('未能加载'));
  expect(await screen.findByRole('columnheader', { name: '流水号' })).toBeVisible();
  expect(screen.queryByLabelText('应收待收')).not.toBeInTheDocument();
});
