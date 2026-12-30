import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { FinanceHomePage } from './FinanceHomePage';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import type { Capabilities } from '../projects/api';
import { fullFinanceAccess } from '../../test/financeFixtures';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
vi.mock('../operations/OperatingChart', () => ({ OperatingChart: ({ title }: { title: string }) => <div>chart:{title}</div> }));
vi.mock('../operations/CashOverview', () => ({ CashOverview: () => <div>cash-overview</div> }));

const base = '/api/v1/annotation-projects';
const BANKS = `${base}/bank-balances`;
const OVERVIEW = `${base}/cash-overview`;
const JOURNAL = `${base}/cash-journal/summary`;
const RECEIVABLES = `${base}/settlement/receivables/summary`;
const INVOICES = `${base}/settlement/invoices/summary`;
const MATTERS = `${base}/finance/invoice-matters`;
const AGING = `${base}/settlement/receivables/aging`;
const TREND = `${base}/settlement/billing-trend`;
const PAYMENTS = '/api/v1/integrations/finance-approvals/summary';
const ALL = ['annotation.view_cash_journal', 'annotation.view_bank_accounts', 'annotation.view_project', 'annotation.view_settlement_invoice', 'annotation.view_settlement_receipt', 'annotation.view_settlement_receivable', 'integration.view_finance_approval'];
const masked = { read: 'masked' as const, editable: false, exportable: false };

const bank = fullFinanceAccess('bank');
const bodies: Record<string, object> = {
  [BANKS]: { account_mode_active: true, total_balance: '1000.00', field_access: bank, items: [
    { id: 1, difference: '5.00', is_stale: true, field_access: bank },
    { id: 2, difference: '0.00', is_stale: false, field_access: bank },
  ] },
  [OVERVIEW]: { field_access: fullFinanceAccess('cash_overview'), income: '300.00', expense: '100.00', net: '200.00', count: 2, trend: [], composition: [], payers: [], exclusions: [] },
  [JOURNAL]: { pending_review_count: 3, unallocated_income_amount: '50.00', unallocated_expense_amount: '0.00' },
  [RECEIVABLES]: { outstanding_amount: '187.00', overdue_amount: '110.00', partial: true, as_of: '2026-11-30' },
  [INVOICES]: { pending_amount: '900.00', partial: false, as_of: '2026-11-30' },
  [MATTERS]: { count: 4, items: [] },
  [AGING]: { partial: false, as_of: '2026-11-30', buckets: [{ key: 'current', amount: '77.00' }, { key: '1_30', amount: '110.00' }] },
  [TREND]: { partial: false, months: [{ month: '2026-11', issued_amount: '10.00', received_amount: null }] },
  [PAYMENTS]: { unpaid_count: 2, unpaid_amount: '88.00' },
};
function serve(overrides: Record<string, object | Response> = {}) {
  const served = { ...bodies, ...overrides };
  get.mockImplementation(async (path: string) => {
    const body = served[path];
    if (body === undefined) throw new Error(`Unexpected HTTP read: ${path}`);
    return body instanceof Response ? { response: body, error: { detail: '失败' } } : { response: new Response(), data: body };
  });
}
function capabilities(codes: string[], finance_fields: Capabilities['finance_fields'] = {}): Capabilities {
  return { ...EMPTY_CAPABILITIES, finance_access: true, operations: Object.fromEntries(codes.map(code => [code, true])), finance_fields };
}
const fullFields = () => ({ cash: fullFinanceAccess('cash'), cash_overview: fullFinanceAccess('cash_overview'), invoice: fullFinanceAccess('invoice'), receivable: fullFinanceAccess('receivable') });
const requested = (path: string) => get.mock.calls.filter(([called]) => called === path).length;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date('2026-11-30T04:00:00Z'));
  get.mockReset();
  serve();
});
afterEach(() => vi.useRealTimers());

