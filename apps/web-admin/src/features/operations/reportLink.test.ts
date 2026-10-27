import { expect, it } from 'vitest';
import { reportLink } from './reportLink';

it('keeps the compared date range and owner scope when drilling into reports', () => {
  const url = new URL(reportLink({ kind: 'month', selected_date: '2026-10-01', project_ids: '3', pm_id: 7 }, { start: '2026-09-01', end: '2026-09-30' }), 'http://localhost');
  expect(Object.fromEntries(url.searchParams)).toEqual({ tab: 'reports', start: '2026-09-01', end: '2026-09-30', project: '3', pm: '7' });
  expect(reportLink({}, { start: '2026-10-23', end: '2026-10-29' }, 9)).toContain('project=9');
});
