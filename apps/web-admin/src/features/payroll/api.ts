import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type PayrollEntityQuery = NonNullable<paths['/api/v1/payroll/entities']['get']['parameters']['query']>;
export type PayrollEntityListOut = paths['/api/v1/payroll/entities']['get']['responses'][200]['content']['application/json'];
export type PayrollEntityRow = PayrollEntityListOut['items'][number];
export type PayrollEntityOptionRow = paths['/api/v1/payroll/entities/options']['get']['responses'][200]['content']['application/json']['items'][number];
export type PayrollEntityCreateIn = paths['/api/v1/payroll/entities']['post']['requestBody']['content']['application/json'];
export type PayrollEntityUpdateIn = paths['/api/v1/payroll/entities/{entity_id}']['put']['requestBody']['content']['application/json'];
export type PayrollEntityStatusIn = paths['/api/v1/payroll/entities/{entity_id}/status']['post']['requestBody']['content']['application/json'];
export type PayrollEntityChangeRow = paths['/api/v1/payroll/entities/{entity_id}/changes']['get']['responses'][200]['content']['application/json']['items'][number];

export type PayrollProfileQuery = NonNullable<paths['/api/v1/payroll/profiles']['get']['parameters']['query']>;
export type PayrollProfilePageOut = paths['/api/v1/payroll/profiles']['get']['responses'][200]['content']['application/json'];
export type PayrollProfileListRow = PayrollProfilePageOut['items'][number];
export type PayrollProfilePersonOption = paths['/api/v1/payroll/profiles/person-options']['get']['responses'][200]['content']['application/json']['items'][number];
export type PayrollProfileDetailOut = paths['/api/v1/payroll/profiles/{person_id}']['get']['responses'][200]['content']['application/json'];
export type PayrollPersonProfileSummaryOut = paths['/api/v1/payroll/profiles/{person_id}/summary']['get']['responses'][200]['content']['application/json'];
export type PayrollProfileCreateIn = paths['/api/v1/payroll/profiles']['post']['requestBody']['content']['application/json'];
export type PayrollProfileVersionCreateIn = paths['/api/v1/payroll/profiles/{person_id}/versions']['post']['requestBody']['content']['application/json'];
export type PayrollConflictResolveIn = paths['/api/v1/payroll/profiles/{person_id}/conflicts/resolve']['post']['requestBody']['content']['application/json'];
export type PayrollLineSegmentCreateIn = paths['/api/v1/payroll/profiles/{person_id}/line-segments']['post']['requestBody']['content']['application/json'];
export type PayrollIdentityUpdateIn = paths['/api/v1/payroll/profiles/{person_id}/identity']['put']['requestBody']['content']['application/json'];
export type PayrollRetentionSubsidyIn = paths['/api/v1/payroll/profiles/{person_id}/retention-subsidy']['put']['requestBody']['content']['application/json'];

export type PayrollCardOverviewOut = paths['/api/v1/payroll/profiles/{person_id}/bank-cards']['get']['responses'][200]['content']['application/json'];
export type PayrollCardSwitchIn = paths['/api/v1/payroll/profiles/{person_id}/bank-cards/switch']['post']['requestBody']['content']['application/json'];
export type PayrollCardSwitchOut = paths['/api/v1/payroll/profiles/{person_id}/bank-cards/switch']['post']['responses'][200]['content']['application/json'];

export type CostGradeCatalogItem = paths['/api/v1/payroll/cost-grade-catalog']['get']['responses'][200]['content']['application/json']['items'][number];
export type PayrollSpecialCostPlanRow = paths['/api/v1/payroll/profiles/{person_id}/special-cost-plans']['get']['responses'][200]['content']['application/json']['items'][number];
export type PayrollSpecialCostPlanCreateIn = paths['/api/v1/payroll/profiles/{person_id}/special-cost-plans']['post']['requestBody']['content']['application/json'];
export type PayrollSpecialCostPlanDeactivateIn = paths['/api/v1/payroll/profiles/{person_id}/special-cost-plans/{plan_id}/deactivate']['post']['requestBody']['content']['application/json'];

export type PayrollSensitiveRevealIn = paths['/api/v1/payroll/profiles/{person_id}/sensitive/reveal']['post']['requestBody']['content']['application/json'];
export type PayrollSensitiveRevealOut = paths['/api/v1/payroll/profiles/{person_id}/sensitive/reveal']['post']['responses'][200]['content']['application/json'];
export type PayrollSensitiveExportIn = paths['/api/v1/payroll/profiles/sensitive/export']['post']['requestBody']['content']['application/json'];
export type PayrollSensitiveExportOut = paths['/api/v1/payroll/profiles/sensitive/export']['post']['responses'][200]['content']['application/json'];
export type PayrollSensitiveAuditLogPageOut = paths['/api/v1/payroll/sensitive-audit-logs']['get']['responses'][200]['content']['application/json'];

