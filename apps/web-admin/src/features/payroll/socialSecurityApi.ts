import type { paths } from '@mmos/api-client';
import { AUTH_EXPIRED_EVENT, csrfCookie, erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type SocialSecurityOverviewOut =
  paths['/api/v1/payroll/social-security/overview']['get']['responses'][200]['content']['application/json'];
export type SocialEntityOptionOut = SocialSecurityOverviewOut['entities'][number];
export type SocialSecurityProfileListOut =
  paths['/api/v1/payroll/social-security/profiles']['get']['responses'][200]['content']['application/json'];
export type SocialSecurityProfileOut = SocialSecurityProfileListOut['items'][number];
export type SocialSecurityProfileUpsertIn =
  paths['/api/v1/payroll/social-security/profiles/save']['post']['requestBody']['content']['application/json'];
export type SocialSecurityPersonOptionsOut =
  paths['/api/v1/payroll/social-security/profiles/person-options']['get']['responses'][200]['content']['application/json'];
export type SocialSecurityPersonOptionOut = SocialSecurityPersonOptionsOut['items'][number];
export type PersonSocialSecuritySummaryOut =
  paths['/api/v1/payroll/social-security/people/{person_id}/summary']['get']['responses'][200]['content']['application/json'];

export type SocialChangeTaskListOut =
  paths['/api/v1/payroll/social-security/tasks']['get']['responses'][200]['content']['application/json'];
export type SocialChangeTaskOut = SocialChangeTaskListOut['items'][number];
export type SocialTasksSyncOut =
  paths['/api/v1/payroll/social-security/tasks/sync']['post']['responses'][200]['content']['application/json'];
export type SocialTasksMergeNextMonthOut =
  paths['/api/v1/payroll/social-security/tasks/merge-next-month']['post']['responses'][200]['content']['application/json'];
export type StopReminderOverviewOut =
  paths['/api/v1/payroll/social-security/stop-reminders']['get']['responses'][200]['content']['application/json'];
export type StopReminderPushOut =
  paths['/api/v1/payroll/social-security/stop-reminders/push']['post']['responses'][200]['content']['application/json'];

export type SocialImportPreviewOut =
  paths['/api/v1/payroll/social-security/payments/preview']['post']['responses'][200]['content']['application/json'];
export type SocialImportFileSummaryOut = SocialImportPreviewOut['files'][number];
export type SocialImportConfirmOut =
  paths['/api/v1/payroll/social-security/payments/confirm']['post']['responses'][200]['content']['application/json'];
export type SocialPaymentsLedgerOut =
  paths['/api/v1/payroll/social-security/payments/ledger']['get']['responses'][200]['content']['application/json'];
export type SocialMonthlySummaryOut = SocialPaymentsLedgerOut['summaries'][number];
export type SocialTaxReceiptOut = SocialPaymentsLedgerOut['tax_receipts'][number];
export type SocialReconciliationAlertOut = SocialPaymentsLedgerOut['alerts'][number];
export type SocialOverdueCompanyExpenseOut = SocialPaymentsLedgerOut['overdue_expenses'][number];
export type SocialImportBatchOut = SocialPaymentsLedgerOut['batches'][number];
export type SocialReconcileOut =
  paths['/api/v1/payroll/social-security/payments/reconcile']['post']['responses'][200]['content']['application/json'];
export type SocialAlertsPushOut =
  paths['/api/v1/payroll/social-security/alerts/push']['post']['responses'][200]['content']['application/json'];
export type SocialCsvExportOut =
  paths['/api/v1/payroll/social-security/ledger/export']['post']['responses'][200]['content']['application/json'];

export type SocialFileOverride = {
  fee_month?: string;
  insurance_type?: string;
  payer_side?: string;
};

function extractDetailMessage(body: unknown, status: number): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const rawDetail = (body as { detail: unknown }).detail;
    if (typeof rawDetail === 'string' && rawDetail.trim()) {
      return rawDetail;
    }
    if (Array.isArray(rawDetail) && rawDetail.length > 0) {
      const parts = rawDetail
        .map(item => {
          if (typeof item === 'string') return item;
          if (item && typeof item === 'object' && 'msg' in item) {
            return String((item as { msg: unknown }).msg);
          }
          return '';
        })
        .filter(Boolean);
      if (parts.length > 0) return parts.join('；');
    }
  }
  return `提交失败（HTTP ${status}）`;
}

async function postFormData<T>(url: string, form: FormData): Promise<T> {
  const response = await fetch(url, {
    method: 'POST',
    credentials: 'include',
    headers: { 'X-CSRFToken': csrfCookie() },
    body: form,
  });
  if (response.status === 401) {
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(extractDetailMessage(body, response.status));
  }
  return body as T;
}

