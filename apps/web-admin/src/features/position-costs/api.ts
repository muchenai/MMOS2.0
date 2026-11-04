import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';

export const positionCostApi = {
  summary: (query: Schema['PositionCostSummaryQuery'], signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/position-costs/summary/current', { params: { query }, signal })),
  list: (query: Schema['PositionCostQuery'], signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/position-costs', { params: { query }, signal })),
  options: (query: Schema['PositionCostOptionsQuery'], signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/position-costs/options', { params: { query }, signal })),
  changes: (query: Schema['PositionCostChangesQuery'], signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/position-costs/changes', { params: { query }, signal })),
  preview: (body: Schema['PositionCostBatchPreview']) => result(erpApi.POST('/api/v1/payroll/position-costs/batch/preview', { body })),
  apply: (body: Schema['PositionCostBatchApply']) => result(erpApi.POST('/api/v1/payroll/position-costs/batch/apply', { body })),
  retry: (changeId: string) => result(erpApi.POST('/api/v1/payroll/position-costs/changes/{change_id}/retry', { params: { path: { change_id: changeId } } })),
  import: (body: Schema['PositionCostImport']) => result(erpApi.POST('/api/v1/payroll/position-costs/import', { body })),
};
