import type { paths } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { result } from '../projects/api';

export type DashboardQuery = NonNullable<paths['/api/v1/annotation-projects/operations/summary']['get']['parameters']['query']>;
export type DashboardReadQuery = NonNullable<paths['/api/v1/annotation-projects/operations/dashboard/read']['get']['parameters']['query']>;
export type DashboardComparisonQuery = NonNullable<paths['/api/v1/annotation-projects/operations/comparison']['get']['parameters']['query']>;
export const dashboardApi = {
  read: (query: DashboardReadQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/dashboard/read', { params: { query }, signal })),
  explanations: (query: DashboardQuery & { category: string; metric?: string; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/explanations', { params: { query }, signal })),
  capabilities: (signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/capabilities', { signal }), false),
  weeklyGroups: (query: NonNullable<paths['/api/v1/annotation-projects/operations/reports/weekly-groups']['get']['parameters']['query']>, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/reports/weekly-groups', { params: { query }, signal })),
  projects: async (signal: AbortSignal, range?: { start: string; end: string }) => {
    const first = await result(erpApi.GET('/api/v1/annotation-projects/operations/projects', { params: { query: { ...range, offset: 0, limit: 100 } }, signal }));
    const items = [...first.items];
    while (items.length < first.total) {
      const next = await result(erpApi.GET('/api/v1/annotation-projects/operations/projects', { params: { query: { ...range, offset: items.length, limit: 100 } }, signal }));
      if (!next.items.length) break;
      items.push(...next.items);
    }
    return items;
  },
  summary: (query: DashboardQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/summary', { params: { query }, signal })),
  periods: (query: DashboardQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/comparison-periods', { params: { query }, signal })),
  trend: (query: DashboardQuery & { granularity: string }, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/trend', { params: { query }, signal })),
  comparison: (query: DashboardComparisonQuery, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/operations/comparison', { params: { query }, signal })),
};
