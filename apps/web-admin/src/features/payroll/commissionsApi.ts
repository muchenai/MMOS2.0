import type { paths } from '@mmos/api-client';
import { AUTH_EXPIRED_EVENT, csrfCookie, erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type CommissionOverviewOut =
  paths['/api/v1/payroll/commissions/overview']['get']['responses'][200]['content']['application/json'];
export type CommissionBatchSummaryOut = CommissionOverviewOut['batches'][number];
export type CommissionBatchesListOut =
  paths['/api/v1/payroll/commissions/batches']['get']['responses'][200]['content']['application/json'];
export type CommissionResultsListOut =
  paths['/api/v1/payroll/commissions/results']['get']['responses'][200]['content']['application/json'];
export type CommissionFinalResultOut = CommissionResultsListOut['items'][number];
export type CommissionImportRowOut = CommissionResultsListOut['import_rows'][number];
export type CommissionImportPreviewOut =
  paths['/api/v1/payroll/commissions/import/preview']['post']['responses'][200]['content']['application/json'];
export type CommissionPreviewErrorOut = CommissionImportPreviewOut['errors'][number];
export type CommissionPreviewRowOut = CommissionImportPreviewOut['preview_rows'][number];
export type CommissionImportConfirmOut =
  paths['/api/v1/payroll/commissions/import/confirm']['post']['responses'][200]['content']['application/json'];
export type CommissionCalculateOut =
  paths['/api/v1/payroll/commissions/calculate']['post']['responses'][200]['content']['application/json'];

export type PmLossListOut =
  paths['/api/v1/payroll/commissions/pm-losses']['get']['responses'][200]['content']['application/json'];
export type PmLossEntryOut = PmLossListOut['items'][number];
export type PmLossOpeningBatchOut = PmLossListOut['opening_batches'][number];
export type PmLossOpeningImportOut =
  paths['/api/v1/payroll/commissions/pm-losses/opening-import']['post']['responses'][200]['content']['application/json'];
export type PmLossPersonOptionsOut =
  paths['/api/v1/payroll/commissions/pm-losses/person-options']['get']['responses'][200]['content']['application/json'];
export type PmLossPersonOptionOut = PmLossPersonOptionsOut['items'][number];
export type PmLossEntrySaveIn =
  paths['/api/v1/payroll/commissions/pm-losses/save']['post']['requestBody']['content']['application/json'];

export type PositiveManagerPoolOut =
  paths['/api/v1/payroll/commissions/positive-manager-pool']['get']['responses'][200]['content']['application/json'];
export type PositiveManagerPoolRowOut = PositiveManagerPoolOut['items'][number];
export type CommissionCsvExportOut =
  paths['/api/v1/payroll/commissions/export/final']['post']['responses'][200]['content']['application/json'];

async function postUpload<T>(url: string, file: File): Promise<T> {
  const form = new FormData();
  form.append('file', file);
  const response = await fetch(url, {
    method: 'POST',
    credentials: 'include',
    headers: { 'X-CSRFToken': csrfCookie() },
    body: form,
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401) {
      window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
    }
    const detail =
      body && typeof body === 'object' && 'detail' in body && typeof body.detail === 'string'
        ? body.detail
        : `上传失败（HTTP ${response.status}）`;
    throw new Error(detail);
  }
  return body as T;
}

export const commissionsApi = {
  overview: (month: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/commissions/overview', {
        params: { query: { month } },
        signal,
      }),
    ),

  batches: (month: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/commissions/batches', {
        params: { query: { month } },
        signal,
      }),
    ),

  results: (
    filters: {
      month?: string;
      batch_id?: number;
      person_category?: string;
      hit_source?: string;
      search?: string;
      only_loss_alerts?: boolean;
    },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/commissions/results', {
        params: { query: filters },
        signal,
      }),
    ),

  previewImport: (month: string, file: File) => {
    const params = new URLSearchParams({ month });
    return postUpload<CommissionImportPreviewOut>(
      `/api/v1/payroll/commissions/import/preview?${params.toString()}`,
      file,
    );
  },

  confirmImport: (month: string, file: File, note = '') => {
    const params = new URLSearchParams({ month });
    if (note.trim()) params.set('note', note.trim());
    return postUpload<CommissionImportConfirmOut>(
      `/api/v1/payroll/commissions/import/confirm?${params.toString()}`,
      file,
    );
  },

  updateRowRemarks: (rowId: number, remarks: string) =>
    result(
      erpApi.POST('/api/v1/payroll/commissions/import-rows/{row_id}/remarks', {
        params: { path: { row_id: rowId } },
        body: { remarks },
      }),
    ),

  acknowledgeLossAlert: (rowId: number, note: string) =>
    result(
      erpApi.POST('/api/v1/payroll/commissions/import-rows/{row_id}/acknowledge-loss', {
        params: { path: { row_id: rowId } },
        body: { note },
      }),
    ),

  calculate: (month: string) =>
    result(
      erpApi.POST('/api/v1/payroll/commissions/calculate', {
        body: { month },
      }),
    ),

  pmLosses: (
    filters: { month?: string; search?: string; only_unsettled?: boolean },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/commissions/pm-losses', {
        params: { query: filters },
        signal,
      }),
    ),

  pmLossPersonOptions: (month: string, search = '', signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/commissions/pm-losses/person-options', {
        params: { query: { month, ...(search ? { search } : {}) } },
        signal,
      }),
    ),

  importPmLossOpening: (month: string, file: File, note = '') => {
    const params = new URLSearchParams({ month });
    if (note.trim()) params.set('note', note.trim());
    return postUpload<PmLossOpeningImportOut>(
      `/api/v1/payroll/commissions/pm-losses/opening-import?${params.toString()}`,
      file,
    );
  },

  savePmLossEntry: (body: PmLossEntrySaveIn) =>
    result(
      erpApi.POST('/api/v1/payroll/commissions/pm-losses/save', {
        body,
      }),
    ),

  positiveManagerPool: (month: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/commissions/positive-manager-pool', {
        params: { query: { month } },
        signal,
      }),
    ),

  exportFinalCsv: (month: string) =>
    result(
      erpApi.POST('/api/v1/payroll/commissions/export/final', {
        body: { month },
      }),
    ),

  exportPositiveManagerPoolCsv: (month: string) =>
    result(
      erpApi.POST('/api/v1/payroll/commissions/export/positive-manager-pool', {
        body: { month },
      }),
    ),
};

export function triggerCommissionCsvDownload(filename: string, contentCsv: string): void {
  const blob = new Blob([contentCsv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
