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
type LocalRegistrationOptionsQuery = paths['/api/v1/hr/onboarding-samples/{onboarding_id}/registration-options']['get']['parameters']['query'];
export type LocalRegistrationOptionKind = NonNullable<LocalRegistrationOptionsQuery>['kind'];
export const onboardingContractPdfPath = (onboardingId: number) =>
  `/api/v1/hr/onboarding-contract-samples/${onboardingId}/pdf`;
export type LocalRegistrationInput = paths['/api/v1/hr/onboarding-samples/{onboarding_id}/register']['post']['requestBody']['content']['application/json'];
export type LocalOnboardingContractRow = paths['/api/v1/hr/onboarding-contract-samples']['get']['responses'][200]['content']['application/json'][number];

export type LocalTrainingRow = paths['/api/v1/hr/candidate-samples/training']['get']['responses'][200]['content']['application/json'][number];
export type LocalTrainingAction = paths['/api/v1/hr/candidate-samples/training/{candidate_id}']['post']['requestBody']['content']['application/json'];

export type TrainingScopeInput = paths['/api/v1/hr/candidate-samples/training/{candidate_id}/scope']['post']['requestBody']['content']['application/json'];

export type ContractTermsInput = paths['/api/v1/hr/onboarding-contract-samples/{onboarding_id}/terms']['post']['requestBody']['content']['application/json'];

type ContractTerminationInput = paths['/api/v1/hr/onboarding-contract-samples/{onboarding_id}/termination']['post']['requestBody']['content']['application/json'];

type HistoricalContractBody = paths['/api/v1/hr/historical-contracts']['post']['requestBody']['content']['multipart/form-data'];
export type HistoricalContractDraft = Omit<HistoricalContractBody, 'file'>;

type HistoricalUpdateBody = paths['/api/v1/hr/historical-contracts/{contract_id}/update']['post']['requestBody']['content']['multipart/form-data'];
type HistoricalUpdateInput = Omit<HistoricalUpdateBody, 'file'>;
export type HistoricalContractRow = paths['/api/v1/hr/historical-contracts']['get']['responses'][200]['content']['application/json']['items'][number];

function historicalFileBody(draft: object, file?: File) {
  const form = new FormData();
  for (const [key, value] of Object.entries(draft)) {
    if (value !== undefined && value !== null) form.append(key, String(value));
  }
  if (file) form.append("file", file);
  return form;
}

export const hrApi = {
  historicalContracts: (search: string, offset: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/historical-contracts', { params: { query: { search, offset } }, signal }),
  ),
  historicalContractChanges: (contract_id: number, offset: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/historical-contracts/{contract_id}/changes', {
      params: { path: { contract_id }, query: { offset } }, signal,
    }),
  ),
  historicalContractPeople: (search: string, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/historical-contracts/people', { params: { query: { search } }, signal }),
  ),
  addHistoricalContract: (draft: HistoricalContractDraft, file?: File) => result(
    erpApi.POST('/api/v1/hr/historical-contracts', {
      body: { ...draft, file: file?.name },
      bodySerializer: () => historicalFileBody(draft, file),
    }),
  ),
  updateHistoricalContract: (contract_id: number, draft: HistoricalUpdateInput, file?: File) => result(
    erpApi.POST('/api/v1/hr/historical-contracts/{contract_id}/update', {
      params: { path: { contract_id } }, body: { ...draft, file: file?.name },
      bodySerializer: () => historicalFileBody(draft, file),
    }),
  ),
  recoverOnboardingContractTask: (onboarding_id: number, task_id: string, reason: string) => result(
    erpApi.POST('/api/v1/hr/onboarding-contract-samples/{onboarding_id}/recover-task', {
      params: { path: { onboarding_id } }, body: { task_id, reason },
    }),
  ),
  verifyOnboardingContractRetry: (onboarding_id: number, reference: string, reason: string) => result(
    erpApi.POST('/api/v1/hr/onboarding-contract-samples/{onboarding_id}/verify-retry', {
      params: { path: { onboarding_id } }, body: { reference, reason },
    }),
  ),
  exportOnboardingContracts: (onboarding_ids: number[]) => result(
    erpApi.POST('/api/v1/hr/onboarding-contract-samples/export', {
      body: { onboarding_ids }, parseAs: "blob",
    }),
  ),
  requestLocalOnboardingExit: (onboarding_id: number, reason: string) => result(
    erpApi.POST('/api/v1/hr/onboarding-samples/{onboarding_id}/exit', {
      params: { path: { onboarding_id } }, body: { reason },
    }),
  ),
  recordOnboardingContractTermination: (onboarding_id: number, body: ContractTerminationInput) => result(
    erpApi.POST('/api/v1/hr/onboarding-contract-samples/{onboarding_id}/termination', {
      params: { path: { onboarding_id } }, body,
    }),
  ),
  submittedOnboardingMaterial: (intake_id: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-materials/{intake_id}/', {
      params: { path: { intake_id } }, signal,
    }),
  ),
  materialSubmissions: (status: "REVIEW" | "PENDING" | "MATCHED" | "all", search: string, offset: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-materials/submissions', {
      params: { query: { status, search, offset } }, signal,
    }),
  ),
  retryMaterialMatch: (intake_id: number) => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/{intake_id}/retry-match', {
      params: { path: { intake_id } },
    }),
  ),
  materialOfferSources: (search: string, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-materials/offer-sources', {
      params: { query: { search } }, signal,
    }),
  ),
  issueOfferMaterialLink: (source_id: number) => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/offer-sources/{source_id}/link', {
      params: { path: { source_id } },
    }),
  ),
  issueOnboardingMaterialsLink: (candidate_id: number) => result(
    erpApi.POST('/api/v1/hr/candidate-samples/training/{candidate_id}/materials-link', {
      params: { path: { candidate_id } },
    }),
  ),
  recordOnboardingContractTerms: (onboarding_id: number, body: ContractTermsInput) => result(
    erpApi.POST('/api/v1/hr/onboarding-contract-samples/{onboarding_id}/terms', {
      params: { path: { onboarding_id } }, body,
    }),
  ),
  trainingScopeOptions: (kind: TrainingScopeInput['kind'], search: string, signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/candidate-samples/training/scope-options', {
      params: { query: { kind, search } }, signal,
    })),
  assignTrainingScope: (candidate_id: number, body: TrainingScopeInput) =>
    result(erpApi.POST('/api/v1/hr/candidate-samples/training/{candidate_id}/scope', {
      params: { path: { candidate_id } }, body,
    })),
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
  localRegistrationOptions: (onboarding_id: number, kind: LocalRegistrationOptionKind, department_id: number | undefined, search: string, signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/onboarding-samples/{onboarding_id}/registration-options', {
      params: { path: { onboarding_id }, query: { kind, department_id, search } }, signal,
    })),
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
