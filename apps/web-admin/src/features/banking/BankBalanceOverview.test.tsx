import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { CashOverview } from '../operations/CashOverview';
import { BankAccountBalancePanel } from './BankAccountBalancePanel';
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
it('loads the finance overview and bank balances without an initial date range', async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith('/cash-overview')
    ? { income: '1.00', expense: '0.00', net: '1.00', count: 1, trend: [], composition: [], payers: [], exclusions: [], field_access: fullFinanceAccess('cash_overview') }
    : { items: [], field_access: fullFinanceAccess('bank') }, response: new Response() }));
  render(<CashOverview canViewBankAccounts canViewBalance={false} cashAccess={fullFinanceAccess('cash')} overviewAccess={fullFinanceAccess('cash_overview')} canManage={false} navigate={vi.fn()} />);
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/cash-overview', expect.objectContaining({ params: { query: { grain: 'day' } } })));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-balances', expect.objectContaining({ params: { query: { date_from: undefined, date_to: undefined } } })));
});

it('shows account balances at the bottom of the finance overview and drills to the selected account', async () => {
  const navigate = vi.fn();
  get.mockImplementation(async (path: string) => ({ data: path.endsWith('/bank-balances') ? { items: [{ id: 1, version: 1, opening_version: 1, bank_name: '合成银行', name: '基本户', status: 'ACTIVE', opening_date: '2026-11-01', opening_amount: '0.00', current_balance: '25.00', period_opening: '0.00', period_income: '30.00', period_expense: '5.00', period_closing: '25.00', actual_balance: '25.00', difference: '0.00', as_of_date: '2026-11-11', is_stale: true, latest_reconciled_at: '2026-11-12T09:00:00+08:00', field_access: fullFinanceAccess('bank') }], total_balance: '25.00', account_mode_active: true, version: 1, field_access: fullFinanceAccess('bank') } : { field_access: {}, count: 0, trend: [], composition: [], payers: [], exclusions: [] }, response: new Response() }));
  render(<CashOverview canViewBankAccounts canViewBalance={false} cashAccess={fullFinanceAccess('cash')} overviewAccess={fullFinanceAccess('cash_overview')} canManage={false} navigate={navigate} />);
  const region = await screen.findByRole('region', { name: '银行账户余额' });
  expect(screen.getByRole('region', { name: '财务概览' }).lastElementChild).toBe(region);
  expect(await within(region).findByText('基本户')).toBeInTheDocument();
  expect(within(region).getByRole('columnheader', { name: '本期流入' })).toBeInTheDocument();
  expect(within(region).getByRole('columnheader', { name: '银行余额' })).toBeInTheDocument();
  expect(within(region).getByRole('columnheader', { name: '核对差额' })).toBeInTheDocument();
  expect(within(region).getByRole('columnheader', { name: '核对截止' })).toBeInTheDocument();
  expect(within(region).getByText('2026-11-11')).toBeInTheDocument();
  expect(within(region).getByText('已失效')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('财务开始日期'), { target: { value: '2026-11-01' } });
  fireEvent.keyDown(screen.getByLabelText('财务开始日期'), { key: 'Enter', code: 'Enter' });
  fireEvent.blur(screen.getByLabelText('财务开始日期'));
  fireEvent.change(screen.getByLabelText('财务结束日期'), { target: { value: '2026-11-12' } });
  fireEvent.keyDown(screen.getByLabelText('财务结束日期'), { key: 'Enter', code: 'Enter' });
  fireEvent.blur(screen.getByLabelText('财务结束日期'));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-balances', expect.objectContaining({ params: { query: { date_from: '2026-11-01', date_to: '2026-11-12' } } })));
  fireEvent.click(await screen.findByRole('button', { name: '基本户' }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith('/workbench/cash?bank_account_id=1&from=2026-11-01&to=2026-11-12'));
});

it('keeps unknown account balances distinct from confirmed zero in the overview', async () => {
  const access = fullFinanceAccess('bank');
  get.mockResolvedValue({ data: { account_mode_active: true, items: [
    { id: 1, name: '待开户', readiness: 'OPENING_UNCONFIRMED', period_opening: null, period_income: null, period_expense: null, period_closing: null, actual_balance: null, difference: null, field_access: access },
    { id: 2, name: '零余额户', readiness: 'READY', period_opening: '0.00', period_income: '0.00', period_expense: '0.00', period_closing: '0.00', actual_balance: null, difference: null, field_access: access },
  ], field_access: access }, response: new Response() });
  render(<BankAccountBalancePanel navigate={vi.fn()} />);
  const unknown = await screen.findByRole('row', { name: /待开户/ });
  expect(within(unknown).getAllByText('期初未确认')).toHaveLength(6);
  expect(within(unknown).queryByText('0.00')).not.toBeInTheDocument();
  expect(within(screen.getByRole('row', { name: /零余额户/ })).getAllByText('0.00')).toHaveLength(4);
});
