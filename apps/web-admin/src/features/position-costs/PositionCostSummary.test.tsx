import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { legacyCapabilities } from '../../test/fixtures';
import PositionCostsPage from './PositionCostsPage';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: vi.fn() } }));

it('shows only current grade rates for a summary reader', async () => {
  get.mockResolvedValue({
    data: {
      month: '2026-12',
      can_edit_rates: false,
      can_edit_standards: false,
      can_publish_reevaluation: false,
      can_retry_recalculation: false,
      items: [
        {
          label: 'L1',
          display_name: '初级',
          is_grade_band: true,
          salary_lower: 5001,
          salary_upper: 6000,
          median_value: '5550.00',
          median_unit: 'MONTHLY',
          daily_rate: '100.00',
          hourly_rate: '12.50',
          positioning: '',
          persona: '',
          standard_effective_month: '2026-12',
          rate_effective_month: '2026-12',
          standard_version: 'a',
          rate_version: 'a',
        },
        {
          label: 'L2',
          display_name: '中级',
          is_grade_band: true,
          salary_lower: 6001,
          salary_upper: 7200,
          median_value: '6650.00',
          median_unit: 'MONTHLY',
          daily_rate: '120.00',
          hourly_rate: '15.00',
          positioning: '',
          persona: '',
          standard_effective_month: '2026-12',
          rate_effective_month: '2026-12',
          standard_version: 'b',
          rate_version: 'b',
        },
      ],
    },
    response: new Response(),
  });
  render(
    <AppProviders>
      <PositionCostsPage capabilities={{ ...legacyCapabilities, position_costs: { view_current_position_cost_summary: true } }} />
    </AppProviders>,
  );
  expect(await screen.findByText('L1')).toBeVisible();
  expect(screen.getByText('L2')).toBeVisible();
  expect(screen.getByRole('region', { name: '岗位成本' })).toHaveAttribute('tabindex', '-1');
  expect(screen.getByRole('columnheader', { name: '成本级别' }).closest('.erp-scroll-list-table')).toBeInTheDocument();
  expect(screen.queryByLabelText('适用月份')).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(
    '/api/v1/payroll/cost-grade-center/standards',
    expect.objectContaining({ params: { query: {} } }),
  );
  expect(screen.queryByRole('button', { name: /改价|历史|维护|导入/ })).not.toBeInTheDocument();
});
