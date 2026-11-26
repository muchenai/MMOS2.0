import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { CostCompositionChart } from './CostCompositionChart';
import { costComposition } from './costComposition';
import type { Schema } from './api';

const metric = (value: string | null): Schema['ProjectCostMetric'] => ({ value, complete: true, permitted: true, confirmed: true, issues: [] });
const components = { internal_cost: metric('200'), external_cost: metric('300'), subsidy: metric('70'), extra_cost: metric('30'), external_trial_cost: metric('50') };

it('calculates four additive shares without counting the included trial amount twice', () => {
  const slices = costComposition(metric('600'), components);
  expect(slices.map(slice => slice.key)).toEqual(['internal_cost', 'external_cost', 'subsidy', 'extra_cost']);
  expect(slices.find(slice => slice.key === 'external_cost')?.percentage).toBe(50);
  expect(slices.reduce((sum, slice) => sum + slice.value, 0)).toBe(600);
});

it.each([
  metric(null), metric('-1'), metric('oops'), metric('600.123'), metric('600e0'), metric('99999999999999999'),
  { ...metric('600'), complete: false }, { ...metric('600'), permitted: false },
  metric('0'), metric('601'), undefined,
])('omits shares when the total is unavailable or cannot be reconciled', total => {
  expect(costComposition(total, components)).toEqual([]);
});

it.each([
  undefined, metric(null), metric('-1'), metric(''), metric('Infinity'),
  { ...metric('200'), complete: false }, { ...metric('200'), permitted: false },
])('omits shares when any additive component is unavailable', internal_cost => {
  expect(costComposition(metric('600'), { ...components, internal_cost })).toEqual([]);
});

it('keeps category colors stable for a zero amount and exposes a textual chart summary', () => {
  const slices = costComposition(metric('570'), { ...components, extra_cost: metric('0') });
  expect(slices[3]).toMatchObject({ value: 0, percentage: 0, color: '#D59A32' });
  render(<CostCompositionChart slices={slices} />);
  expect(screen.getByRole('img', { name: /外部成本 300.00 元，占 52.6%/ })).toBeVisible();
});

it('renders no chart for untrustworthy shares', () => {
  render(<CostCompositionChart slices={[]} />);
  expect(screen.queryByRole('img')).not.toBeInTheDocument();
});
