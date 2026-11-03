import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export const operatingTodoApi = {
  capabilities: (signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/capabilities', { signal })),
  issues: (query: { scope: 'mine' | 'supervision'; pm_id?: number; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/issues', { params: { query }, signal })),
  managers: (signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/managers', { signal })),
  supervision: (query: { pm_id?: number; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET('/api/v1/approvals/project-manager-todos', { params: { query }, signal })),
};
