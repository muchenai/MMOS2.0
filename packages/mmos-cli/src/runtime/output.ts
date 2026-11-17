import { randomUUID } from 'node:crypto';

export interface Envelope<T = unknown> {
  ok: boolean;
  data?: T;
  command?: string;
  error?: { type: string; code: string; retryable: boolean; hint: string };
  meta: { request_id: string; contract_version: string };
}

export class CliError extends Error {
  constructor(public code: string, public exitCode = 2, hint = code, public envelope?: Envelope) { super(hint); }
}

export function result<T>(data: T): Envelope<T> {
  return { ok: true, data, meta: { request_id: randomUUID(), contract_version: '1' } };
}

export function failure(error: unknown): { envelope: Envelope; exitCode: number } {
  const known = error instanceof CliError ? error : new CliError('LOCAL_FAILURE', 6, 'Local operation failed');
  return {
    exitCode: known.exitCode,
    envelope: known.envelope ?? { ok: false, error: { type: 'client_error', code: known.code, retryable: false, hint: known.message }, meta: result(null).meta },
  };
}

export function render(envelope: Envelope, format = 'json'): string {
  if (format === 'json' || !envelope.ok) return JSON.stringify(envelope);
  const data = envelope.data;
  const rows = Array.isArray(data) ? data : (data && typeof data === 'object' && 'items' in data ? (data as { items: unknown[] }).items : [data]);
  const objects: Record<string, unknown>[] = rows.map(row => row !== null && typeof row === 'object' ? row as Record<string, unknown> : { value: row });
  const keys = [...new Set(objects.flatMap(row => Object.keys(row)))];
  const cells = objects.map(row => keys.map(key => JSON.stringify(row[key]) ?? ''));
  const display = cells.map(row => row.map(value => value.startsWith('"') ? value.slice(1, -1) : value));
  const widths = keys.map((key, index) => Math.max(key.length, ...display.map(row => row[index].length)));
  return [keys, keys.map((_, index) => '-'.repeat(widths[index])), ...display]
    .map(row => row.map((cell, index) => cell.padEnd(widths[index])).join(' | ').trimEnd()).join('\n');
}
