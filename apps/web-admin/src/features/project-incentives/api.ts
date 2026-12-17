import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';

// Incentives are optional inside project documents: a local 403 must not close
// an unrelated management-document draft through the global permission event.
export const incentiveApi = {
  plans: (project_id: number, offset: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/projects/{project_id}/incentive-plans', { params: { path: { project_id }, query: { offset, limit: 20 } }, signal }), false),
  detail: (plan_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/incentive-plans/{plan_id}', { params: { path: { plan_id } }, signal }), false),
  unmatched: (offset: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/incentive-plans/unmatched', { params: { query: { offset, limit: 20 } }, signal }), false),
  associationOptions: (plan_id: number, search: string, offset: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/incentive-plans/{plan_id}/association-options', { params: { path: { plan_id }, query: { search, offset, limit: 20 } }, signal }), false),
  associate: (plan_id: number, body: Schema['IncentiveAssociationInput']) => result(erpApi.POST('/api/v1/annotation-projects/incentive-plans/{plan_id}/associate', { params: { path: { plan_id } }, body }), false),
  sources: (signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/project-incentives/sources', { signal }), false),
  sourceOptions: (signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/project-incentives/options', { signal }), false),
  createSource: (body: Schema['ProjectIncentiveSourceInput']) => result(erpApi.POST('/api/v1/integrations/project-incentives/sources', { body }), false),
  updateSource: (source_id: number, body: Schema['ProjectIncentiveSourceUpdate']) => result(erpApi.PATCH('/api/v1/integrations/project-incentives/sources/{source_id}', { params: { path: { source_id } }, body }), false),
  jobs: (offset: number, signal: AbortSignal, only_incomplete = false) => result(erpApi.GET('/api/v1/integrations/project-incentives/jobs', { params: { query: { offset, limit: 20, ...(only_incomplete ? { only_incomplete: true } : {}) } }, signal }), false),
  retry: (job_id: number, request_id: string) => result(erpApi.POST('/api/v1/integrations/project-incentives/jobs/{job_id}/retry', { params: { path: { job_id } }, body: { request_id } }), false),
  previewBackfill: (source_id: number, body: Schema['ProjectIncentiveBackfillInput']) => result(erpApi.POST('/api/v1/integrations/project-incentives/sources/{source_id}/backfills/preview', { params: { path: { source_id } }, body }), false),
  backfill: (preview_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/integrations/project-incentives/backfills/{preview_id}', { params: { path: { preview_id } }, signal }), false),
  confirmBackfill: (preview_id: number, request_id: string) => result(erpApi.POST('/api/v1/integrations/project-incentives/backfills/{preview_id}/confirm', { params: { path: { preview_id } }, body: { request_id } }), false),
};

export type IncentivePlan = Schema['IncentivePlanOut'];
export type IncentiveSource = Schema['ProjectIncentiveSourceOut'];
export type IncentiveJob = Schema['ProjectIncentiveJobOut'];
