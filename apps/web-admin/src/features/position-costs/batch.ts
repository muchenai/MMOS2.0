import dayjs from 'dayjs';
import type { Schema } from '../projects/api';
export function quarterMonths(month: string): string[] {
  const date = dayjs(`${month}-01`);
  const start = date.month(Math.floor(date.month() / 3) * 3);
  return [0, 1, 2].map(offset => start.add(offset, 'month').format('YYYY-MM'));
}
export function makeCommands(position: number, months: string[], amount: string, mode: 'FORWARD' | 'MONTH_ONLY', duplicate: 'skip' | 'update', rows: { effective_month: string | null; version: number }[]): Schema['PositionCostEnvelopeCommand'][] {
  return months.flatMap(month => {
    const existing = rows.find(row => row.effective_month === month);
    if (existing && duplicate === 'skip') return [];
    return [{ position_id: position, month, operation: existing ? 'UPDATE' as const : 'CREATE' as const, expected_version: existing?.version ?? 0, daily_cost: amount, mode }];
  });
}
export function deletionCommand(row: Pick<Schema['PositionCostRow'], 'position_id' | 'effective_month' | 'version' | 'is_carried'>, month: string): Schema['PositionCostEnvelopeCommand'] | undefined {
  if (!row.position_id || row.is_carried || row.effective_month !== month) return undefined;
  return { position_id: row.position_id, month, operation: 'DELETE', expected_version: row.version };
}
export function failedCommands(commands: Schema['PositionCostEnvelopeCommand'][], results: Schema['PositionCostGroupResult'][]): Schema['PositionCostEnvelopeCommand'][] {
  const failed = new Set(results.filter(group => group.status === 'FAILED').map(group => group.position_id));
  return commands.filter(command => failed.has(command.position_id));
}
export async function loadExplicitMonths(months: string[], load: (query: Schema['PositionCostQuery'], signal: AbortSignal) => Promise<Schema['PositionCostPage']>, signal: AbortSignal): Promise<Schema['PositionCostRow'][]> {
  const rows: Schema['PositionCostRow'][] = [];
  for (const month of months) {
    let offset = 0; let more = true;
    while (more) {
      if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
      const page = await load({ mode: 'history', month, search: '', offset, limit: 100 }, signal);
      if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
      rows.push(...page.items); offset += page.items.length; more = page.items.length > 0 && offset < page.total;
    }
  }
  return rows;
}
