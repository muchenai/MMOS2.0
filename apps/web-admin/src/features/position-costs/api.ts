import { financialResponse } from "../../shared/finance/fieldAccess";
import { erpApi } from '../../shared/api/client';
import type { paths } from '@mmos/api-client';
import { result, type Schema } from '../projects/api';

export const positionCostApi = {
  gradeRates: (month: string | undefined, signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/cost-grade-rates', { params: { query: { month } }, signal })),
  saveGradeRate: (label: string, month: string, dailyRate: string, version: string) => result(erpApi.PUT('/api/v1/payroll/cost-grade-rates/{label}', {
    params: { path: { label } }, body: { month, daily_rate: dailyRate, expected_version: version },
  })),
  summary: (query: Schema['PositionCostSummaryQuery'], signal: AbortSignal) => financialResponse(result(erpApi.GET('/api/v1/payroll/position-costs/summary/current', { params: { query }, signal })), "position_cost"),
  list: (query: NonNullable<paths['/api/v1/payroll/position-costs']['get']['parameters']['query']>, signal: AbortSignal) => financialResponse(result(erpApi.GET('/api/v1/payroll/position-costs', { params: { query }, signal })), "position_cost"),
  options: (query: Schema['PositionCostOptionsQuery'], signal: AbortSignal) => financialResponse(result(erpApi.GET('/api/v1/payroll/position-costs/options', { params: { query }, signal })), "position_cost"),
  changes: (query: Schema['PositionCostChangesQuery'], signal: AbortSignal) => financialResponse(result(erpApi.GET('/api/v1/payroll/position-costs/changes', { params: { query }, signal })), "position_cost"),
  preview: (body: Schema['PositionCostBatchPreview']) => financialResponse(result(erpApi.POST('/api/v1/payroll/position-costs/batch/preview', { body })), "position_cost"),
  apply: (body: Schema['PositionCostBatchApply']) => financialResponse(result(erpApi.POST('/api/v1/payroll/position-costs/batch/apply', { body })), "position_cost"),
  retry: (changeId: string) => financialResponse(result(erpApi.POST('/api/v1/payroll/position-costs/changes/{change_id}/retry', { params: { path: { change_id: changeId } } })), "position_cost"),
  import: (body: Schema['PositionCostImport']) => financialResponse(result(erpApi.POST('/api/v1/payroll/position-costs/import', { body })), "position_cost"),
  archives: (query: Schema['PositionCostImportArchiveQuery'], signal: AbortSignal) => financialResponse(result(erpApi.GET('/api/v1/payroll/position-costs/import/archives', { params: { query }, signal })), "position_cost"),
  upload: (file: File) => {
    const payload = new FormData();
    payload.append('file', file);
    return result(erpApi.POST('/api/v1/payroll/position-costs/import/file', {
      body: { file: file.name },
      bodySerializer: () => payload,
    }));
  },
};
