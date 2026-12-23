import type { components, paths } from '@mmos/api-client';
import { erpApi } from '../../../shared/api/client';
import { result } from '../../projects/api';

const base = '/api/v1/payroll/payslips' as const;
type Schema = components['schemas'];
export type Period = Schema['SlipPeriodOut'] & { departments?: string[] };
export type Entry = Schema['SlipEntryOut'];
export type Job = Schema['SlipExportOut'] & { entity_name?: string; error_message?: string };
export type BankOption = Schema['BankOptionOut'];
export type SlipEvent = Schema['SlipEventOut'] & { actor_name?: string };
export type Internal = Omit<Schema['InternalSlipOut'], 'events'> & { events: SlipEvent[] };
export type Employee = Schema['EmployeeSlipOut'];
type Query = NonNullable<paths['/api/v1/payroll/payslips/entries']['get']['parameters']['query']>;

export const payslipsApi = {
  period: (month: string, signal: AbortSignal): Promise<Period> =>
    result(erpApi.GET(`${base}/period`, { params: { query: { month } }, signal })) as Promise<Period>,
  entries: (query: Query, signal: AbortSignal) => result(erpApi.GET(`${base}/entries`, { params: { query }, signal })),
  summary: (month: string, signal: AbortSignal) => result(erpApi.GET(`${base}/summary`, { params: { query: { month } }, signal })),
  preview: (entry_id: number, signal: AbortSignal) => result(erpApi.GET(`${base}/entries/{entry_id}/preview`, { params: { path: { entry_id } }, signal })),
  reconcile: (entry_id: number, signal: AbortSignal): Promise<Internal> =>
    result(erpApi.GET(`${base}/entries/{entry_id}/reconcile`, { params: { path: { entry_id } }, signal })) as Promise<Internal>,
  retryGeneration: (body: Schema['SlipRetryGenerationIn']) => result(erpApi.POST(`${base}/retry-generation`, { body })),
  bankOptions: (month: string, signal: AbortSignal) => result(erpApi.GET(`${base}/bank-options`, { params: { query: { month } }, signal, cache: 'no-store' })),
  register: (entry_id: number, body: Schema['SlipRegisterIn']) => result(erpApi.POST(`${base}/entries/{entry_id}/register`, { params: { path: { entry_id } }, body })),
  export: (body: Schema['SlipExportIn']) => result(erpApi.POST(`${base}/exports`, { body })),
  settle: (body: Schema['SalarySettlementIn']) => result(erpApi.POST(`${base}/settlements`, { body })),
  jobs: (month: string, formal: boolean, signal: AbortSignal): Promise<{ items: Job[] }> =>
    (formal
      ? result(erpApi.GET(`${base}/settlements`, { params: { query: { month } }, signal }))
      : result(erpApi.GET(`${base}/exports`, { params: { query: { month } }, signal }))) as Promise<{ items: Job[] }>,
  retry: (job_id: number, formal: boolean, idempotency_key: string) => formal
    ? result(erpApi.POST(`${base}/settlements/{job_id}/retry`, { params: { path: { job_id } }, body: { idempotency_key } }))
    : result(erpApi.POST(`${base}/exports/{job_id}/retry`, { params: { path: { job_id } }, body: { idempotency_key } })),
  download: (job_id: number, formal: boolean) => formal
    ? result(erpApi.GET(`${base}/settlements/{job_id}/download`, { params: { path: { job_id } }, parseAs: 'blob' }))
    : result(erpApi.GET(`${base}/exports/{job_id}/download`, { params: { path: { job_id } }, parseAs: 'blob' })),
};
