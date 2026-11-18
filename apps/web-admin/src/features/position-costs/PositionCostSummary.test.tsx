import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { legacyCapabilities } from '../../test/fixtures';
import { withFinanceFields } from '../../test/financeFixtures';
import PositionCostsPage from './PositionCostsPage';
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: vi.fn() } }));
it('loads only the four-field current summary for a summary-only reader', async () => {
  get.mockResolvedValue({ data: withFinanceFields({ items: [{ position_name: '同名岗位', month: '2026-11', daily_cost: '0.00', hourly_cost: '0.000000' }, { position_name: '同名岗位', month: '2026-11', daily_cost: '12.00', hourly_cost: '1.500000' }], total: 2, offset: 0, limit: 20 }, "position_cost"), response: new Response() });
  render(<AppProviders><PositionCostsPage capabilities={{ ...legacyCapabilities, position_costs: { view_current_position_cost_summary: true } }} /></AppProviders>);
  expect(await screen.findAllByText('同名岗位')).toHaveLength(2);
  expect(screen.getByRole('columnheader', { name: '岗位名称' }).closest('.ant-table-sticky-holder')).toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
  expect(get.mock.calls[0][0]).toBe('/api/v1/payroll/position-costs/summary/current');
  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /维护|导入/ })).not.toBeInTheDocument();
});
