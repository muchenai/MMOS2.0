import type { paths } from '@mmos/api-client';
import { AUTH_EXPIRED_EVENT, csrfCookie, erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type SubsidyOverviewOut =
  paths['/api/v1/payroll/subsidies/overview']['get']['responses'][200]['content']['application/json'];
export type SubsidyPoliciesOut =
  paths['/api/v1/payroll/subsidies/policies']['get']['responses'][200]['content']['application/json'];
export type SubsidyPolicyOut = SubsidyPoliciesOut['items'][number];
export type SubsidyPolicyUpdateIn =
  paths['/api/v1/payroll/subsidies/policies/update']['post']['requestBody']['content']['application/json'];

export type SpecialSubsidyListOut =
  paths['/api/v1/payroll/subsidies/special']['get']['responses'][200]['content']['application/json'];
export type SpecialSubsidyRecordOut = SpecialSubsidyListOut['items'][number];
export type SpecialSubsidySyncIn =
  paths['/api/v1/payroll/subsidies/special/sync']['post']['requestBody']['content']['application/json'];
export type SpecialSubsidySyncOut =
  paths['/api/v1/payroll/subsidies/special/sync']['post']['responses'][200]['content']['application/json'];

export type ReferralBonusListOut =
  paths['/api/v1/payroll/subsidies/referrals']['get']['responses'][200]['content']['application/json'];
export type ReferralBonusRecordOut = ReferralBonusListOut['items'][number];
export type ReferralBonusImportBatchOut = ReferralBonusListOut['batches'][number];
export type ReferralMasterSyncOut =
  paths['/api/v1/payroll/subsidies/referrals/sync-master']['post']['responses'][200]['content']['application/json'];

export type SubsidyEligibilityOut =
  paths['/api/v1/payroll/subsidies/eligibility']['get']['responses'][200]['content']['application/json'];
export type EligibilityRowOut = SubsidyEligibilityOut['internship_items'][number];
export type SubsidyAnomalyOut = SubsidyEligibilityOut['anomalies'][number];
export type SubsidyPushLogOut = SubsidyEligibilityOut['recent_pushes'][number];

export type RetentionListOut =
  paths['/api/v1/payroll/subsidies/retention']['get']['responses'][200]['content']['application/json'];
export type RetentionTenureRowOut = RetentionListOut['items'][number];
export type RetentionOpeningBatchOut = RetentionListOut['opening_batches'][number];
export type RetentionPersonDetailOut =
  paths['/api/v1/payroll/subsidies/retention/{person_id}']['get']['responses'][200]['content']['application/json'];
export type RetentionSyncMonthOut =
  paths['/api/v1/payroll/subsidies/retention/sync-month']['post']['responses'][200]['content']['application/json'];

export type TrainingSubsidyListOut =
  paths['/api/v1/payroll/subsidies/training']['get']['responses'][200]['content']['application/json'];
export type TrainingSubsidyRowOut = TrainingSubsidyListOut['items'][number];
export type SubsidyCsvExportOut =
  paths['/api/v1/payroll/subsidies/retention/export']['post']['responses'][200]['content']['application/json'];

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

export const subsidiesApi = {
  overview: (month: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/subsidies/overview', {
        params: { query: { month } },
        signal,
      }),
    ),

  policies: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/subsidies/policies', { signal })),

  updatePolicy: (body: SubsidyPolicyUpdateIn) =>
    result(erpApi.POST('/api/v1/payroll/subsidies/policies/update', { body })),

  specialList: (
    filters: { month?: string; status?: string; subsidy_kind?: string; keyword?: string },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/subsidies/special', {
        params: { query: filters },
        signal,
      }),
    ),

  syncSpecial: (body: SpecialSubsidySyncIn) =>
    result(erpApi.POST('/api/v1/payroll/subsidies/special/sync', { body })),

  confirmSpecialMonthlyCheck: (
    recordId: number,
    body: { month: string; eligible_to_receive: boolean; note?: string },
  ) =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/special/{record_id}/monthly-check', {
        params: { path: { record_id: recordId } },
        body: { month: body.month, eligible_to_receive: body.eligible_to_receive, note: body.note ?? '' },
      }),
    ),

  exportSpecial: (month?: string, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/special/export', {
        body: { ...(month ? { month } : {}), reason },
      }),
    ),

  referralsList: (filters: { month?: string; keyword?: string }, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/subsidies/referrals', {
        params: { query: filters },
        signal,
      }),
    ),

  syncReferralsMaster: (month: string) =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/referrals/sync-master', {
        body: { month },
      }),
    ),

  importReferrals: (month: string, file: File, note = '') => {
    const params = new URLSearchParams({ month });
    if (note.trim()) params.set('note', note.trim());
    return postUpload<ReferralBonusImportBatchOut>(
      `/api/v1/payroll/subsidies/referrals/import?${params.toString()}`,
      file,
    );
  },

  exportReferrals: (month?: string, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/referrals/export', {
        body: { ...(month ? { month } : {}), reason },
      }),
    ),

  eligibility: (month: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/subsidies/eligibility', {
        params: { query: { month } },
        signal,
      }),
    ),

  exportInternship: (month?: string, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/internship/export', {
        body: { ...(month ? { month } : {}), reason },
      }),
    ),

  exportCommute: (month?: string, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/commute/export', {
        body: { ...(month ? { month } : {}), reason },
      }),
    ),

  scanAnomalies: (month: string) =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/anomalies/scan', {
        body: { month },
      }),
    ),

  pushAnomalies: (month: string, targetRoleName = '人事运营与薪酬部负责人') =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/anomalies/push', {
        body: { month, target_role_name: targetRoleName },
      }),
    ),

  resolveAnomaly: (anomalyId: number, resolutionNote: string) =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/anomalies/{anomaly_id}/resolve', {
        params: { path: { anomaly_id: anomalyId } },
        body: { resolution_note: resolutionNote },
      }),
    ),

  retentionList: (
    filters: { month: string; status?: string; keyword?: string },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/subsidies/retention', {
        params: { query: filters },
        signal,
      }),
    ),

  retentionDetail: (personId: number, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/subsidies/retention/{person_id}', {
        params: { path: { person_id: personId } },
        signal,
      }),
    ),

  importRetentionOpening: (cutoffMonth: string, file: File, note = '') => {
    const params = new URLSearchParams({ cutoff_month: cutoffMonth });
    if (note.trim()) params.set('note', note.trim());
    return postUpload<RetentionOpeningBatchOut>(
      `/api/v1/payroll/subsidies/retention/opening-import?${params.toString()}`,
      file,
    );
  },

  syncRetentionMonth: (month: string) =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/retention/sync-month', {
        body: { month },
      }),
    ),

  exportRetentionQualified: (month: string, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/retention/export', {
        body: { month, reason },
      }),
    ),

  trainingList: (
    filters: { month?: string; basis?: string; keyword?: string },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/subsidies/training', {
        params: { query: filters },
        signal,
      }),
    ),

  exportTrainingReadonly: (month?: string, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/subsidies/training/export', {
        body: { ...(month ? { month } : {}), reason },
      }),
    ),
};

export function triggerSubsidyCsvDownload(filename: string, contentCsv: string): void {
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