export const socialSecurityApi = {
  overview: (params: { month?: string; entity_id?: number }, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/social-security/overview', {
        params: { query: params },
        signal,
      }),
    ),

  profiles: (
    params: { entity_id?: number; city?: string; status?: string; search?: string },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/social-security/profiles', {
        params: { query: params },
        signal,
      }),
    ),

  personOptions: (search = '', limit = 50, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/social-security/profiles/person-options', {
        params: { query: { ...(search ? { search } : {}), limit } },
        signal,
      }),
    ),

  saveProfile: (body: SocialSecurityProfileUpsertIn) =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/profiles/save', {
        body,
      }),
    ),

  personSummary: (personId: number, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/social-security/people/{person_id}/summary', {
        params: { path: { person_id: personId } },
        signal,
      }),
    ),

  tasks: (
    params: {
      month: string;
      entity_id?: number;
      batch_round?: string;
      task_type?: string;
      status?: string;
    },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/social-security/tasks', {
        params: { query: params },
        signal,
      }),
    ),

  syncTasks: (month: string, entityId?: number) =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/tasks/sync', {
        body: { month, ...(entityId ? { entity_id: entityId } : {}) },
      }),
    ),

  mergeNextMonth: (month: string, taskIds: number[] = []) =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/tasks/merge-next-month', {
        body: { month, task_ids: taskIds },
      }),
    ),

  submitTask: (taskId: number, version: number, note = '') =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/tasks/{task_id}/submit', {
        params: { path: { task_id: taskId } },
        body: { version, note },
      }),
    ),

  completeTask: (
    taskId: number,
    payload: { version: number; receipt: File; effective_month?: string; note?: string },
  ) => {
    const form = new FormData();
    form.append('receipt', payload.receipt);
    form.append('version', String(payload.version));
    if (payload.effective_month) form.append('effective_month', payload.effective_month);
    if (payload.note) form.append('note', payload.note);
    return postFormData<SocialChangeTaskOut>(
      `/api/v1/payroll/social-security/tasks/${taskId}/complete`,
      form,
    );
  },

  failTask: (taskId: number, version: number, failureReason: string, note = '') =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/tasks/{task_id}/fail', {
        params: { path: { task_id: taskId } },
        body: { version, failure_reason: failureReason, note },
      }),
    ),

  exportTasksCsv: (body: {
    month: string;
    entity_id?: number;
    batch_round?: string;
    task_type?: string;
    include_plaintext_id?: boolean;
    reason?: string;
  }) =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/tasks/export', {
        body: {
          month: body.month,
          entity_id: body.entity_id ?? null,
          batch_round: body.batch_round ?? null,
          task_type: body.task_type ?? null,
          include_plaintext_id: body.include_plaintext_id ?? false,
          reason: body.reason ?? '',
        },
      }),
    ),

  stopReminders: (month: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/social-security/stop-reminders', {
        params: { query: { month } },
        signal,
      }),
    ),

  pushStopReminders: (month: string) =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/stop-reminders/push', {
        body: { month },
      }),
    ),

  previewPaymentsImport: (
    payrollEntityId: number,
    defaultMonth: string,
    files: File[],
    overrides: Record<string, SocialFileOverride> = {},
  ) => {
    const form = new FormData();
    for (const file of files) {
      form.append('files', file);
    }
    if (Object.keys(overrides).length > 0) {
      form.append('file_overrides_json', JSON.stringify(overrides));
    }
    const qs = new URLSearchParams({
      payroll_entity_id: String(payrollEntityId),
      default_month: defaultMonth,
    });
    return postFormData<SocialImportPreviewOut>(
      `/api/v1/payroll/social-security/payments/preview?${qs.toString()}`,
      form,
    );
  },

  confirmPaymentsImport: (
    payrollEntityId: number,
    defaultMonth: string,
    files: File[],
    overrides: Record<string, SocialFileOverride> = {},
    note = '',
  ) => {
    const form = new FormData();
    for (const file of files) {
      form.append('files', file);
    }
    if (Object.keys(overrides).length > 0) {
      form.append('file_overrides_json', JSON.stringify(overrides));
    }
    if (note.trim()) {
      form.append('note', note.trim());
    }
    const qs = new URLSearchParams({
      payroll_entity_id: String(payrollEntityId),
      default_month: defaultMonth,
    });
    return postFormData<SocialImportConfirmOut>(
      `/api/v1/payroll/social-security/payments/confirm?${qs.toString()}`,
      form,
    );
  },

  paymentsLedger: (
    params: { fee_month: string; entity_id?: number; alert_kind?: string },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/social-security/payments/ledger', {
        params: { query: params },
        signal,
      }),
    ),

  reconcile: (feeMonth: string, entityId?: number) =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/payments/reconcile', {
        body: { fee_month: feeMonth, ...(entityId ? { entity_id: entityId } : {}) },
      }),
    ),

  resolveAlert: (alertId: number, resolveNote: string) =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/alerts/{alert_id}/resolve', {
        params: { path: { alert_id: alertId } },
        body: { resolve_note: resolveNote },
      }),
    ),

  pushAlerts: (feeMonth: string, entityId?: number) =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/alerts/push', {
        body: { fee_month: feeMonth, ...(entityId ? { entity_id: entityId } : {}) },
      }),
    ),

  exportLedgerCsv: (feeMonth: string, entityId?: number, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/ledger/export', {
        body: { fee_month: feeMonth, ...(entityId ? { entity_id: entityId } : {}), reason },
      }),
    ),

  exportOverdueCsv: (feeMonth: string, entityId?: number, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/social-security/overdue-expenses/export', {
        body: { fee_month: feeMonth, ...(entityId ? { entity_id: entityId } : {}), reason },
      }),
    ),
};

export function triggerSocialCsvDownload(filename: string, contentCsv: string) {
  const blob = new Blob([contentCsv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
