import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type ApprovalQuery = NonNullable<paths['/api/v1/integrations/feishu/approvals']['get']['parameters']['query']>;
export type ChangeQuery = NonNullable<paths['/api/v1/hr/personnel-changes']['get']['parameters']['query']>;
type ExecutionPolicyInput = paths['/api/v1/integrations/feishu/approval-execution/configurations/{config_id}']['put']['requestBody']['content']['application/json'];
export const approvalPath = (code: string) => `/hr-approvals/${encodeURIComponent(code)}`;
export const hrApi = {
  executionConfigurations: (signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approval-execution/configurations', { signal })),
  executionJobs: (config_id: number, q: string, offset: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/jobs', { params: { path: { config_id }, query: { q, offset, limit: 20 } }, signal })),
  executionPreflight: (config_id: number, signal: AbortSignal, enabledTypes: readonly string[]) => result(erpApi.GET('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/preflight', { params: { path: { config_id }, query: { enabled_types: enabledTypes.join(',') } }, signal })),
  saveExecutionConfiguration: (config_id: number, body: ExecutionPolicyInput) => result(erpApi.PUT('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}', { params: { path: { config_id } }, body })),
  retryExecution: (instance_code: string, idempotency_key: string) => result(erpApi.POST('/api/v1/integrations/feishu/approval-execution/instances/{instance_code}/retry', { params: { path: { instance_code } }, body: { idempotency_key } })),
  executionTargets: (config_id: number, kind: 'departments' | 'positions', q: string, offset: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/targets/{kind}', { params: { path: { config_id, kind }, query: { q, offset, limit: 20 } }, signal })),
  approvals: (query: ApprovalQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approvals', { params: { query }, signal })),
  approval: (instance_code: string, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approvals/{instance_code}', { params: { path: { instance_code } }, signal })),
  person: (person_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/people/{person_id}', { params: { path: { person_id } }, signal })),
  changes: (query: ChangeQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/personnel-changes', { params: { query }, signal })),
  change: (change_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/personnel-changes/{change_id}', { params: { path: { change_id } }, signal })),
};
