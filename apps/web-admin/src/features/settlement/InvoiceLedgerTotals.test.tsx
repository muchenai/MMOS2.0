import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { InvoiceLedger } from './FinanceLedgers';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { fullFinanceAccess } from '../../test/financeFixtures';
import type { FieldAccessMap } from '../../shared/finance/fieldAccess';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));

const SUMMARY = '/api/v1/annotation-projects/settlement/invoices/summary';
const MATTERS = '/api/v1/annotation-projects/finance/invoice-matters';
const masked = { read: 'masked' as const, editable: false, exportable: false };
// 开票申请与待开票入口仍以查看项目为前提（FIN-019 只解绑发票、回款台账）。
const capabilities = (invoice: FieldAccessMap = fullFinanceAccess('invoice'), operations: Record<string, boolean> = { 'annotation.view_project': true }) =>
  ({ ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { invoice }, operations });
const totals = { pending_amount: '1200.00', month_issued_amount: '880.5', month_reversed_amount: '0.00', partial: false, as_of: '2026-11-29' };
/** Serves the totals and an empty 45-row page for every list. */
function serve(summary: object | Response = totals) {
  get.mockImplementation((path: string) => {
    if (path !== SUMMARY) return Promise.resolve({ data: { items: [], count: 45, field_access: {} }, response: new Response() });
    if (summary instanceof Response) return Promise.resolve({ error: { detail: '失败' }, response: summary });
    return Promise.resolve({ data: summary, response: new Response() });
  });
}
const mattersQuery = () => get.mock.calls.filter(([path]) => path === MATTERS).at(-1)?.[1].params.query;
const ledger = (invoice?: FieldAccessMap) => render(<AppProviders><InvoiceLedger canManage={false} capabilities={capabilities(invoice)} /></AppProviders>);

beforeEach(() => { vi.clearAllMocks(); window.history.replaceState(null, '', '/invoices'); serve(); });

it('shows the invoice totals between the tabs and the filters and keeps them across tabs', async () => {
  const view = ledger();
  const issued = await screen.findByLabelText('本月已开票');
  await waitFor(() => expect(issued).toHaveTextContent('880.50元'));
  const slot = issued.closest('.erp-scroll-list-summary')!;
  expect(view.container.querySelector('.erp-scroll-list-chrome')).toContainElement(slot as HTMLElement);
  expect(issued.closest('.commercial-stat')).toHaveClass('commercial-stat-positive');
  // Only 待开票 opens a list; the monthly figures describe the ledger.
  expect(within(slot as HTMLElement).getByRole('button', { name: '待开票金额 1,200.00元' })).toBeVisible();
  expect(issued.closest('button')).toBeNull();
  expect(screen.getByLabelText('本月已冲销').closest('button')).toBeNull();
  expect(screen.getByLabelText('本月已冲销')).toHaveTextContent('0.00元');
  expect(screen.queryByText('仅含可查看金额的项目')).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(SUMMARY, { signal: expect.any(AbortSignal) });
  fireEvent.click(screen.getByRole('tab', { name: '发票' }));
  await screen.findByRole('columnheader', { name: '发票号码' });
  expect(screen.getByLabelText('本月已开票')).toHaveTextContent('880.50元');
  expect(get.mock.calls.filter(([path]) => path === SUMMARY)).toHaveLength(1);
});

it('opens on the invoice ledger and withholds billing applications without project viewing permission', async () => {
  serve({ ...totals, pending_amount: null });
  render(<AppProviders><InvoiceLedger canManage={false} capabilities={capabilities(undefined, {})} /></AppProviders>);
  await screen.findByRole('columnheader', { name: '发票号码' });
  expect(screen.queryByRole('tab', { name: '开票申请' })).not.toBeInTheDocument();
  await waitFor(() => expect(screen.getByLabelText('本月已开票')).toHaveTextContent('880.50元'));
  expect(screen.queryByRole('button', { name: /^待开票金额/ })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path === MATTERS)).toBe(false);
});

it.each([
  ['from the invoice tab', '/invoices?invoice_tab=invoices&matter_page=3'],
  ['while the matters are open', '/invoices?matter_status=COMPLETED&matter_page=3'],
])('opens the pending matters from the 待开票 card %s', async (_, url) => {
  window.history.replaceState(null, '', url);
  ledger();
  fireEvent.click(await screen.findByRole('button', { name: '待开票金额 1,200.00元' }));
  expect(await screen.findByRole('tab', { name: '开票申请', selected: true })).toBeVisible();
  await waitFor(() => expect(mattersQuery()).toMatchObject({ status: 'PENDING', offset: 0 }));
  const query = new URLSearchParams(window.location.search);
  expect([query.get('invoice_tab'), query.get('matter_status'), query.get('matter_page')]).toEqual(['matters', 'PENDING', null]);
  expect(screen.getByRole('combobox', { name: '开票申请状态' }).closest('.ant-select')).toHaveTextContent('待开票');
});

it('explains withheld and partial totals', async () => {
  serve({ pending_amount: '40.00', month_issued_amount: null, month_reversed_amount: '5.00', partial: true, as_of: '2026-11-29' });
  ledger();
  await waitFor(() => expect(screen.getByLabelText('本月已开票').textContent).toBe('无权限'));
  expect(screen.getByRole('button', { name: '待开票金额 40.00元' })).toHaveTextContent('仅含可查看金额的项目');
  expect(screen.getByLabelText('本月已冲销').closest('.commercial-stat')).toHaveTextContent('5.00元仅含可查看金额的项目');
});

it.each(['status', 'amount'])('keeps 待开票 informational without full %s access', async field => {
  ledger({ ...fullFinanceAccess('invoice'), [field]: masked });
  await waitFor(() => expect(screen.getByLabelText('待开票金额')).toHaveTextContent('1,200.00元'));
  expect(screen.queryByRole('button', { name: /待开票金额/ })).not.toBeInTheDocument();
});

it('does not offer the card when the pending total is withheld', async () => {
  serve({ ...totals, pending_amount: null });
  ledger();
  await waitFor(() => expect(screen.getByLabelText('待开票金额').textContent).toBe('无权限'));
  expect(screen.queryByRole('button', { name: /待开票金额/ })).not.toBeInTheDocument();
});

it('shows a failed total as not loaded without blocking the ledger', async () => {
  serve(new Response(null, { status: 500 }));
  ledger();
  await waitFor(() => expect(screen.getByLabelText('待开票金额').textContent).toBe('未能加载'));
  expect(screen.getByLabelText('本月已冲销').textContent).toBe('未能加载');
  expect(await screen.findByRole('columnheader', { name: '事项' })).toBeVisible();
});

it('does not load the totals inside project finance', async () => {
  render(<AppProviders><InvoiceLedger embedded canManage={false} projectId={7} capabilities={capabilities()} /></AppProviders>);
  await screen.findByRole('columnheader', { name: '发票号码' });
  expect(screen.queryByLabelText('待开票金额')).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path === SUMMARY)).toBe(false);
});
