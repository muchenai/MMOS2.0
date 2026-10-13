import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type ApprovalQuery = NonNullable<paths['/api/v1/integrations/feishu/approvals']['get']['parameters']['query']>;
export type ChangeQuery = NonNullable<paths['/api/v1/hr/personnel-changes']['get']['parameters']['query']>;
export const approvalPath = (code: string) => `/hr-approvals/${encodeURIComponent(code)}`;
export const hrApi = {
  approvals: (query: ApprovalQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approvals', { params: { query }, signal })),
  approval: (instance_code: string, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approvals/{instance_code}', { params: { path: { instance_code } }, signal })),
  person: (person_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/people/{person_id}', { params: { path: { person_id } }, signal })),
  changes: (query: ChangeQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/personnel-changes', { params: { query }, signal })),
  change: (change_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/personnel-changes/{change_id}', { params: { path: { change_id } }, signal })),
};
