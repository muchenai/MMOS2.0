import type { paths } from '@mmos/api-client';
import { AUTH_EXPIRED_EVENT, csrfCookie, erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type AttendanceCycleOverviewOut =
  paths['/api/v1/payroll/attendance-fusion/overview']['get']['responses'][200]['content']['application/json'];
export type AttendancePrecheckIssuesOut =
  paths['/api/v1/payroll/attendance-fusion/precheck/issues']['get']['responses'][200]['content']['application/json'];
export type AttendancePrecheckGroupRow = AttendancePrecheckIssuesOut['groups'][number];
export type AttendancePrecheckIssueRow = AttendancePrecheckIssuesOut['items'][number];
export type AttendancePrecheckRunIn =
  paths['/api/v1/payroll/attendance-fusion/precheck/run']['post']['requestBody']['content']['application/json'];
export type AttendanceIssuesPushIn =
  paths['/api/v1/payroll/attendance-fusion/precheck/push']['post']['requestBody']['content']['application/json'];
export type AttendancePushLogOut =
  paths['/api/v1/payroll/attendance-fusion/precheck/push']['post']['responses'][200]['content']['application/json'];

export type AttendanceBaselineDiffOut =
  paths['/api/v1/payroll/attendance-fusion/baseline/diff']['get']['responses'][200]['content']['application/json'];
export type BaselineDiffRow = AttendanceBaselineDiffOut['items'][number];
export type AttendanceBaselineFreezeIn =
  paths['/api/v1/payroll/attendance-fusion/baseline/freeze']['post']['requestBody']['content']['application/json'];

export type FunctionalImportsOut =
  paths['/api/v1/payroll/attendance-fusion/functional/imports']['get']['responses'][200]['content']['application/json'];
export type FunctionalImportRowOut = FunctionalImportsOut['items'][number];
export type FunctionalAttendanceRereadIn =
  paths['/api/v1/payroll/attendance-fusion/functional/reread']['post']['requestBody']['content']['application/json'];

export type AttendanceFusionRowsQuery =
  NonNullable<paths['/api/v1/payroll/attendance-fusion/rows']['get']['parameters']['query']>;
export type AttendanceFusionPageOut =
  paths['/api/v1/payroll/attendance-fusion/rows']['get']['responses'][200]['content']['application/json'];
export type AttendanceFusionRowOut = AttendanceFusionPageOut['items'][number];
export type AttendanceCsvExportOut =
  paths['/api/v1/payroll/attendance-fusion/export']['post']['responses'][200]['content']['application/json'];

export const attendanceFusionApi = {
  overview: (month: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/attendance-fusion/overview', {
        params: { query: { month } },
        signal,
      }),
    ),

  precheckIssues: (
    month: string,
    filters?: { rule_code?: string; severity?: string },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/payroll/attendance-fusion/precheck/issues', {
        params: { query: { month, ...filters } },
        signal,
      }),
    ),

  runPrecheck: (body: AttendancePrecheckRunIn) =>
    result(erpApi.POST('/api/v1/payroll/attendance-fusion/precheck/run', { body })),

  resolvePrecheckIssue: (issueId: number, resolutionNote: string) =>
    result(
      erpApi.POST('/api/v1/payroll/attendance-fusion/precheck/issues/{issue_id}/resolve', {
        params: { path: { issue_id: issueId } },
        body: { resolution_note: resolutionNote },
      }),
    ),

  pushIssues: (body: AttendanceIssuesPushIn) =>
    result(erpApi.POST('/api/v1/payroll/attendance-fusion/precheck/push', { body })),

  baselineDiff: (month: string, onlyChanged = false, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/attendance-fusion/baseline/diff', {
        params: { query: { month, only_changed: onlyChanged } },
        signal,
      }),
    ),

  freezeBaseline: (body: AttendanceBaselineFreezeIn) =>
    result(erpApi.POST('/api/v1/payroll/attendance-fusion/baseline/freeze', { body })),

  exportVerificationSheet: (month: string, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/attendance-fusion/verification/export', {
        body: { month, reason },
      }),
    ),

  functionalImports: (month: string, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/attendance-fusion/functional/imports', {
        params: { query: { month } },
        signal,
      }),
    ),

  rereadFunctional: (body: FunctionalAttendanceRereadIn) =>
    result(erpApi.POST('/api/v1/payroll/attendance-fusion/functional/reread', { body })),

  importResignedAttendance: async (
    month: string,
    file: File,
    note = '',
  ): Promise<FunctionalImportRowOut> => {
    const form = new FormData();
    form.append('file', file);
    const params = new URLSearchParams({ month });
    if (note.trim()) params.set('note', note.trim());
    const response = await fetch(
      `/api/v1/payroll/attendance-fusion/functional/resigned-import?${params.toString()}`,
      {
        method: 'POST',
        credentials: 'include',
        headers: { 'X-CSRFToken': csrfCookie() },
        body: form,
      },
    );
    const body = await response.json().catch(() => null);
    if (!response.ok) {
      if (response.status === 401) {
        window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
      }
      const msg =
        (body && typeof body === 'object' && 'detail' in body && typeof body.detail === 'string'
          ? body.detail
          : null) ?? `导入历史离职考勤失败（状态码 ${response.status}）`;
      throw new Error(msg);
    }
    return body as FunctionalImportRowOut;
  },

  fusionRows: (query: AttendanceFusionRowsQuery, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/attendance-fusion/rows', {
        params: { query },
        signal,
      }),
    ),

  fusionRowDetail: (month: string, personId: number, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/payroll/attendance-fusion/rows/{person_id}', {
        params: { path: { person_id: personId }, query: { month } },
        signal,
      }),
    ),

  buildFusion: (month: string) =>
    result(erpApi.POST('/api/v1/payroll/attendance-fusion/build', { body: { month } })),

  sealCycle: (month: string, expectedVersion?: number, note = '') =>
    result(
      erpApi.POST('/api/v1/payroll/attendance-fusion/seal', {
        body: { month, expected_version: expectedVersion, note },
      }),
    ),

  exportFusionCsv: (month: string, reason = '') =>
    result(
      erpApi.POST('/api/v1/payroll/attendance-fusion/export', {
        body: { month, reason },
      }),
    ),
};
