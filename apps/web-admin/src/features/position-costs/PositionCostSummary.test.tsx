import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { legacyCapabilities } from '../../test/fixtures';
import PositionCostsPage from './PositionCostsPage';
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: vi.fn() } }));
it('shows only current grade rates for a summary reader', async () => {
  get.mockResolvedValue({ data: { month: '2026-12', can_edit: false, items: [
    { label: 'L1', effective_month: '2026-12', daily_rate: '100.00', hourly_rate: '12.50', version: 'a' },
    { label: 'L2', effective_month: '2026-12', daily_rate: '120.00', hourly_rate: '15.00', version: 'b' },
  ] }, response: new Response() });
  render(<AppProviders><PositionCostsPage capabilities={{ ...legacyCapabilities, position_costs: { view_current_position_cost_summary: true } }} /></AppProviders>);
  expect(await screen.findByText('L1')).toBeVisible();
  expect(screen.getByText('L2')).toBeVisible();
  expect(screen.getByRole('region', { name: '成本级别' })).toHaveAttribute('tabindex', '-1');
  expect(screen.getByRole('columnheader', { name: '成本级别' }).closest('.erp-scroll-list-table')).toBeInTheDocument();
  expect(screen.queryByLabelText('适用月份')).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith('/api/v1/payroll/cost-grade-rates',
    expect.objectContaining({ params: { query: { month: undefined } } }));
  expect(screen.queryByRole('button', { name: /改价|历史|维护|导入/ })).not.toBeInTheDocument();
});
