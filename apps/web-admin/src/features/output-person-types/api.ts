import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';

export type OutputPersonType = Schema['OutputPersonTypeOut'];
export type TypeList = Schema['OutputPersonTypeListOut'];
export type TypePreview = Schema['OutputPersonTypePreviewOut'];
export type TypeQuery = { search: string; status: string; offset: number; limit: number };
export const outputPersonTypeApi = {
  list: (query: TypeQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/output-person-types', { params: { query }, signal })),
  create: (body: Schema['OutputPersonTypeCreateIn']) => result(erpApi.POST('/api/v1/annotation-projects/output-person-types', { body })),
  update: (type_id: number, body: Schema['OutputPersonTypeUpdateIn']) => result(erpApi.PATCH('/api/v1/annotation-projects/output-person-types/{type_id}', { params: { path: { type_id } }, body })),
  projects: (query: { search: string; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/output-person-types/reclassification-projects', { params: { query }, signal })),
  preview: (body: Schema['OutputPersonTypePreviewIn']) => result(erpApi.POST('/api/v1/annotation-projects/output-person-types/reclassifications/preview', { body })),
  confirm: (preview_id: string, idempotency_key: string) => result(erpApi.POST('/api/v1/annotation-projects/output-person-types/reclassifications/{preview_id}/confirm', { params: { path: { preview_id } }, body: { idempotency_key } })),
};
