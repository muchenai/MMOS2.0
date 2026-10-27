import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';

export type WeeklyReport = Schema['OperatingReportOut'];
export type WeeklyReportQuery = NonNullable<paths['/api/v1/annotation-projects/operations/reports']['get']['parameters']['query']>;
export const reportApi = {
  list: (query: WeeklyReportQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/reports', { params: { query }, signal })),
  detail: (report_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/reports/{report_id}', { params: { path: { report_id } }, signal })),
  create: (body: Schema['OperatingReportCreate']) => result(erpApi.POST('/api/v1/annotation-projects/operations/reports', { body })),
  update: (report_id: number, body: Schema['OperatingReportUpdate']) => result(erpApi.PATCH('/api/v1/annotation-projects/operations/reports/{report_id}', { params: { path: { report_id } }, body })),
  comment: (report_id: number, body: Schema['OperatingCommentUpdate']) => result(erpApi.PATCH('/api/v1/annotation-projects/operations/reports/{report_id}/comment', { params: { path: { report_id } }, body })),
};
