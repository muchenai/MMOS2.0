import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type ApprovalQuery = NonNullable<paths['/api/v1/integrations/feishu/approvals']['get']['parameters']['query']>;
export type ChangeQuery = NonNullable<paths['/api/v1/hr/personnel-changes']['get']['parameters']['query']>;
type ExecutionPolicyInput = paths['/api/v1/integrations/feishu/approval-execution/configurations/{config_id}']['put']['requestBody']['content']['application/json'];
export const approvalPath = (code: string) => `/hr-approvals/${encodeURIComponent(code)}`;
export type CandidateCopyInput = paths['/api/v1/hr/candidate-samples/copy-supplement']['post']['requestBody']['content']['application/json'];
export type CandidateCopyResult = paths['/api/v1/hr/candidate-samples/copy-supplement']['post']['responses'][200]['content']['application/json'];

export type LocalContractAction = paths['/api/v1/hr/onboarding-samples/{onboarding_id}/contract-launch']['post']['requestBody']['content']['application/json']['action'];
export type LocalOnboardingRow = paths['/api/v1/hr/onboarding-samples']['get']['responses'][200]['content']['application/json'][number];
export type LocalRegistrationInput = paths['/api/v1/hr/onboarding-samples/{onboarding_id}/register']['post']['requestBody']['content']['application/json'];
export type LocalOnboardingContractRow = paths['/api/v1/hr/onboarding-contract-samples']['get']['responses'][200]['content']['application/json'][number];

export type LocalTrainingRow = paths['/api/v1/hr/candidate-samples/training']['get']['responses'][200]['content']['application/json'][number];
export type LocalTrainingAction = paths['/api/v1/hr/candidate-samples/training/{candidate_id}']['post']['requestBody']['content']['application/json'];

export const hrApi = {
  localTrainingCandidates: (signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/candidate-samples/training', { signal })),
  recordLocalTrainingAction: (candidate_id: number, body: LocalTrainingAction) =>
    result(erpApi.POST('/api/v1/hr/candidate-samples/training/{candidate_id}', {
      params: { path: { candidate_id } }, body,
    })),
  simulateLocalOnboardingAccount: (onboarding_id: number, stage: paths['/api/v1/hr/onboarding-samples/{onboarding_id}/simulate']['post']['requestBody']['content']['application/json']['stage']) =>
    result(erpApi.POST('/api/v1/hr/onboarding-samples/{onboarding_id}/simulate', {
      params: { path: { onboarding_id } }, body: { stage },
    })),
  simulateLocalContractLaunch: (onboarding_id: number, action: LocalContractAction) =>
    result(erpApi.POST('/api/v1/hr/onboarding-samples/{onboarding_id}/contract-launch', {
      params: { path: { onboarding_id } }, body: { action },
    })),
  simulateLocalContractReceipt: (onboarding_id: number, signed: boolean) =>
    result(erpApi.POST('/api/v1/hr/onboarding-samples/{onboarding_id}/contract-receipt', {
      params: { path: { onboarding_id } }, body: { signed },
    })),
  localOnboardingAccounts: (signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/onboarding-samples', { signal })),
  registerLocalOnboardingPerson: (onboarding_id: number, body: LocalRegistrationInput) =>
    result(erpApi.POST('/api/v1/hr/onboarding-samples/{onboarding_id}/register', {
      params: { path: { onboarding_id } }, body,
    })),
  localOnboardingContracts: (signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/onboarding-contract-samples', { signal })),
  supplementCandidateCopy: (body: CandidateCopyInput) => result(erpApi.POST('/api/v1/hr/candidate-samples/copy-supplement', { body })),
  candidateSampleConfirmations: (signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/candidate-samples/confirmations', { signal })),
  confirmCandidateSamples: (source_ids: string[], recruitment_number?: string) => result(erpApi.POST('/api/v1/hr/candidate-samples/confirmations', { body: { source_ids, ...(recruitment_number ? { recruitment_number } : {}) } })),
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
