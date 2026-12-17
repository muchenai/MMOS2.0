import type { paths } from '@mmos/api-client';
import { erpApi } from '../../../shared/api/client';
import { result } from '../../projects/api';

export type FundingDetail = paths['/api/v1/payroll/funding/estimates/{estimate_id}']['get']['responses'][200]['content']['application/json'];
export type FundingGroup = FundingDetail['groups'][number];
export type FundingWorkbook = paths['/api/v1/payroll/funding/approval-attachment']['post']['responses'][200]['content']['application/json'];

export const fundingApi = {
  list: (month: string, signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/funding/estimates', { params: { query: { month } }, signal })),
  detail: (id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/funding/estimates/{estimate_id}', { params: { path: { estimate_id: id } }, signal })),
  generate: (month: string, key: string) => result(erpApi.POST('/api/v1/payroll/funding/estimates', { body: { month, idempotency_key: key } })),
  export: (id: number) => result(erpApi.POST('/api/v1/payroll/funding/estimates/{estimate_id}/export', { params: { path: { estimate_id: id } } })),
  approval: (month: string) => result(erpApi.POST('/api/v1/payroll/funding/approval-attachment', { body: { month } })),
  retry: (id: number) => result(erpApi.POST('/api/v1/payroll/funding/notices/{notice_id}/retry', { params: { path: { notice_id: id } } })),
};

export function saveWorkbook(file: FundingWorkbook) {
  if (!file.content_base64) throw new Error('此回执不含文件，请重新授权导出。');
  const bytes = Uint8Array.from(atob(file.content_base64), char => char.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: file.mime_type }));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = file.filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
