import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { blobResult } from '../../shared/api/request';
import { result, type Schema } from '../projects/api';

export type ApprovalQuery = NonNullable<paths['/api/v1/integrations/feishu/approvals']['get']['parameters']['query']>;
export type ChangeQuery = NonNullable<paths['/api/v1/hr/personnel-changes']['get']['parameters']['query']>;
type ExecutionPolicyInput = paths['/api/v1/integrations/feishu/approval-execution/configurations/{config_id}']['put']['requestBody']['content']['application/json'];
export const approvalPath = (code: string) => `/hr-approvals/${encodeURIComponent(code)}`;
export type CandidateCopyInput = paths['/api/v1/hr/candidate-samples/copy-supplement']['post']['requestBody']['content']['application/json'];
export type CandidateCopyResult = paths['/api/v1/hr/candidate-samples/copy-supplement']['post']['responses'][200]['content']['application/json'];

export type LocalContractAction = paths['/api/v1/hr/onboarding-samples/{onboarding_id}/contract-launch']['post']['requestBody']['content']['application/json']['action'];
export type LocalOnboardingRow = paths['/api/v1/hr/onboarding-samples']['get']['responses'][200]['content']['application/json'][number];
export type LocalOnboardingAccountQuery = NonNullable<paths['/api/v1/hr/onboarding-samples/page']['get']['parameters']['query']>;
export type LocalOnboardingAccountPage = paths['/api/v1/hr/onboarding-samples/page']['get']['responses'][200]['content']['application/json'];
export type LocalOnboardingContractQuery = NonNullable<paths['/api/v1/hr/onboarding-contract-samples/page']['get']['parameters']['query']>;
export type LocalOnboardingContractPage = paths['/api/v1/hr/onboarding-contract-samples/page']['get']['responses'][200]['content']['application/json'];
export type OnboardingAnomaly = paths['/api/v1/hr/onboarding-cases/{onboarding_id}/anomalies']['get']['responses'][200]['content']['application/json'][number];
type LocalRegistrationOptionsQuery = paths['/api/v1/hr/onboarding-samples/{onboarding_id}/registration-options']['get']['parameters']['query'];
export type LocalRegistrationOptionKind = NonNullable<LocalRegistrationOptionsQuery>['kind'];
type CorrectionEndpoint = paths["/api/v1/hr/onboarding-materials/{intake_id}/corrections"];
export type MaterialContactInput = CorrectionEndpoint["post"]["requestBody"]["content"]["application/json"];
type EducationCorrectionEndpoint = paths["/api/v1/hr/onboarding-materials/{intake_id}/education-corrections"];
type MaterialEducationInput = EducationCorrectionEndpoint["post"]["requestBody"]["content"]["application/json"];
type MaterialProfileEndpoint = paths["/api/v1/hr/onboarding-materials/{intake_id}/profile-corrections/{category}"];
type MaterialProfileInput = MaterialProfileEndpoint["post"]["requestBody"]["content"]["application/json"];
type MaterialProfileCategory = MaterialProfileEndpoint["post"]["parameters"]["path"]["category"];
type MaterialAttachmentEndpoint = paths["/api/v1/hr/onboarding-materials/{intake_id}/attachment-corrections"];
type MaterialAttachmentInput = MaterialAttachmentEndpoint["post"]["requestBody"]["content"]["multipart/form-data"];
export type SubmittedOnboardingMaterial = paths["/api/v1/hr/onboarding-materials/{intake_id}/"]["get"]["responses"][200]["content"]["application/json"];
type PreparationEndpoint = paths['/api/v1/hr/onboarding-cases/{onboarding_id}/preparation'];
export type OnboardingPreparation = PreparationEndpoint['get']['responses'][200]['content']['application/json'];
export type OnboardingPreparationInput = PreparationEndpoint['put']['requestBody']['content']['application/json'];
export const onboardingContractPdfPath = (onboardingId: number) =>
  `/api/v1/hr/onboarding-contract-samples/${onboardingId}/pdf`;
