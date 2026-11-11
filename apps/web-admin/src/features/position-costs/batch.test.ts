import { fullFinanceAccess } from "../../test/financeFixtures";
import { expect, it, vi } from 'vitest';
import type { Schema } from '../projects/api';
import { deletionCommand, failedCommands, loadExplicitMonths, makeCommands, quarterMonths } from './batch';
it('expands a quarter into three months and distinguishes existing rows from carried values', () => {
  expect(quarterMonths('2026-10')).toEqual(['2026-10', '2026-11', '2026-12']);
  expect(makeCommands(3, ['2026-10', '2026-11', '2026-12'], '0.00', 'MONTH_ONLY', 'update', [{ effective_month: '2026-10', version: 2 }, { effective_month: '2026-09', version: 7 }])).toEqual([
    { position_id: 3, month: '2026-10', operation: 'UPDATE', expected_version: 2, daily_cost: '0.00', mode: 'MONTH_ONLY' },
    { position_id: 3, month: '2026-11', operation: 'CREATE', expected_version: 0, daily_cost: '0.00', mode: 'MONTH_ONLY' },
    { position_id: 3, month: '2026-12', operation: 'CREATE', expected_version: 0, daily_cost: '0.00', mode: 'MONTH_ONLY' },
  ]);
});
it('skips existing explicit rows only when requested', () => {
  expect(makeCommands(3, ['2026-10'], '9', 'FORWARD', 'skip', [{ effective_month: '2026-10', version: 1 }])).toEqual([]);
});
it('only deletes a stored version in the selected month', () => {
  expect(deletionCommand({ position_id: 3, effective_month: '2026-09', version: 4, is_carried: true }, '2026-10')).toBeUndefined();
  expect(deletionCommand({ position_id: 3, effective_month: '2026-10', version: 4, is_carried: false }, '2026-10')).toEqual({ position_id: 3, month: '2026-10', operation: 'DELETE', expected_version: 4 });
});
it('retries only the failed position groups from a mixed result', () => {
  const commands = [
    { position_id: 1, month: '2026-10', operation: 'CREATE' as const, expected_version: 0 },
    { position_id: 2, month: '2026-10', operation: 'CREATE' as const, expected_version: 0 },
  ];
  expect(failedCommands(commands, [{ position_id: 1, status: 'APPLIED' }, { position_id: 2, status: 'FAILED' }])).toEqual([commands[1]]);
});

it('loads only selected months and honors paginated totals', async () => {
  const load = vi.fn(async (query: Schema['PositionCostQuery']) => ({ field_access: fullFinanceAccess("position_cost"), items: [{ position_id: 1, effective_month: query.month, version: query.offset + 1 }] as Schema['PositionCostRow'][], total: 2, offset: query.offset, limit: 100, mode: 'history', month: query.month ?? null }));
  const rows = await loadExplicitMonths(['2026-10', '2026-11'], load, new AbortController().signal);
  expect(rows).toHaveLength(4);
  expect(load.mock.calls.map(([query]) => [query.month, query.offset])).toEqual([['2026-10', 0], ['2026-10', 1], ['2026-11', 0], ['2026-11', 1]]);
});
it('stops context pagination when an in-flight request is aborted', async () => {
  const controller = new AbortController();
  let resolve!: (page: Schema['PositionCostPage']) => void;
  const load = vi.fn(() => new Promise<Schema['PositionCostPage']>(done => { resolve = done; }));
  const pending = loadExplicitMonths(['2026-10', '2026-11'], load, controller.signal);
  controller.abort();
  resolve({ field_access: fullFinanceAccess("position_cost"), items: [], total: 0, offset: 0, limit: 100, mode: 'history', month: '2026-10' });
  await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
  expect(load).toHaveBeenCalledTimes(1);
});
