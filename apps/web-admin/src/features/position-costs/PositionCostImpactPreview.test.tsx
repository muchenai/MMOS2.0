import { render, screen, within } from '@testing-library/react';
import { expect, it } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { PositionCostImpactPreview } from './PositionCostImpactPreview';
import type { Schema } from '../projects/api';
it('shows restored missing value and removed versions alongside before values', () => {
  const snapshot = (month: string, daily_cost: string | null, restores_month: string | null = null): Schema['PositionCostSnapshot'] => ({ id: 1, month, daily_cost, restores_month, change_kind: restores_month ? 'RESTORE' : 'CREATE', change_reference: null, deleted_at: null, position_name: '岗位', restores_id: null, source_reference: '', version: 1 });
  render(<AppProviders><PositionCostImpactPreview preview={{ commands: [], digest: 'd', groups: [{ position_id: 1, before: [snapshot('2026-09', '10'), snapshot('2026-10', '0')], after: [snapshot('2026-09', '10'), snapshot('2026-11', null, '2026-09')], before_version: 'v', error: null, intervals: [] }] }} /></AppProviders>);
  expect(within(screen.getByRole('row', { name: /^2026-10/ })).getByText('0')).toBeInTheDocument();
  expect(within(screen.getByRole('row', { name: /^2026-10/ })).getByText(/10.*沿用.*2026-09/)).toBeInTheDocument();
  expect(within(screen.getByRole('row', { name: /^2026-11/ })).getByText('缺失')).toBeInTheDocument();
  expect(screen.getByText('恢复 2026-09 前的标准')).toBeInTheDocument();
});

it('shows the carried cost before an inserted month and a restored next month', () => {
  const snap = (month: string, daily_cost: string, kind = 'CREATE'): Schema['PositionCostSnapshot'] => ({ id: 1, month, daily_cost, restores_month: kind === 'RESTORE' ? '2020-09' : null, change_kind: kind, change_reference: null, deleted_at: null, position_name: '工程师', restores_id: null, source_reference: '', version: 1 });
  const command: Schema['PositionCostEnvelopeCommand'] = { position_id: 1, month: '2026-10', operation: 'CREATE', expected_version: 0, daily_cost: '300', mode: 'MONTH_ONLY' };
  render(<AppProviders><PositionCostImpactPreview preview={{ commands: [command], digest: 'd', groups: [{ position_id: 1, before: [snap('2020-09', '200')], after: [snap('2020-09', '200'), snap('2026-10', '300'), snap('2026-11', '200', 'RESTORE')], before_version: 'v', error: null, intervals: [] }] }} /></AppProviders>);
  const october = screen.getByRole('row', { name: /^2026-10/ });
  expect(within(october).getByText(/200.*沿用.*2020-09/)).toBeInTheDocument();
  expect(within(october).getByText('300')).toBeInTheDocument();
  expect(screen.getByRole('row', { name: /2026-11.*200/ })).toBeInTheDocument();
  expect(screen.queryByRole('row', { name: /^2020-09/ })).not.toBeInTheDocument();
});


it('shows an unchanged next restore as the forward change boundary', () => {
  const snap = (month: string, daily_cost: string, kind = 'CREATE'): Schema['PositionCostSnapshot'] => ({ id: 1, month, daily_cost, restores_month: kind === 'RESTORE' ? '2026-09' : null, change_kind: kind, change_reference: null, deleted_at: null, position_name: '工程师', restores_id: null, source_reference: '', version: 1 });
  const command: Schema['PositionCostEnvelopeCommand'] = { position_id: 1, month: '2026-10', operation: 'UPDATE', expected_version: 1, daily_cost: '300', mode: 'FORWARD' };
  render(<AppProviders><PositionCostImpactPreview preview={{ commands: [command], digest: 'd', groups: [{ position_id: 1, before: [snap('2026-09', '100'), snap('2026-10', '200'), snap('2026-11', '100', 'RESTORE')], after: [snap('2026-09', '100'), snap('2026-10', '300'), snap('2026-11', '100', 'RESTORE')], before_version: 'v', error: null, intervals: [] }] }} /></AppProviders>);
  const november = screen.getByRole('row', { name: /^2026-11/ });
  expect(within(november).getAllByText('100')).toHaveLength(2);
  expect(within(november).getByText('恢复 2026-09 前的标准')).toBeInTheDocument();
  expect(screen.queryByRole('row', { name: /^2026-09/ })).not.toBeInTheDocument();
});