export type LocalRegistrationInput = paths['/api/v1/hr/onboarding-samples/{onboarding_id}/register']['post']['requestBody']['content']['application/json'];
export type LocalOnboardingContractRow = paths['/api/v1/hr/onboarding-contract-samples']['get']['responses'][200]['content']['application/json'][number];

export type LocalTrainingRow = paths['/api/v1/hr/candidate-samples/training']['get']['responses'][200]['content']['application/json'][number];
export type CandidateQuery = NonNullable<paths['/api/v1/hr/candidates']['get']['parameters']['query']>;
export type CandidateDetail = paths['/api/v1/hr/candidates/{candidate_id}']['get']['responses'][200]['content']['application/json'];
export type CandidateSyncInput = paths['/api/v1/integrations/candidate-sync-jobs']['post']['requestBody']['content']['application/json'];
export type CandidateSyncPreviewInput = paths['/api/v1/integrations/candidate-sync-jobs/preview']['post']['requestBody']['content']['application/json'];
export type CandidateSyncPreviewPage = paths['/api/v1/integrations/candidate-sync-jobs/preview']['post']['responses'][200]['content']['application/json'];
export type CandidateSyncJob = paths['/api/v1/integrations/candidate-sync-jobs/{job_id}']['get']['responses'][200]['content']['application/json'];
export type PersonAttendance = paths['/api/v1/hr/people/{person_id}/attendance']['get']['responses'][200]['content']['application/json'];
export type PersonSensitiveDossierReveal = paths['/api/v1/hr/people/{person_id}/dossier/sensitive/reveal']['post']['responses'][200]['content']['application/json'];
export type PersonBankAccountView = paths['/api/v1/hr/people/{person_id}/bank-accounts']['get']['responses'][200]['content']['application/json'][number];
export type ContractRenewalQuery = NonNullable<paths['/api/v1/hr/contract-renewals']['get']['parameters']['query']>;
export type ContractRenewalPage = paths['/api/v1/hr/contract-renewals']['get']['responses'][200]['content']['application/json'];
export type ContractRenewalDetail = paths['/api/v1/hr/contract-renewals/{renewal_id}']['get']['responses'][200]['content']['application/json'];
export type ContractRenewalTransferInput = paths['/api/v1/hr/contract-renewals/{renewal_id}/transfer-to-hr']['post']['requestBody']['content']['application/json'];
export type ContractRenewalManualResultInput = paths['/api/v1/hr/contract-renewals/{renewal_id}/manual-result']['post']['requestBody']['content']['application/json'];
export type ContractRenewalManualCompleteInput = paths['/api/v1/hr/contract-renewals/{renewal_id}/manual-complete']['post']['requestBody']['content']['application/json'];
export type ContractRenewalEmployeeDecisionInput = paths['/api/v1/hr/contract-renewals/{renewal_id}/employee-decision']['post']['requestBody']['content']['application/json'];
export type ContractRenewalDiscoveryResult = paths['/api/v1/hr/contract-renewals/discover']['post']['responses']['200']['content']['application/json'];
export type ContractRenewalPmDecisionInput = paths['/api/v1/hr/contract-renewals/{renewal_id}/pm-decision']['post']['requestBody']['content']['application/json'];
export type ContractRenewalRestartInput = paths['/api/v1/hr/contract-renewals/{renewal_id}/restart']['post']['requestBody']['content']['application/json'];

export type LocalTrainingAction = paths['/api/v1/hr/candidate-samples/training/{candidate_id}']['post']['requestBody']['content']['application/json'];
export type LegacyTrainingHistoryCorrection = paths['/api/v1/hr/candidate-samples/training/{candidate_id}/history-corrections']['post']['requestBody']['content']['application/json'];

export type TrainingScopeInput = paths['/api/v1/hr/candidate-samples/training/{candidate_id}/scope']['post']['requestBody']['content']['application/json'];

