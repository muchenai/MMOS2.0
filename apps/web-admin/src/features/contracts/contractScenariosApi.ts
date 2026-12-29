import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';

export type ContractScenarioOptions = Schema['ContractScenarioOptionsOut'];
export type PersonScenarioContractItem = Schema['PersonScenarioContractItemOut'];
export type PersonScenarioContractList = Schema['PersonScenarioContractListOut'];
export type ResolveContractCompanyBody = Schema['ResolveContractCompanyIn'];
export type ResolveContractCompanyOut = Schema['ResolveContractCompanyOut'];
export type CrossCompanyResignPreflightBody = Schema['CrossCompanyResignPreflightIn'];
export type CrossCompanyResignPreflightOut = Schema['CrossCompanyResignPreflightOut'];
export type CrossCompanyResignDispatchBody = Schema['CrossCompanyResignDispatchIn'];
export type CrossCompanyResignDispatchOut = Schema['CrossCompanyResignDispatchOut'];
export type CrossCompanyResignPersonOverrideBody = Schema['CrossCompanyResignPersonOverrideIn'];
export type CrossCompanyResignBatchPreflightBody = Schema['CrossCompanyResignBatchPreflightIn'];
export type CrossCompanyResignBatchPreflightItem = Schema['CrossCompanyResignBatchPreflightItemOut'];
export type CrossCompanyResignBatchPreflightOut = Schema['CrossCompanyResignBatchPreflightOut'];
export type CrossCompanyResignBatchDispatchBody = Schema['CrossCompanyResignBatchDispatchIn'];
export type CrossCompanyResignBatchDispatchOut = Schema['CrossCompanyResignBatchDispatchOut'];
export type CrossCompanyResignBatchResultItem = Schema['CrossCompanyResignBatchResultOut'];
export type CrossCompanyResignBatchSkippedItem = Schema['CrossCompanyResignBatchSkippedOut'];
export type InternRetentionDraft = Schema['InternRetentionDraftOut'];
export type InternRetentionDraftList = Schema['InternRetentionDraftListOut'];
export type InternRetentionDraftCreateBody = Schema['InternRetentionDraftCreateIn'];
export type InternRetentionDraftUpdateBody = Schema['InternRetentionDraftUpdateIn'];
export type PartTimeException = Schema['PartTimeExceptionOut'];
export type PartTimeExceptionList = Schema['PartTimeExceptionListOut'];
export type PartTimeExceptionBatchSubmitBody = Schema['PartTimeExceptionBatchSubmitIn'];
export type PartTimeExceptionBatchSubmitOut = Schema['PartTimeExceptionBatchSubmitOut'];
export type PartTimeExceptionReviewBody = Schema['PartTimeExceptionReviewIn'];
export type HistoricalBackfillBatchBody = Schema['HistoricalBackfillBatchIn'];
export type HistoricalBackfillBatchOut = Schema['HistoricalBackfillBatchOut'];
export type MissingMainContractPerson = Schema['MissingMainContractPersonOut'];
export type MissingMainContractList = Schema['MissingMainContractListOut'];
export type SocialSecurityConfirmation = Schema['SocialSecurityConfirmationOut'];
export type SocialSecurityConfirmationList = Schema['SocialSecurityConfirmationListOut'];
export type SocialSecurityConfirmationCreateBody = Schema['SocialSecurityConfirmationCreateIn'];
export type SocialSecurityConfirmationBatchCreateBody =
  Schema['SocialSecurityConfirmationBatchCreateIn'];
export type SocialSecurityConfirmationBatchCreateOut =
  Schema['SocialSecurityConfirmationBatchCreateOut'];
export type SocialSecurityConfirmationBatchFailedItem =
  Schema['SocialSecurityConfirmationBatchFailedItemOut'];

export const contractScenariosApi = {
  options: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/contract-scenarios/options', { signal })),

  listPersonContracts: (person_id: number, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/hr/contract-scenarios/people/{person_id}/contracts', {
        params: { path: { person_id } },
        signal,
      }),
    ),

  resolveCompany: (body: ResolveContractCompanyBody, signal?: AbortSignal) =>
    result(erpApi.POST('/api/v1/hr/contract-scenarios/resolve-company', { body, signal })),

  preflightCrossCompanyResign: (body: CrossCompanyResignPreflightBody, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/contract-scenarios/cross-company-resign/preflight', {
        body,
        signal,
      }),
    ),

  dispatchCrossCompanyResign: (body: CrossCompanyResignDispatchBody, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/contract-scenarios/cross-company-resign/dispatch', {
        body,
        signal,
      }),
    ),

  preflightCrossCompanyResignBatch: (
    body: CrossCompanyResignBatchPreflightBody,
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.POST('/api/v1/hr/contract-scenarios/cross-company-resign/batch-preflight', {
        body,
        signal,
      }),
    ),

  dispatchCrossCompanyResignBatch: (
    body: CrossCompanyResignBatchDispatchBody,
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.POST('/api/v1/hr/contract-scenarios/cross-company-resign/batch-dispatch', {
        body,
        signal,
      }),
    ),

  listInternRetentions: (
    query: { status?: string; search?: string; offset?: number; limit?: number },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/contract-scenarios/intern-retentions', {
        params: { query },
        signal,
      }),
    ),

  createInternRetention: (body: InternRetentionDraftCreateBody, signal?: AbortSignal) =>
    result(erpApi.POST('/api/v1/hr/contract-scenarios/intern-retentions', { body, signal })),

  updateInternRetention: (
    draft_id: number,
    body: InternRetentionDraftUpdateBody,
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.PATCH('/api/v1/hr/contract-scenarios/intern-retentions/{draft_id}', {
        params: { path: { draft_id } },
        body,
        signal,
      }),
    ),

  submitPartTimeExceptions: (body: PartTimeExceptionBatchSubmitBody, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/contract-scenarios/part-time-exceptions/submit', { body, signal }),
    ),

  listPartTimeExceptions: (
    query: { project_id?: number; status?: string; offset?: number; limit?: number },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/contract-scenarios/part-time-exceptions', {
        params: { query },
        signal,
      }),
    ),

  reviewPartTimeException: (
    request_id: number,
    body: PartTimeExceptionReviewBody,
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.POST('/api/v1/hr/contract-scenarios/part-time-exceptions/{request_id}/review', {
        params: { path: { request_id } },
        body,
        signal,
      }),
    ),

  batchBackfillHistorical: (body: HistoricalBackfillBatchBody, signal?: AbortSignal) =>
    result(erpApi.POST('/api/v1/hr/contract-scenarios/historical-backfill', { body, signal })),

  listMissingMainContracts: (
    query: { search?: string; offset?: number; limit?: number },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/contract-scenarios/missing-main-contracts', {
        params: { query },
        signal,
      }),
    ),

  listSocialSecurityConfirmations: (
    query: { person_id?: number; offset?: number; limit?: number },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/contract-scenarios/social-security-confirmations', {
        params: { query },
        signal,
      }),
    ),

  createSocialSecurityConfirmation: (
    body: SocialSecurityConfirmationCreateBody,
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.POST('/api/v1/hr/contract-scenarios/social-security-confirmations', {
        body,
        signal,
      }),
    ),

  batchCreateSocialSecurityConfirmations: (
    body: SocialSecurityConfirmationBatchCreateBody,
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.POST('/api/v1/hr/contract-scenarios/social-security-confirmations/batch-create', {
        body,
        signal,
      }),
    ),
};
