import type { ReturnOrigin } from '../../shared/navigation/pilotNavigation';
import type { DashboardQuery } from './dashboardApi';

export function reportLink(query: DashboardQuery, period: { start: string; end: string }, projectId?: number) {
  const params = new URLSearchParams({ tab: 'reports', start: period.start, end: period.end });
  const project = projectId ?? (query.project_ids && !query.project_ids.includes(',') ? Number(query.project_ids) : undefined);
  if (project) params.set('project', String(project));
  else if (query.group_ids && !query.group_ids.includes(',')) params.set('group', query.group_ids);
  if (query.pm_id) params.set('pm', String(query.pm_id));
  return `/workbench?${params}`;
}

export function legacyWeeklyReturnPath(fallback: string): string {
  try {
    const raw: unknown = JSON.parse(sessionStorage.getItem('mmos:operating-report-return') ?? '{}');
    if (raw && typeof raw === 'object' && 'query' in raw && typeof raw.query === 'string' && raw.query.startsWith('?')) {
      return '/' + raw.query;
    }
  } catch { /* A direct detail URL has no stored return location. */ }
  return fallback;
}

export function resolveWeeklyReturnTarget(
  origin: ReturnOrigin | undefined,
  fallbackPath: string,
  defaultLabel: string,
): { path: string; label: string } {
  if (!origin) return { path: fallbackPath, label: defaultLabel };
  if (/^\/workbench\/projects\/[1-9]\d*\/weeks\/\d{4}-\d{2}-\d{2}$/.test(origin.pathname)) {
    return { path: fallbackPath, label: defaultLabel };
  }
  if (origin.pathname === '/todos') return { path: origin.path, label: '返回待办中心' };
  if (/^\/todos\/[1-9]\d*$/.test(origin.pathname)) return { path: origin.path, label: '返回待办详情' };
  if (origin.pathname === '/' || origin.pathname === '/workbench') {
    const queryIndex = origin.path.indexOf('?');
    const tab = queryIndex >= 0 ? new URLSearchParams(origin.path.slice(queryIndex + 1)).get('tab') : null;
    if (tab === 'reports') return { path: origin.path, label: '返回周报列表' };
    if (!tab || tab === 'dashboard') return { path: origin.path, label: '返回经营看板' };
    return { path: origin.path, label: '返回工作台' };
  }
  if (/^\/projects\/[1-9]\d*(?:\/.*)?$/.test(origin.pathname)) {
    return { path: origin.path, label: '返回项目详情' };
  }
  return { path: origin.path, label: '返回上一页' };
}