export type ContractTermsInput = paths['/api/v1/hr/onboarding-contract-samples/{onboarding_id}/terms']['post']['requestBody']['content']['application/json'];

type ContractTerminationInput = paths['/api/v1/hr/onboarding-contract-samples/{onboarding_id}/termination']['post']['requestBody']['content']['application/json'];

type HistoricalContractBody = paths['/api/v1/hr/historical-contracts']['post']['requestBody']['content']['multipart/form-data'];
export type HistoricalContractDraft = Omit<HistoricalContractBody, 'file'>;

type HistoricalUpdateBody = paths['/api/v1/hr/historical-contracts/{contract_id}/update']['post']['requestBody']['content']['multipart/form-data'];
type HistoricalUpdateInput = Omit<HistoricalUpdateBody, 'file'>;
type HistoricalContractStateInput = paths['/api/v1/hr/historical-contracts/{contract_id}/delete']['post']['requestBody']['content']['application/json'];
type HistoricalContractExportInput = paths['/api/v1/hr/historical-contracts/export']['post']['requestBody']['content']['application/json'];
export type HistoricalContractRow = paths['/api/v1/hr/historical-contracts']['get']['responses'][200]['content']['application/json']['items'][number];
export type HistoricalContractQuery = NonNullable<paths['/api/v1/hr/historical-contracts']['get']['parameters']['query']>;

function historicalFileBody(draft: object, file?: File) {
  const form = new FormData();
  for (const [key, value] of Object.entries(draft)) {
    if (value !== undefined && value !== null) form.append(key, String(value));
  }
  if (file) form.append("file", file);
  return form;
}

