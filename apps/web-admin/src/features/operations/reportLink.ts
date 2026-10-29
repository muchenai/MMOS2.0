import type { DashboardQuery } from './dashboardApi';

export function reportLink(query: DashboardQuery, period: { start: string; end: string }, projectId?: number) {
  const params = new URLSearchParams({ tab: 'reports', start: period.start, end: period.end });
  const project = projectId ?? (query.project_ids && !query.project_ids.includes(',') ? Number(query.project_ids) : undefined);
  if (project) params.set('project', String(project));
  if (query.pm_id) params.set('pm', String(query.pm_id));
  return `/workbench?${params}`;
}
