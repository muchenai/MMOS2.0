import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';

export type UnsubmittedReport = Schema['OperatingUnsubmittedOut'];
type Query = NonNullable<paths['/api/v1/annotation-projects/operations/unsubmitted']['get']['parameters']['query']>;
export const previewApi = {
  list: (query: Query, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/unsubmitted', { params: { query }, signal })),
  detail: (project_id: number, week_start: string, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/projects/{project_id}/weeks/{week_start}', { params: { path: { project_id, week_start } }, signal })),
};