export const payrollApi = {
  entities: (query?: PayrollEntityQuery, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/entities', { params: { query }, signal })),
  entityOptions: (enabledOnly = true, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/entities/options', { params: { query: { enabled_only: enabledOnly } }, signal })),
  createEntity: (body: PayrollEntityCreateIn) =>
    result(erpApi.POST('/api/v1/payroll/entities', { body })),
  updateEntity: (entityId: number, body: PayrollEntityUpdateIn) =>
    result(erpApi.PUT('/api/v1/payroll/entities/{entity_id}', { params: { path: { entity_id: entityId } }, body })),
  setEntityStatus: (entityId: number, body: PayrollEntityStatusIn) =>
    result(erpApi.POST('/api/v1/payroll/entities/{entity_id}/status', { params: { path: { entity_id: entityId } }, body })),
  entityChanges: (entityId: number, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/entities/{entity_id}/changes', { params: { path: { entity_id: entityId } }, signal })),

  profiles: (query?: PayrollProfileQuery, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/profiles', { params: { query }, signal })),
  personOptions: (search = '', limit = 20, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/profiles/person-options', { params: { query: { search, limit } }, signal })),
  profileDetail: (personId: number, asOf?: string, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/profiles/{person_id}', {
      params: { path: { person_id: personId }, query: asOf ? { as_of: asOf } : undefined },
      signal,
    })),
  profileSummary: (personId: number, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/profiles/{person_id}/summary', { params: { path: { person_id: personId } }, signal })),
  createProfile: (body: PayrollProfileCreateIn) =>
    result(erpApi.POST('/api/v1/payroll/profiles', { body })),
  createProfileVersion: (personId: number, body: PayrollProfileVersionCreateIn) =>
    result(erpApi.POST('/api/v1/payroll/profiles/{person_id}/versions', { params: { path: { person_id: personId } }, body })),
  resolveConflict: (personId: number, body: PayrollConflictResolveIn) =>
    result(erpApi.POST('/api/v1/payroll/profiles/{person_id}/conflicts/resolve', { params: { path: { person_id: personId } }, body })),
  addLineSegment: (personId: number, body: PayrollLineSegmentCreateIn) =>
    result(erpApi.POST('/api/v1/payroll/profiles/{person_id}/line-segments', { params: { path: { person_id: personId } }, body })),
  updateIdentity: (personId: number, body: PayrollIdentityUpdateIn) =>
    result(erpApi.PUT('/api/v1/payroll/profiles/{person_id}/identity', { params: { path: { person_id: personId } }, body })),
  updateRetentionSubsidy: (personId: number, body: PayrollRetentionSubsidyIn) =>
    result(erpApi.PUT('/api/v1/payroll/profiles/{person_id}/retention-subsidy', { params: { path: { person_id: personId } }, body })),

  bankCards: (personId: number, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/profiles/{person_id}/bank-cards', { params: { path: { person_id: personId } }, signal })),
  switchBankCard: (personId: number, body: PayrollCardSwitchIn) =>
    result(erpApi.POST('/api/v1/payroll/profiles/{person_id}/bank-cards/switch', { params: { path: { person_id: personId } }, body })),

  costGradeCatalog: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/cost-grade-catalog', { signal })),
  createSpecialCostPlan: (personId: number, body: PayrollSpecialCostPlanCreateIn) =>
    result(erpApi.POST('/api/v1/payroll/profiles/{person_id}/special-cost-plans', { params: { path: { person_id: personId } }, body })),
  deactivateSpecialCostPlan: (personId: number, planId: number, body: PayrollSpecialCostPlanDeactivateIn) =>
    result(erpApi.POST('/api/v1/payroll/profiles/{person_id}/special-cost-plans/{plan_id}/deactivate', {
      params: { path: { person_id: personId, plan_id: planId } },
      body,
    })),

  revealSensitive: (personId: number, body: PayrollSensitiveRevealIn, signal?: AbortSignal) =>
    result(erpApi.POST('/api/v1/payroll/profiles/{person_id}/sensitive/reveal', { params: { path: { person_id: personId } }, body, signal })),
  exportSensitiveCsv: (body: PayrollSensitiveExportIn) =>
    result(erpApi.POST('/api/v1/payroll/profiles/sensitive/export', { body })),
  sensitiveAuditLogs: (query?: { person_id?: number; action?: string; offset?: number; limit?: number }, signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/payroll/sensitive-audit-logs', { params: { query }, signal })),
};
