import { ConfigProvider } from 'antd';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ExpenseLoanOffsets } from './ExpenseLoanOffsets';
import { ApiError } from '../projects/api';
const api = vi.hoisted(() => ({ detail: vi.fn(), candidates: vi.fn(), create: vi.fn(), reverse: vi.fn() }));
vi.mock('./offsetApi', () => ({ expenseLoanOffsetApi: api }));
const initial = { expense_id: 7, approved_amount: '100.00', paid_amount: '10.00', offset_amount: '0.00', unsettled_amount: '90.00', currency: 'CNY', can_create: true, can_reverse: true, blocked_reason: '', items: [] };
const candidates = { total: 2, items: [
  { loan_allocation_id: 'a', loan_approval_id: 1, label: '借款甲', disbursed_amount: '50.00', repaid_amount: '10.00', offset_amount: '0.00', outstanding_amount: '40.00', currency: 'CNY' },
  { loan_allocation_id: 'b', loan_approval_id: 2, label: '借款乙', disbursed_amount: '70.00', repaid_amount: '0.00', offset_amount: '0.00', outstanding_amount: '70.00', currency: 'CNY' },
] };
const reload = vi.fn();
const deny = vi.fn();
beforeEach(() => { vi.clearAllMocks(); api.detail.mockResolvedValue(initial); api.candidates.mockResolvedValue(candidates); api.create.mockResolvedValue(initial); api.reverse.mockResolvedValue(initial); });
function page() { render(<ConfigProvider theme={{ token: { motion: false } }}><ExpenseLoanOffsets expenseId={7} onChanged={reload} deny={deny} /></ConfigProvider>); }
async function open() { page(); fireEvent.click(await screen.findByRole('button', { name: '抵扣借款' })); await screen.findByText('借款甲'); }
it('hides actions when readonly', async () => { api.detail.mockResolvedValue({ ...initial, can_create: false, can_reverse: false }); page(); await screen.findByText('待结算'); expect(screen.queryByRole('button', { name: '抵扣借款' })).not.toBeInTheDocument(); });
it('submits multiple allocations once and reloads without creating cash', async () => {
  let finish!: (value: typeof initial) => void;
  api.create.mockReturnValue(new Promise(resolve => { finish = resolve; }));
  await open();
  fireEvent.change(screen.getByRole('textbox', { name: '借款甲抵扣金额' }), { target: { value: '30.00' } });
  fireEvent.change(screen.getByRole('textbox', { name: '借款乙抵扣金额' }), { target: { value: '40.00' } });
  const confirm = screen.getByRole('button', { name: '确认抵扣' }); fireEvent.click(confirm); fireEvent.click(confirm);
  await waitFor(() => expect(api.create).toHaveBeenCalledTimes(1));
  expect(api.create).toHaveBeenCalledWith(7, { idempotency_key: expect.any(String), lines: [{ loan_allocation_id: 'a', amount: '30.00' }, { loan_allocation_id: 'b', amount: '40.00' }] });
  finish(initial); await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
});
it('blocks allocation and expense caps and decimal fractions', async () => {
  await open(); const a = screen.getByRole('textbox', { name: '借款甲抵扣金额' }); const b = screen.getByRole('textbox', { name: '借款乙抵扣金额' });
  for (const [av, bv] of [['41', '0'], ['40', '60'], ['0.001', '0']]) {
    fireEvent.change(a, { target: { value: av } }); fireEvent.change(b, { target: { value: bv } });
    expect(screen.getByRole('button', { name: '确认抵扣' })).toBeDisabled();
  }
  expect(api.create).not.toHaveBeenCalled();
});
it('shows server conflict and keeps entered values for correction', async () => {
  api.create.mockRejectedValue(new ApiError(409, '额度已变化'));
  await open(); fireEvent.change(screen.getByRole('textbox', { name: '借款甲抵扣金额' }), { target: { value: '20.00' } });
  fireEvent.click(screen.getByRole('button', { name: '确认抵扣' }));
  await waitFor(() => expect(screen.getByText('额度已变化')).toBeVisible()); expect(reload).not.toHaveBeenCalled();
  const firstKey = api.create.mock.calls[0][1].idempotency_key;
  fireEvent.click(screen.getByRole('button', { name: '确认抵扣' }));
  await waitFor(() => expect(api.create).toHaveBeenCalledTimes(2));
  expect(api.create.mock.calls[1][1].idempotency_key).toBe(firstKey);
  await screen.findByText('额度已变化');
  fireEvent.change(screen.getByRole('textbox', { name: '借款甲抵扣金额' }), { target: { value: '10.00' } });
  fireEvent.click(screen.getByRole('button', { name: '确认抵扣' }));
  await waitFor(() => expect(api.create).toHaveBeenCalledTimes(3));
  expect(api.create.mock.calls[2][1].idempotency_key).not.toBe(firstKey);
});
it('clears sensitive content after permission denial', async () => {
  api.create.mockRejectedValue(new ApiError(403, '无权限'));
  await open(); fireEvent.change(screen.getByRole('textbox', { name: '借款甲抵扣金额' }), { target: { value: '20.00' } }); fireEvent.click(screen.getByRole('button', { name: '确认抵扣' }));
  await waitFor(() => expect(deny).toHaveBeenCalled()); expect(screen.queryByText('借款甲')).not.toBeInTheDocument();
});
it('requires reversal reason and reloads restored capacity', async () => {
  api.detail.mockResolvedValue({ ...initial, offset_amount: '20.00', unsettled_amount: '70.00', items: [{ id: 21, loan_allocation_id: 'a', loan_approval_id: 1, amount: '20.00', created_at: '2026-11-17T01:00:00Z', reversed_at: null, reversal_reason: '' }] });
  page(); fireEvent.click(await screen.findByRole('button', { name: /撤\s*销/ }));
  expect(screen.getByRole('button', { name: '确认撤销' })).toBeDisabled();
  fireEvent.change(screen.getByRole('textbox', { name: '撤销原因' }), { target: { value: '分配错误' } }); fireEvent.click(screen.getByRole('button', { name: '确认撤销' }));
  await waitFor(() => expect(api.reverse).toHaveBeenCalledWith(7, 21, { idempotency_key: expect.any(String), reason: '分配错误' }));
  await waitFor(() => expect(reload).toHaveBeenCalled());
});




it('closes the allocation dialog when candidate access is revoked', async () => {
  api.candidates.mockRejectedValue(new ApiError(403, '无权限'));
  page(); fireEvent.click(await screen.findByRole('button', { name: '抵扣借款' }));
  await waitFor(() => expect(deny).toHaveBeenCalled());
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(api.create).not.toHaveBeenCalled();
});

it('ignores numeric zero variants like 0.0 and shows over-limit excess without a negative remaining balance', async () => {
  await open();
  const a = screen.getByRole('textbox', { name: '借款甲抵扣金额' });
  const b = screen.getByRole('textbox', { name: '借款乙抵扣金额' });
  fireEvent.change(a, { target: { value: '0.0' } });
  fireEvent.change(b, { target: { value: '30' } });
  expect(screen.getByRole('button', { name: '确认抵扣' })).toBeEnabled();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();

  fireEvent.change(a, { target: { value: '40' } });
  fireEvent.change(b, { target: { value: '60' } });
  expect(screen.getByRole('button', { name: '确认抵扣' })).toBeDisabled();
  expect(screen.getByText('0.00 元（已超出 10.00 元）')).toBeInTheDocument();
  expect(screen.getByText(/本次抵扣合计已超出待结算金额 10\.00 元/)).toBeInTheDocument();
});
