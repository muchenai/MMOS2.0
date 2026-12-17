import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { ApiError, result, type Schema } from '../projects/api';

const root = '/api/v1/annotation-projects/scheduling';
export type Row = Schema['ScheduleRow'];
export type Project = Schema['ScheduleProject'];
export type ProjectOption = Schema['ScheduleProjectOption'];
export type Outcome = Schema['ScheduleOutcome'];
export type Query = NonNullable<
  paths['/api/v1/annotation-projects/scheduling/rows']['get']['parameters']['query']
>;
export type View = Query['view'];
export type Command = Schema['ScheduleCommand'];

function readFailure(error: unknown): never {
  if (error instanceof ApiError && error.status > 0 && error.status < 500) throw error;
  if (error instanceof Error && error.name === 'AbortError') throw error;
  throw new Error('人员数据加载失败，请重试。');
}

export const schedulingApi = {
  workspace: (signal: AbortSignal) => result(erpApi.GET(`${root}/workspace`, { signal })).catch(readFailure),
  rows: (query: Query, signal?: AbortSignal) =>
    result(erpApi.GET(`${root}/rows`, { params: { query }, signal }), false).catch(readFailure),
  action: (action: string, body: Command) =>
    result(erpApi.POST(`${root}/actions/{action}`, { params: { path: { action } }, body })),
  retryNotice: (noticeId: number) =>
    result(erpApi.POST(`${root}/notices/{notice_id}/retry`, { params: { path: { notice_id: noticeId } } })),
};
