import { operatingAmount } from '../operations/amountDisplay';

export type MoneyRow<T> = {
  id: number;
  name: string;
  employee: string;
  externalSubjectId?: number | null;
  externalSubjectCode?: string | null;
  kind: string;
  date: string;
  amount: string | null;
  source: T;
};

// Row values can carry up to 50 significant digits. Round only after adding the source decimals.
export function moneyTotal(rows: { amount: string | null; subtract?: boolean }[]) {
  let coefficient = 0n;
  let scale = 0;
  let known = 0;
  for (const { amount, subtract } of rows) {
    const match = amount?.match(/^(-?)(\d+)(?:\.(\d+))?$/);
    if (!match) continue;
    const digits = match[3] ?? '';
    const next = Math.max(scale, digits.length);
    const term = BigInt(match[1] + match[2] + digits) * 10n ** BigInt(next - digits.length);
    coefficient = coefficient * 10n ** BigInt(next - scale) + (subtract ? -term : term);
    scale = next;
    known++;
  }
  if (!known) return { value: null, label: '—' };
  const digits = (coefficient < 0n ? -coefficient : coefficient).toString().padStart(scale + 1, '0');
  const value = (coefficient < 0n ? '-' : '') + (scale ? digits.slice(0, -scale) + '.' + digits.slice(-scale) : digits);
  return { value: known === rows.length ? value : null, label: operatingAmount(value) + (known < rows.length ? '（已知小计）' : '') };
}

export function group<T>(rows: T[], keyOf: (row: T) => string) {
  const groups = new Map<string, T[]>();
  for (const row of rows) {
    const key = keyOf(row);
    const list = groups.get(key);
    if (list) list.push(row);
    else groups.set(key, [row]);
  }
  return groups;
}

export function personKey(row: MoneyRow<unknown>) {
  const employee = row.employee?.trim();
  if (employee) return JSON.stringify([row.kind, employee]);
  if (row.externalSubjectId != null) return JSON.stringify([row.kind, 'external_subject', row.externalSubjectId]);
  return JSON.stringify([row.kind, row.id]);
}

export function hasPersonIdentity(row: MoneyRow<unknown>) {
  return Boolean(row.employee?.trim() || row.externalSubjectId != null);
}

export type LoadMoneyRows = (signal: AbortSignal) => Promise<MoneyRow<unknown>[]>;