export const hrApi = {
  personAttendanceApprovals: (person_id: number, kind: "LEAVE" | "OVERTIME", date_from: string, date_to: string, page: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/people/{person_id}/attendance-approvals', { params: { path: { person_id }, query: { kind, date_from, date_to, offset: (page - 1) * 20, limit: 20 } }, signal })),
  personDailyRecords: (person_id: number, date_from: string, date_to: string, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/people/{person_id}/attendance-days', { params: { path: { person_id }, query: { date_from, date_to } }, signal })),
  candidatePage: (query: CandidateQuery, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/candidates', { params: { query }, signal }),
  ),
  candidateDetail: (candidate_id: number, signal: AbortSignal, refresh_source = false) => result(
    erpApi.GET('/api/v1/hr/candidates/{candidate_id}', { params: { path: { candidate_id }, query: { refresh_source } }, signal }),
  ),
  candidateSyncJobs: (page: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/integrations/candidate-sync-jobs', { params: { query: { page, page_size: 10 } }, signal }),
  ),
  candidateSyncJob: (job_id: string, page: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/integrations/candidate-sync-jobs/{job_id}', {
      params: { path: { job_id }, query: { page, page_size: 10 } }, signal,
    }),
  ),
  requestCandidateSync: (body: CandidateSyncInput) => result(
    erpApi.POST('/api/v1/integrations/candidate-sync-jobs', { body }),
  ),
  previewCandidateSync: (body: CandidateSyncPreviewInput, signal?: AbortSignal) => result(
    erpApi.POST('/api/v1/integrations/candidate-sync-jobs/preview', { body, signal }),
  ),
  retryCandidateSync: (job_id: string, request_key: string) => result(
    erpApi.POST('/api/v1/integrations/candidate-sync-jobs/{job_id}/retry', {
      params: { path: { job_id } }, body: { request_key },
    }),
  ),
  historicalContracts: (search: string, offset: number, signal: AbortSignal, person_id?: number) => result(
    erpApi.GET('/api/v1/hr/historical-contracts', { params: { query: { search, offset, person_id, include_deleted: false } }, signal }),
  ),
  historicalContractsWithDeleted: (query: HistoricalContractQuery, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/historical-contracts', { params: { query }, signal }),
  ),
  contractRenewals: (query: ContractRenewalQuery, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/contract-renewals', { params: { query }, signal }),
  ),
  personBankAccounts: (person_id: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/people/{person_id}/bank-accounts', { params: { path: { person_id } }, signal }),
  ),
  revealPersonBankAccount: (person_id: number, account_id: number, signal?: AbortSignal) => result(
    erpApi.POST('/api/v1/hr/people/{person_id}/bank-accounts/{account_id}/reveal', {
      params: { path: { person_id, account_id } },
      signal,
    }),
  ),
  contractRenewal: (renewal_id: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/contract-renewals/{renewal_id}', { params: { path: { renewal_id } }, signal }),
  ),
  transferContractRenewalToHr: (renewal_id: number, body: ContractRenewalTransferInput) => result(
    erpApi.POST('/api/v1/hr/contract-renewals/{renewal_id}/transfer-to-hr', {
      params: { path: { renewal_id } }, body,
    }),
  ),
  recordContractRenewalManualResult: (renewal_id: number, body: ContractRenewalManualResultInput) => result(
    erpApi.POST('/api/v1/hr/contract-renewals/{renewal_id}/manual-result', {
      params: { path: { renewal_id } }, body,
    }),
  ),
  completeContractRenewalFromContract: (renewal_id: number, body: ContractRenewalManualCompleteInput) => result(
    erpApi.POST('/api/v1/hr/contract-renewals/{renewal_id}/manual-complete', {
      params: { path: { renewal_id } }, body,
    }),
  ),
  recordContractRenewalEmployeeDecision: (renewal_id: number, body: ContractRenewalEmployeeDecisionInput) => result(
    erpApi.POST('/api/v1/hr/contract-renewals/{renewal_id}/employee-decision', {
      params: { path: { renewal_id } }, body,
    }),
  ),
  discoverContractRenewals: () => result(erpApi.POST('/api/v1/hr/contract-renewals/discover')),
  recordContractRenewalPmDecision: (renewal_id: number, body: ContractRenewalPmDecisionInput) => result(
    erpApi.POST('/api/v1/hr/contract-renewals/{renewal_id}/pm-decision', {
      params: { path: { renewal_id } }, body,
    }),
  ),
  restartContractRenewal: (renewal_id: number, body: ContractRenewalRestartInput) => result(
    erpApi.POST('/api/v1/hr/contract-renewals/{renewal_id}/restart', {
      params: { path: { renewal_id } }, body,
    }),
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
  deleteHistoricalContract: (contract_id: number, body: HistoricalContractStateInput) => result(
    erpApi.POST('/api/v1/hr/historical-contracts/{contract_id}/delete', { params: { path: { contract_id } }, body }),
  ),
  restoreHistoricalContract: (contract_id: number, body: HistoricalContractStateInput) => result(
    erpApi.POST('/api/v1/hr/historical-contracts/{contract_id}/restore', { params: { path: { contract_id } }, body }),
  ),
  exportHistoricalContracts: (contract_ids: HistoricalContractExportInput['contract_ids']) => result(
    erpApi.POST('/api/v1/hr/historical-contracts/export', { body: { contract_ids }, parseAs: 'blob' }),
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
  relaunchOnboardingContract: (onboarding_id: number, reason: string) => result(
    erpApi.POST('/api/v1/hr/onboarding-contract-samples/{onboarding_id}/relaunch', {
      params: { path: { onboarding_id } }, body: { reason },
    }),
  ),
  releaseChange: (change_id: number, reason: string, effective_from?: string) => result(
    erpApi.POST('/api/v1/hr/personnel-changes/{change_id}/release', {
      params: { path: { change_id } },
      body: effective_from ? { reason, effective_from } : { reason },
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
  revealOnboardingMaterialSensitive: (intake_id: number, signal?: AbortSignal) => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/{intake_id}/sensitive/reveal', {
      params: { path: { intake_id } },
      signal,
    }),
  ),
  correctMaterialContacts: (intake_id: number, body: MaterialContactInput) => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/{intake_id}/corrections', {
      params: { path: { intake_id } }, body,
    }),
  ),
  materialContactHistory: (intake_id: number, offset: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-materials/{intake_id}/corrections', {
      params: { path: { intake_id }, query: { offset } }, signal,
    }),
  ),
  correctMaterialEducation: (intake_id: number, body: MaterialEducationInput) => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/{intake_id}/education-corrections', {
      params: { path: { intake_id } }, body,
    }),
  ),
  materialEducationHistory: (intake_id: number, offset: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-materials/{intake_id}/education-corrections', {
      params: { path: { intake_id }, query: { offset } }, signal,
    }),
  ),
  correctMaterialProfile: (intake_id: number, category: MaterialProfileCategory, body: MaterialProfileInput) => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/{intake_id}/profile-corrections/{category}', {
      params: { path: { intake_id, category } }, body,
    }),
  ),
  materialProfileHistory: (intake_id: number, category: MaterialProfileCategory, offset: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-materials/{intake_id}/profile-corrections/{category}', {
      params: { path: { intake_id, category }, query: { offset } }, signal,
    }),
  ),
  correctMaterialAttachment: (intake_id: number, draft: Omit<MaterialAttachmentInput, "file">, file: File) => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/{intake_id}/attachment-corrections', {
      params: { path: { intake_id } },
      body: { ...draft, file: file.name },
      bodySerializer: () => {
        const form = new FormData();
        for (const [key, value] of Object.entries(draft)) form.set(key, String(value));
        form.set("file", file);
        return form;
      },
    }),
  ),
  materialAttachmentHistory: (intake_id: number, field: string, offset: number, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-materials/{intake_id}/attachment-corrections', {
      params: { path: { intake_id }, query: { field, offset } }, signal,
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
  retryMaterialMatchResult: (intake_id: number, signal: AbortSignal) => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/{intake_id}/retry-match-result', {
      params: { path: { intake_id } }, signal,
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
  issueManualOnboardingMaterialLink: () => result(
    erpApi.POST('/api/v1/hr/onboarding-materials/manual-link', {}),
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
  localTrainingCandidates: (signal: AbortSignal, recruitment_number?: string) => result(erpApi.GET('/api/v1/hr/candidate-samples/training', {
    params: { query: recruitment_number ? { recruitment_number } : undefined },
    signal,
  })),
  recordLocalTrainingAction: (candidate_id: number, body: LocalTrainingAction) =>
    result(erpApi.POST('/api/v1/hr/candidate-samples/training/{candidate_id}', {
      params: { path: { candidate_id } }, body,
    })),
  correctLegacyTrainingHistory: (candidate_id: number, body: LegacyTrainingHistoryCorrection) =>
    result(erpApi.POST('/api/v1/hr/candidate-samples/training/{candidate_id}/history-corrections', {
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
  localOnboardingAccounts: (signal: AbortSignal, person_id?: number, onboarding_id?: number) => result(
    erpApi.GET('/api/v1/hr/onboarding-samples', { params: { query: { person_id, onboarding_id } }, signal }),
  ),
  localOnboardingAccountsPage: (query: LocalOnboardingAccountQuery, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-samples/page', { params: { query }, signal }),
  ),
  recheckOnboardingAnomaly: (anomaly_id: number) => result(
    erpApi.POST('/api/v1/hr/onboarding-anomalies/{anomaly_id}/recheck', {
      params: { path: { anomaly_id } },
    }),
  ),
  resolveOnboardingAnomaly: (anomaly_id: number) => result(
    erpApi.POST('/api/v1/hr/onboarding-anomalies/{anomaly_id}/resolve', {
      params: { path: { anomaly_id } },
    }),
  ),
  localRegistrationOptions: (onboarding_id: number, kind: LocalRegistrationOptionKind, department_id: number | undefined, search: string, signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/onboarding-samples/{onboarding_id}/registration-options', {
      params: { path: { onboarding_id }, query: { kind, department_id, search } }, signal,
    })),
  onboardingPreparation: (onboarding_id: number, signal: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/onboarding-cases/{onboarding_id}/preparation', {
      params: { path: { onboarding_id } }, signal,
    })),
  saveOnboardingPreparation: (onboarding_id: number, body: OnboardingPreparationInput) =>
    result(erpApi.PUT('/api/v1/hr/onboarding-cases/{onboarding_id}/preparation', {
      params: { path: { onboarding_id } }, body,
    })),
  requestCompanyAccount: (onboarding_id: number) => result(
    erpApi.POST('/api/v1/hr/onboarding-cases/{onboarding_id}/company-account', {
      params: { path: { onboarding_id } },
    }),
  ),
  onboardingPreparationOptions: (
    onboarding_id: number, kind: LocalRegistrationOptionKind, department_id: number | undefined, search: string, signal: AbortSignal,
  ) => result(erpApi.GET('/api/v1/hr/onboarding-cases/{onboarding_id}/preparation/options', {
    params: { path: { onboarding_id }, query: { kind, department_id, search } }, signal,
  })),
  retryFormalRegistration: (onboarding_id: number, expected_version: string) =>
    result(erpApi.POST('/api/v1/hr/onboarding-cases/{onboarding_id}/registration/retry', {
      params: { path: { onboarding_id } }, body: { expected_version },
    })),
  registerLocalOnboardingPerson: (onboarding_id: number, body: LocalRegistrationInput) =>
    result(erpApi.POST('/api/v1/hr/onboarding-samples/{onboarding_id}/register', {
      params: { path: { onboarding_id } }, body,
    })),
  localOnboardingContracts: (signal: AbortSignal, person_id?: number) => result(
    erpApi.GET('/api/v1/hr/onboarding-contract-samples', { params: { query: { person_id } }, signal }),
  ),
  localOnboardingContractsPage: (query: LocalOnboardingContractQuery, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/onboarding-contract-samples/page', { params: { query }, signal }),
  ),
  personAttendance: (person_id: number, month: string, signal: AbortSignal) => result(
    erpApi.GET('/api/v1/hr/people/{person_id}/attendance', { params: { path: { person_id }, query: { month } }, signal }),
  ),
  refreshPersonAttendance: (person_id: number, month: string) => result(
    erpApi.POST('/api/v1/hr/people/{person_id}/attendance/sync', { params: { path: { person_id }, query: { month } } }),
  ),
  supplementCandidateCopy: (body: CandidateCopyInput) => result(erpApi.POST('/api/v1/hr/candidate-samples/copy-supplement', { body })),
  candidateSampleConfirmations: (signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/candidate-samples/confirmations', { signal })),
  confirmCandidateSamples: (source_ids: string[], recruitment_number?: string) => result(erpApi.POST('/api/v1/hr/candidate-samples/confirmations', { body: { source_ids, ...(recruitment_number ? { recruitment_number } : {}) } })),
  executionConfigurations: (signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approval-execution/configurations', { signal })),
  executionJobs: (config_id: number, q: string, offset: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/jobs', { params: { path: { config_id }, query: { q, offset, limit: 20 } }, signal })),
  executionPreflight: (config_id: number, signal: AbortSignal, enabledTypes: readonly string[]) => result(erpApi.GET('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/preflight', { params: { path: { config_id }, query: { enabled_types: enabledTypes.join(',') } }, signal })),
  saveExecutionConfiguration: (config_id: number, body: ExecutionPolicyInput) => result(erpApi.PUT('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}', { params: { path: { config_id } }, body })),
  retryExecution: (instance_code: string, idempotency_key: string) => result(erpApi.POST('/api/v1/integrations/feishu/approval-execution/instances/{instance_code}/retry', { params: { path: { instance_code } }, body: { idempotency_key } })),
  executionTargets: (config_id: number, kind: 'departments' | 'positions', q: string, offset: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/targets/{kind}', { params: { path: { config_id, kind }, query: { q, offset, limit: 20 } }, signal })),
  approvalDefinitions: (signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/hr-approval-definitions', { signal })),
  approvals: (query: ApprovalQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approvals', { params: { query }, signal })),
  syncApprovals: (approval_type?: Schema['ApprovalSyncIn']['approval_type']) =>
    result(erpApi.POST('/api/v1/integrations/feishu/approvals/sync', { body: approval_type ? { approval_type } : {} })),
  backfillAttendanceApprovals: (body: Schema['AttendanceApprovalBackfillIn']) =>
    result(erpApi.POST('/api/v1/integrations/feishu/approvals/attendance-history/backfill', { body })),
  approval: (instance_code: string, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/feishu/approvals/{instance_code}', { params: { path: { instance_code } }, signal })),
  approvalAttachmentUrl: (instance_code: string, attachment_index: number, preview = false) =>
    `/api/v1/integrations/feishu/approvals/${encodeURIComponent(instance_code)}/attachments/${attachment_index}${preview ? '?preview=true' : ''}`,
  approvalAttachmentBlob: (instance_code: string, attachment_index: number, preview = false) =>
    blobResult(
      erpApi.GET('/api/v1/integrations/feishu/approvals/{instance_code}/attachments/{attachment_index}', {
        params: { path: { instance_code, attachment_index }, query: { preview } },
        parseAs: 'blob',
      }) as Promise<{ data?: Blob; error?: unknown; response: Response }>,
    ),
  rematchApproval: (instance_code: string) => result(erpApi.POST('/api/v1/integrations/feishu/approvals/{instance_code}/rematch', { params: { path: { instance_code } } })),
  syncOutingApprovals: () => result(erpApi.POST('/api/v1/integrations/feishu/outing-approvals/sync', {})),
  syncOnboardingOfferSources: () => result(erpApi.POST('/api/v1/hr/onboarding-materials/offer-sources/sync', {})),
  onboardingOfferSourceSyncStatus: (job_id: number, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/onboarding-materials/offer-sources/sync/{job_id}', { params: { path: { job_id } }, signal })),
  person: (person_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/people/{person_id}', { params: { path: { person_id } }, signal })),
  revealPersonSensitiveDossier: (person_id: number, signal?: AbortSignal) => result(
    erpApi.POST('/api/v1/hr/people/{person_id}/dossier/sensitive/reveal', {
      params: { path: { person_id } },
      signal,
    }),
  ),
  refreshPersonFeishuSource: (person_id: number) => result(
    erpApi.POST('/api/v1/hr/people/{person_id}/feishu-source/refresh', { params: { path: { person_id } } }),
  ),
  syncPeopleFeishuSources: () => result(erpApi.POST('/api/v1/hr/people/feishu-source/sync', {})),
  peopleFeishuSourceSyncStatus: (job_id: number, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/people/feishu-source/sync/{job_id}', { params: { path: { job_id } }, signal })),
  syncPeopleFeishuEmployment: (body: Schema['FeishuEmploymentSyncIn']) =>
    result(erpApi.POST('/api/v1/hr/people/feishu-employment/sync', { body })),
  backfillWorkExperience: (body: Schema['WorkExperienceBackfillIn']) =>
    result(erpApi.POST('/api/v1/hr/work-experience/backfill', { body })),
  backfillPersonnelSourceAttachments: (body: Schema['PersonnelAttachmentBackfillIn']) =>
    result(erpApi.POST('/api/v1/hr/people/feishu-source/attachments/backfill', { body })),
  changes: (query: ChangeQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/personnel-changes', { params: { query }, signal })),
  change: (change_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/hr/personnel-changes/{change_id}', { params: { path: { change_id } }, signal })),
};
