import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import FinanceApprovalsPage from './FinanceApprovalsPage';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import type { Capabilities } from '../projects/api';
import { fullFinanceAccess, withFinanceFields } from '../../test/financeFixtures';
import type { FieldAccessMap } from '../../shared/finance/fieldAccess';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));

const LIST = '/api/v1/integrations/finance-approvals';
const SUMMARY = `${LIST}/summary`;
const hidden = { read: 'hidden' as const, editable: false, exportable: false };
const capabilities = (fields: FieldAccessMap = fullFinanceAccess('finance_approval')): Capabilities =>
  ({ ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { finance_approval: fields }, operations: { 'integration.view_finance_approval': true } });
const totals = { unpaid_amount: '1200.5', unpaid_count: 3, paid_amount: '880.00', as_of: '2026-11-30' };
const listPage = { count: 45, summary: {}, items: [], connection: { state: 'UNVERIFIED', reason: '' } };
/** Serves the totals and an empty 45-row page for every list request. */
function serve(summary: object | Response = totals) {
  get.mockImplementation((path: string) => {
    if (path !== SUMMARY) return Promise.resolve({ data: withFinanceFields(listPage, 'finance_approval'), response: new Response() });
    if (summary instanceof Response) return Promise.resolve({ error: { detail: '失败' }, response: summary });
    return Promise.resolve({ data: summary, response: new Response() });
  });
}
const summaryCalls = () => get.mock.calls.filter(([path]) => path === SUMMARY);
const open = (path: string, fields?: FieldAccessMap) =>
  render(<AppProviders><FinanceApprovalsPage path={path} capabilities={capabilities(fields)} navigate={vi.fn()} /></AppProviders>);

beforeEach(() => { vi.clearAllMocks(); window.history.replaceState(null, '', '/finance/approvals'); serve(); });

it.each([
  // The bare path opens project payments when types can be grouped.
  ['/finance/approvals', 'PROJECT_PAYMENT', '待付金额', '待付款审批', '已付金额'],
  ['/finance/approvals/project-payment', 'PROJECT_PAYMENT', '待付金额', '待付款审批', '已付金额'],
  ['/finance/approvals/expense-claim', 'EXPENSE_CLAIM', '待结算金额', '待结算审批', '已付金额'],
  ['/finance/approvals/corporate-payment', 'CORPORATE_PAYMENT', '待付金额', '待付款审批', '已付金额'],
  ['/finance/approvals/loan-request', 'LOAN_REQUEST', '待放款金额', '待放款审批', '已放款金额'],
])('shows the payment totals of %s above the filters', async (path, type, unpaid, count, paid) => {
  window.history.replaceState(null, '', path);
  const view = open(path);
  const pending = await screen.findByLabelText(unpaid);
  await waitFor(() => expect(pending).toHaveTextContent('1,200.50元'));
  expect(screen.getByLabelText(`${count}数量`)).toHaveTextContent('3单');
  const paidCard = screen.getByLabelText(paid).closest('.commercial-stat')!;
  expect(paidCard).toHaveTextContent('880.00元累计至 2026-11-30');
  expect(paidCard).toHaveClass('commercial-stat-negative');
  // The cards describe the category; none of them is a filter.
  expect(view.container.querySelector('.erp-scroll-list-summary button')).toBeNull();
  expect(view.container.querySelector('.erp-scroll-list-summary')).toContainElement(pending);
  expect(get.mock.calls[0][0]).toBe(LIST);
  expect(summaryCalls()).toEqual([[SUMMARY, { params: { query: { approval_type: type } }, signal: expect.any(AbortSignal) }]]);
});

it('keeps the totals of the category while searching, filtering and paging, and refreshes them on 刷新', async () => {
  window.history.replaceState(null, '', '/finance/approvals/corporate-payment');
  open('/finance/approvals/corporate-payment');
  await waitFor(() => expect(screen.getByLabelText('待付金额')).toHaveTextContent('1,200.50元'));
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(LIST, expect.objectContaining({ params: { query: expect.objectContaining({ offset: 20 }) } })));
  const search = screen.getByRole('searchbox', { name: '搜索审批记录' });
  fireEvent.change(search, { target: { value: 'instance-A' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(LIST, expect.objectContaining({ params: { query: expect.objectContaining({ q: 'instance-A', offset: 0 }) } })));
  expect(summaryCalls()).toHaveLength(1);
  // Ant Design spaces out two-character button labels.
  fireEvent.click(screen.getByRole('button', { name: /^刷\s*新$/ }));
  await waitFor(() => expect(summaryCalls()).toHaveLength(2));
  expect(summaryCalls()[1][1].params.query).toEqual({ approval_type: 'CORPORATE_PAYMENT' });
});

it('says which totals are withheld', async () => {
  serve({ ...totals, unpaid_amount: null, unpaid_count: null });
  open('/finance/approvals/loan-request');
  await waitFor(() => expect(screen.getByLabelText('待放款金额').textContent).toBe('无权限'));
  expect(screen.getByLabelText('待放款审批数量').textContent).toBe('无权限');
  expect(screen.getByLabelText('已放款金额')).toHaveTextContent('880.00元');
});

it('shows rejected totals as not loaded without denying the ledger', async () => {
  serve(new Response(null, { status: 403 }));
  open('/finance/approvals/project-payment');
  await waitFor(() => expect(screen.getByLabelText('待付金额').textContent).toBe('未能加载'));
  expect(screen.getByLabelText('待付款审批数量').textContent).toBe('未能加载');
  expect(screen.getByLabelText('已付金额').textContent).toBe('未能加载');
  expect(await screen.findByText('暂无项目付款审批记录')).toBeVisible();
});

it('reads the totals of every type when the type cannot be read', async () => {
  open('/finance/approvals', { ...fullFinanceAccess('finance_approval'), approval_type: hidden });
  await waitFor(() => expect(screen.getByLabelText('待付金额')).toHaveTextContent('1,200.50元'));
  expect(screen.getByLabelText('待付款审批数量')).toHaveTextContent('3单');
  expect(screen.getByLabelText('已付金额')).toHaveTextContent('880.00元');
  expect(summaryCalls()).toEqual([[SUMMARY, { params: { query: {} }, signal: expect.any(AbortSignal) }]]);
});