it('summarises every ledger the account can read and opens the matching lists', async () => {
  serve({ [BANKS]: { ...bodies[BANKS], total_balance: '50000017153.99' } });
  const navigate = vi.fn();
  render(<FinanceHomePage capabilities={capabilities(ALL, fullFields())} navigate={navigate} />);
  const figuresRegion = screen.getByRole('region', { name: '资金与应收' });
  const figures = within(figuresRegion);
  expect(figuresRegion).toHaveClass('finance-home-figures');
  expect(screen.getByRole('region', { name: '待我处理' })).not.toHaveClass('finance-home-figures');
  fireEvent.click(await figures.findByRole('button', { name: '账户总余额 50,000,017,153.99元' }));
  expect(navigate).toHaveBeenLastCalledWith('/finance/banking');
  fireEvent.click(await figures.findByRole('button', { name: '本月净收支 200.00元' }));
  expect(navigate).toHaveBeenLastCalledWith('/workbench/cash?from=2026-11-01&to=2026-11-30');
  expect(get).toHaveBeenCalledWith(OVERVIEW, expect.objectContaining({ params: { query: { date_from: '2026-11-01', date_to: '2026-11-30', grain: 'day' } } }));
  expect(figures.getByText('收入 300.00 元 / 支出 100.00 元')).toBeVisible();
  fireEvent.click(await figures.findByRole('button', { name: '应收待收 187.00元' }));
  expect(navigate).toHaveBeenLastCalledWith('/receipts?receipt_tab=receivables&receivable_scope=outstanding');
  expect(figures.getByText('其中逾期 110.00 元 · 仅含可查看金额的项目')).toHaveClass('commercial-stat-hint-warning');
  fireEvent.click(await figures.findByRole('button', { name: '待开票金额 900.00元' }));
  expect(navigate).toHaveBeenLastCalledWith('/invoices?invoice_tab=matters&matter_status=PENDING');

  const todos = within(screen.getByRole('region', { name: '待我处理' }));
  expect(await todos.findByRole('button', { name: '待开票申请 4项' })).toBeVisible();
  fireEvent.click(await todos.findByRole('button', { name: '待核对流水 3笔' }));
  expect(navigate).toHaveBeenLastCalledWith('/workbench/cash?state=PENDING_REVIEW');
  fireEvent.click(await todos.findByRole('button', { name: '未关联收入 50.00元' }));
  expect(navigate).toHaveBeenLastCalledWith('/workbench/cash?direction=income&unallocated_only=1');
  fireEvent.click(await todos.findByRole('button', { name: '未关联支出 0.00元' }));
  expect(navigate).toHaveBeenLastCalledWith('/workbench/cash?direction=expense&unallocated_only=1');
  // Only the account whose latest balance check left a difference counts, flagged when it went stale.
  fireEvent.click(await todos.findByRole('button', { name: '余额有差额的账户 1个' }));
  expect(navigate).toHaveBeenLastCalledWith('/finance/banking');
  expect(todos.getByText('其中 1 个核对后有新流水或变更')).toBeVisible();
  fireEvent.click(await todos.findByRole('button', { name: '待付款审批 2单' }));
  expect(navigate).toHaveBeenLastCalledWith('/finance/approvals');
  expect(todos.getByText('待付 88.00 元')).toBeVisible();

  expect(await screen.findByText('chart:应收账龄')).toBeVisible();
  expect(await screen.findByText('chart:开票与回款月度对比')).toBeVisible();
  expect(screen.getByText('cash-overview')).toBeVisible();
});

it('hides other ledgers, shows withheld figures as 无权限 and never requests hidden sources', async () => {
  serve({ [INVOICES]: { pending_amount: null, partial: false, as_of: '2026-11-30' } });
  render(<FinanceHomePage capabilities={capabilities(['annotation.view_project', 'annotation.view_settlement_invoice'], { invoice: { ...fullFinanceAccess('invoice'), status: masked } })} navigate={vi.fn()} />);
  const figures = within(screen.getByRole('region', { name: '资金与应收' }));
  await waitFor(() => expect(figures.getByLabelText('待开票金额')).toHaveTextContent('无权限'));
  // Masked statuses cannot filter the matters list, so neither the figure nor a matters to-do opens it.
  expect(figures.queryByRole('button')).not.toBeInTheDocument();
  expect(screen.queryByRole('region', { name: '待我处理' })).not.toBeInTheDocument();
  for (const label of ['账户总余额', '本月净收支', '应收待收']) expect(screen.queryByText(label)).not.toBeInTheDocument();
  expect(screen.queryByRole('region', { name: '应收账龄' })).not.toBeInTheDocument();
  expect(await screen.findByText('chart:开票与回款月度对比')).toBeVisible();
  expect(screen.queryByText('cash-overview')).not.toBeInTheDocument();
  for (const path of [BANKS, OVERVIEW, JOURNAL, RECEIVABLES, MATTERS, AGING, PAYMENTS]) expect(requested(path)).toBe(0);
});

