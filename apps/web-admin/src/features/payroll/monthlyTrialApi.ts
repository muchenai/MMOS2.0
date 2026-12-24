import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

type TrialRead = paths['/api/v1/payroll/monthly-trial']['get'];
type AdjustmentWrite = paths['/api/v1/payroll/monthly-trial/adjustments/{person_id}']['post'];
type RateApprovalWrite = paths['/api/v1/payroll/monthly-trial/rate-approvals/{person_id}']['post'];
type BatchStage = paths['/api/v1/payroll/statutory-batches/stage']['post'];
type BatchReview = paths['/api/v1/payroll/statutory-batches/{batch_id}/review']['post'];
type BatchConfirm = paths['/api/v1/payroll/statutory-batches/{batch_id}/confirm']['post'];
export type RateSegment = {
  segment_key: string;
  version_id: number;
  version_no: number;
  kind: string;
  starts_on: string;
  ends_on: string;
  working_capacity: string;
  paid_capacity: string;
};
export type TrialRow = TrialRead['responses'][200]['content']['application/json']['items'][number] & {
  rate_approval_version?: number;
  rate_segments?: RateSegment[];
};
export type AdjustmentInput = AdjustmentWrite['requestBody']['content']['application/json'];
export type RateApprovalInput = RateApprovalWrite['requestBody']['content']['application/json'];
export type Batch = Omit<paths['/api/v1/payroll/statutory-batches/{batch_id}']['get']['responses'][200]['content']['application/json'], 'rows'> & {
  entity_name?: string;
  rows: BatchRow[];
};
export type BatchRow = Omit<paths['/api/v1/payroll/statutory-batches/{batch_id}']['get']['responses'][200]['content']['application/json']['rows'][number], 'candidates' | 'related_slips'> & {
  person_name?: string;
  employee_no?: string;
  candidates: Array<paths['/api/v1/payroll/statutory-batches/{batch_id}']['get']['responses'][200]['content']['application/json']['rows'][number]['candidates'][number] & { name?: string }>;
  related_slips?: Array<NonNullable<paths['/api/v1/payroll/statutory-batches/{batch_id}']['get']['responses'][200]['content']['application/json']['rows'][number]['related_slips']>[number] & { entity_name?: string }>;
};
export type BatchSummary = paths['/api/v1/payroll/statutory-batches']['get']['responses'][200]['content']['application/json']['items'][number] & {
  entity_name?: string;
};
export type ReviewInput = BatchReview['requestBody']['content']['application/json'];

export const monthlyTrialApi = {
  trial: (query: NonNullable<TrialRead['parameters']['query']>, signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/monthly-trial', { params: { query }, signal, cache: 'no-store' })),

  reconciliation: (month: string, signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/monthly-trial/reconciliation', { params: { query: { month } }, signal, cache: 'no-store' })),

  saveAdjustment: (personId: number, body: AdjustmentInput) =>
    result(erpApi.POST('/api/v1/payroll/monthly-trial/adjustments/{person_id}', { params: { path: { person_id: personId } }, body })),

  saveRateApproval: (personId: number, body: RateApprovalInput) =>
    result(erpApi.POST('/api/v1/payroll/monthly-trial/rate-approvals/{person_id}', { params: { path: { person_id: personId } }, body })),

  batches: (month: string, offset: number, limit: number, signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/statutory-batches', { params: { query: { salary_month: month, offset, limit } }, signal, cache: 'no-store' })),

  batch: (batchId: number, signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/statutory-batches/{batch_id}', { params: { path: { batch_id: batchId } }, signal, cache: 'no-store' })),

  entities: (signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/statutory-batches/entities', { signal, cache: 'no-store' })),

  stage: (query: NonNullable<BatchStage['parameters']['query']>, files: File[]) =>
    result(erpApi.POST('/api/v1/payroll/statutory-batches/stage', {
      params: { query },
      body: { files: files.map(file => file.name) },
      bodySerializer: () => {
        const form = new FormData();
        for (const file of files) form.append('files', file);
        return form;
      },
    })),

  review: (batchId: number, body: ReviewInput) =>
    result(erpApi.POST('/api/v1/payroll/statutory-batches/{batch_id}/review', { params: { path: { batch_id: batchId } }, body })),

  confirm: (batchId: number, body: BatchConfirm['requestBody']['content']['application/json']) =>
    result(erpApi.POST('/api/v1/payroll/statutory-batches/{batch_id}/confirm', { params: { path: { batch_id: batchId } }, body })),
};
