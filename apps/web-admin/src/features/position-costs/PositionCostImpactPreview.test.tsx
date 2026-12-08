import { fullFinanceAccess } from "../../test/financeFixtures";
import { render, screen, within } from '@testing-library/react';
import { expect, it } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { PositionCostImpactPreview } from './PositionCostImpactPreview';
import type { Schema } from '../projects/api';
import { projectFinancialResponse, type FieldAccessMap } from '../../shared/finance/fieldAccess';

it.each([
  [{ interval_start: { read: 'full', editable: false, exportable: false } }, '2026-12', '2026-01 至 无权限'],
  [{ interval_end: { read: 'full', editable: false, exportable: false } }, '2026-12', '无权限 至 2026-12'],
  [{}, '2026-12', '无权限 至 无权限'],
  [{ interval_start: { read: 'full', editable: false, exportable: false }, interval_end: { read: 'full', editable: false, exportable: false } }, null, '2026-01 至 以后'],
] satisfies [FieldAccessMap, string | null, string][] )('keeps each interval endpoint independent %#', (field_access, end, expected) => {
  const preview: Schema['PositionCostBatchPreviewOut'] = { field_access: {}, commands: [], digest: 'd', groups: [{ field_access: {}, position_id: 1, before: [], after: [], before_version: 'v', error: null, intervals: [{ start: '2026-01', end, field_access }] }] };
  render(<PositionCostImpactPreview preview={projectFinancialResponse('position_cost', preview)} />);
  expect(screen.getByText(`影响区间：${expected}（不含结束日）`)).toBeVisible();
});
it('shows restored missing value and removed versions alongside before values', () => {
  const snapshot = (month: string, daily_cost: string | null, restores_month: string | null = null): Schema['PositionCostSnapshot'] => ({ field_access: fullFinanceAccess("position_cost"), id: 1, month, daily_cost, restores_month, change_kind: restores_month ? 'RESTORE' : 'CREATE', change_reference: null, deleted_at: null, position_name: '岗位', restores_id: null, source_reference: '', version: 1 });
  render(<AppProviders><PositionCostImpactPreview preview={{ field_access: fullFinanceAccess("position_cost"), commands: [], digest: 'd', groups: [{ field_access: fullFinanceAccess("position_cost"), position_id: 1, before: [snapshot('2026-09', '10'), snapshot('2026-10', '0')], after: [snapshot('2026-09', '10'), snapshot('2026-11', null, '2026-09')], before_version: 'v', error: null, intervals: [] }] }} /></AppProviders>);
  expect(within(screen.getByRole('row', { name: /^2026-10/ })).getByText('0')).toBeInTheDocument();
  expect(within(screen.getByRole('row', { name: /^2026-10/ })).getByText(/10.*沿用.*2026-09/)).toBeInTheDocument();
  expect(within(screen.getByRole('row', { name: /^2026-11/ })).getByText('缺失')).toBeInTheDocument();
  expect(screen.getByText('恢复 2026-09 前的标准')).toBeInTheDocument();
});

it('shows the carried cost before an inserted month and a restored next month', () => {
  const snap = (month: string, daily_cost: string, kind = 'CREATE'): Schema['PositionCostSnapshot'] => ({ field_access: fullFinanceAccess("position_cost"), id: 1, month, daily_cost, restores_month: kind === 'RESTORE' ? '2020-09' : null, change_kind: kind, change_reference: null, deleted_at: null, position_name: '工程师', restores_id: null, source_reference: '', version: 1 });
  const command: Schema['PositionCostPreviewCommand'] = { field_access: fullFinanceAccess('position_cost'), position_id: 1, month: '2026-10', operation: 'CREATE', expected_version: 0, daily_cost: '300', mode: 'MONTH_ONLY' };
  render(<AppProviders><PositionCostImpactPreview preview={{ field_access: fullFinanceAccess("position_cost"), commands: [command], digest: 'd', groups: [{ field_access: fullFinanceAccess("position_cost"), position_id: 1, before: [snap('2020-09', '200')], after: [snap('2020-09', '200'), snap('2026-10', '300'), snap('2026-11', '200', 'RESTORE')], before_version: 'v', error: null, intervals: [] }] }} /></AppProviders>);
  const october = screen.getByRole('row', { name: /^2026-10/ });
  expect(within(october).getByText(/200.*沿用.*2020-09/)).toBeInTheDocument();
  expect(within(october).getByText('300')).toBeInTheDocument();
  expect(screen.getByRole('row', { name: /2026-11.*200/ })).toBeInTheDocument();
  expect(screen.queryByRole('row', { name: /^2020-09/ })).not.toBeInTheDocument();
});


it('shows an unchanged next restore as the forward change boundary', () => {
  const snap = (month: string, daily_cost: string, kind = 'CREATE'): Schema['PositionCostSnapshot'] => ({ field_access: fullFinanceAccess("position_cost"), id: 1, month, daily_cost, restores_month: kind === 'RESTORE' ? '2026-09' : null, change_kind: kind, change_reference: null, deleted_at: null, position_name: '工程师', restores_id: null, source_reference: '', version: 1 });
  const command: Schema['PositionCostPreviewCommand'] = { field_access: fullFinanceAccess('position_cost'), position_id: 1, month: '2026-10', operation: 'UPDATE', expected_version: 1, daily_cost: '300', mode: 'FORWARD' };
  render(<AppProviders><PositionCostImpactPreview preview={{ field_access: fullFinanceAccess("position_cost"), commands: [command], digest: 'd', groups: [{ field_access: fullFinanceAccess("position_cost"), position_id: 1, before: [snap('2026-09', '100'), snap('2026-10', '200'), snap('2026-11', '100', 'RESTORE')], after: [snap('2026-09', '100'), snap('2026-10', '300'), snap('2026-11', '100', 'RESTORE')], before_version: 'v', error: null, intervals: [] }] }} /></AppProviders>);
  const november = screen.getByRole('row', { name: /^2026-11/ });
  expect(within(november).getAllByText('100')).toHaveLength(2);
  expect(within(november).getByText('恢复 2026-09 前的标准')).toBeInTheDocument();
  expect(screen.queryByRole('row', { name: /^2026-09/ })).not.toBeInTheDocument();
});

it('renders only the error alert for failed preview groups without misleading diff rows or delete labels', () => {
  const command: Schema['PositionCostPreviewCommand'] = { field_access: fullFinanceAccess('position_cost'), position_id: 1, month: '2026-10', operation: 'CREATE', expected_version: 0, daily_cost: '300', mode: 'FORWARD' };
  render(<AppProviders><PositionCostImpactPreview names={{ 1: '异常岗位' }} preview={{ field_access: fullFinanceAccess('position_cost'), commands: [command], digest: 'd', groups: [{ field_access: fullFinanceAccess('position_cost'), position_id: 1, before: [], after: [], before_version: 'v', error: 'VERSION_CONFLICT', intervals: [] }] }} /></AppProviders>);
  expect(screen.getByText('异常岗位')).toBeVisible();
  expect(screen.queryByText(/影响区间/)).not.toBeInTheDocument();
  expect(screen.queryByRole('table')).not.toBeInTheDocument();
  expect(screen.queryByText('删除')).not.toBeInTheDocument();
});