it('marks failed sources as 未能加载 without blocking the others', async () => {
  serve({ [BANKS]: new Response(null, { status: 500 }), [JOURNAL]: new Response(null, { status: 403 }), [TREND]: new Response(null, { status: 500 }) });
  render(<FinanceHomePage capabilities={capabilities(['annotation.view_cash_journal', 'annotation.view_bank_accounts', 'annotation.view_project', 'annotation.view_settlement_receipt'], fullFields())} navigate={vi.fn()} />);
  const figures = within(screen.getByRole('region', { name: '资金与应收' }));
  expect(await figures.findByRole('button', { name: '账户总余额 未能加载' })).toBeVisible();
  expect(await figures.findByRole('button', { name: '本月净收支 200.00元' })).toBeVisible();
  const todos = within(screen.getByRole('region', { name: '待我处理' }));
  await waitFor(() => expect(todos.getByLabelText('待核对流水数量')).toHaveTextContent('未能加载'));
  expect(todos.queryByRole('button', { name: /^待核对流水/ })).not.toBeInTheDocument();
  expect(todos.getByLabelText('未关联支出')).toHaveTextContent('未能加载');
  expect(todos.getByRole('button', { name: '余额有差额的账户 未能加载' })).toBeVisible();
  expect(await screen.findByText('开票与回款对比未能加载')).toBeVisible();
  expect(screen.getByText('部分财务汇总卡片未能加载')).toBeVisible();
  const bankCallsBefore = requested(BANKS);
  const journalCallsBefore = requested(JOURNAL);
  fireEvent.click(screen.getByRole('button', { name: '重试失败项' }));
  await waitFor(() => {
    expect(requested(BANKS)).toBe(bankCallsBefore + 1);
    expect(requested(JOURNAL)).toBe(journalCallsBefore + 1);
  });
});

it('shows the month figure as 无权限 when journal dates cannot filter the overview', async () => {
  render(<FinanceHomePage capabilities={capabilities(['annotation.view_cash_journal'], { cash: { ...fullFinanceAccess('cash'), business_date: masked }, cash_overview: fullFinanceAccess('cash_overview') })} navigate={vi.fn()} />);
  expect(await screen.findByRole('button', { name: '本月净收支 无权限' })).toBeVisible();
  expect(requested(OVERVIEW)).toBe(0);
  expect(await screen.findByRole('button', { name: '待核对流水 3笔' })).toBeVisible();
});

it('opens the all-type payment view for accounts that browse approvals by type', async () => {
  const navigate = vi.fn();
  render(<FinanceHomePage capabilities={capabilities(['integration.view_finance_approval'], { finance_approval: fullFinanceAccess('finance_approval') })} navigate={navigate} />);
  const todos = within(screen.getByRole('region', { name: '待我处理' }));
  fireEvent.click(await todos.findByRole('button', { name: '待付款审批 2单' }));
  expect(navigate).toHaveBeenLastCalledWith('/finance/approvals?scope=all');
  expect(todos.getByText('待付 88.00 元 · 各审批类型合计')).toBeVisible();
  expect(screen.queryByRole('region', { name: '资金与应收' })).not.toBeInTheDocument();
});

it('explains an empty home and, as a workbench tab, carries no title bar or refresh button', async () => {
  const { unmount } = render(<FinanceHomePage capabilities={capabilities([])} navigate={vi.fn()} />);
  expect(screen.getByText('当前账号暂无可显示的财务汇总')).toBeVisible();
  expect(get).not.toHaveBeenCalled();
  unmount();

  render(<FinanceHomePage capabilities={capabilities(['annotation.view_bank_accounts'])} navigate={vi.fn()} />);
  const home = screen.getByRole('region', { name: '财务首页' });
  expect(await within(home).findByRole('button', { name: '账户总余额 1,000.00元' })).toBeVisible();
  expect(requested(BANKS)).toBe(1);
  // The workbench tab label names the page; only the bank ledger's balance and to-do cards remain clickable.
  expect(within(home).queryByRole('heading', { name: '财务首页' })).not.toBeInTheDocument();
  expect(within(home).queryByRole('button', { name: /^刷\s*新$/ })).not.toBeInTheDocument();
  expect(within(home).getAllByRole('button').map(button => button.textContent)).toEqual([expect.stringContaining('账户总余额'), expect.stringContaining('余额有差额的账户')]);
});
