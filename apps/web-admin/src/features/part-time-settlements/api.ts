import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';
export type SettlementDetail = Schema['PartTimeSettlementDetailOut'];
export type SettlementLine = Schema['PartTimeSettlementLineOut'];
export type SettlementQuery = NonNullable<paths['/api/v1/annotation-projects/part-time-settlements']['get']['parameters']['query']>;
export const settlementApi = {
  list: (query: SettlementQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/part-time-settlements', { params: { query }, signal })),
  detail: (record_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/part-time-settlements/{record_id}', { params: { path: { record_id } }, signal })),
  lines: (query: NonNullable<paths['/api/v1/annotation-projects/part-time-settlement-lines']['get']['parameters']['query']>, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/part-time-settlement-lines', { params: { query }, signal })),
  identity: (line_id: number) => result(erpApi.GET('/api/v1/annotation-projects/part-time-settlement-lines/{line_id}/identity', { params: { path: { line_id } }, cache: 'no-store' })),
  remark: (line_id: number) => result(erpApi.GET('/api/v1/annotation-projects/part-time-settlement-lines/{line_id}/remark', { params: { path: { line_id } }, cache: 'no-store' })),
  confirmation: (link_id: number) => result(erpApi.GET('/api/v1/annotation-projects/part-time-settlement-history/{link_id}/confirmation', { params: { path: { link_id } }, cache: 'no-store' })),
  candidates: (line_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/part-time-settlement-lines/{line_id}/candidates', { params: { path: { line_id } }, signal })),
  link: (line_id: number, body: Schema['SettlementLinkInput']) => result(erpApi.POST('/api/v1/annotation-projects/part-time-settlement-lines/{line_id}/link', { params: { path: { line_id } }, body })),
  refresh: (idempotency_key: string) => result(erpApi.POST('/api/v1/annotation-projects/part-time-settlements/refresh', { body: { idempotency_key } })),
  retry: (record_id: number, version: number) => result(erpApi.POST('/api/v1/annotation-projects/part-time-settlements/{record_id}/processing-retry', { params: { path: { record_id } }, body: { version } })),
  download: (record_id: number, attachment_index: number) => result(erpApi.GET('/api/v1/annotation-projects/part-time-settlements/{record_id}/attachments/{attachment_index}', { params: { path: { record_id, attachment_index } }, parseAs: 'blob' })),
};
