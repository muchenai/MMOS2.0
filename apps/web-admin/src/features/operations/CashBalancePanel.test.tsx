import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { CashBalancePanel } from './CashBalancePanel';
const { historyBalance } = vi.hoisted(() => ({ historyBalance: vi.fn() }));
vi.mock('./cashBalanceApi', () => ({ cashBalanceApi: { historyBalance } }));
beforeEach(() => { vi.resetAllMocks(); historyBalance.mockResolvedValue({ opening_date: '2026-01-01', opening_amount: '100.00', current_balance: '120.00', can_confirm_opening: true, can_correct_opening: true, can_reconcile_balance: true, field_access: fullFinanceAccess('cash_balance') }); });
it('does not read historical company balances without permission', () => { render(<AppProviders><CashBalancePanel /></AppProviders>); expect(historyBalance).not.toHaveBeenCalled(); });
it('keeps old company evidence read-only even when an old response offers writes', async () => {
  render(<AppProviders><CashBalancePanel enabled /></AppProviders>);
  expect(await screen.findByText('120.00')).toBeVisible();
  expect(screen.queryByRole('button', { name: /确认期初|更正期初|核对余额/ })).not.toBeInTheDocument();
  expect(historyBalance).toHaveBeenCalledOnce();
});
it('does not turn unknown into zero', async () => { historyBalance.mockResolvedValue({ current_balance: null, opening_date: null, opening_amount: null, field_access: fullFinanceAccess('cash_balance') }); render(<AppProviders><CashBalancePanel enabled /></AppProviders>); await waitFor(() => expect(screen.getAllByText('待核对')).toHaveLength(3)); expect(screen.queryByText('0.00')).not.toBeInTheDocument(); });
