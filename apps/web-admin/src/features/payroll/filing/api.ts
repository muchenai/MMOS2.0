import type { components } from '@mmos/api-client';
import { erpApi } from '../../../shared/api/client';
import { result } from '../../projects/api';

const base = '/api/v1/payroll/tax-filings' as const;
type Schema = components['schemas'];
export type FilingHistoryItem = Schema['FilingRow']['history'][number] & { confirmed_by_name?: string };
export type FilingRow = Omit<Schema['FilingRow'], 'history'> & { history: FilingHistoryItem[] };
export type FilingPart = Schema['FilingPart'];
export type FilingFile = Schema['FilingFile'];
export type FilingEntity = Schema['FilingEntity'];
export type Ledger = Schema['FilingLedger'];

export const filingApi = {
  read: (month: string, signal: AbortSignal) => result(erpApi.GET(base, { params: { query: { month } }, signal, cache: 'no-store' })),
  confirm: (body: Schema['FilingDecision']) => result(erpApi.POST(`${base}/confirm`, { body })),
  generate: (body: Schema['FilingRequest']) => result(erpApi.POST(`${base}/exports`, { body })),
  status: (job_id: number, signal: AbortSignal) => result(erpApi.GET(`${base}/exports/{job_id}`, {
    params: { path: { job_id } }, signal, cache: 'no-store',
  })),
  download: (job_id: number) => result(erpApi.GET(`${base}/exports/{job_id}/download`, {
    params: { path: { job_id } }, parseAs: 'blob', cache: 'no-store',
  })),
};
