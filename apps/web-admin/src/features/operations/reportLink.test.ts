import { expect, it } from 'vitest';
import { reportLink } from './reportLink';

it('keeps the compared date range and owner scope when drilling into reports', () => {
  const url = new URL(reportLink({ kind: 'month', selected_date: '2026-10-01', project_ids: '3', pm_id: 7 }, { start: '2026-09-01', end: '2026-09-30' }), 'http://localhost');
  expect(Object.fromEntries(url.searchParams)).toEqual({ tab: 'reports', start: '2026-09-01', end: '2026-09-30', project: '3', pm: '7' });
  const period = { start: '2026-10-23', end: '2026-10-29' };
  const group = { group_ids: '8', pm_id: 7 };
  expect(Object.fromEntries(new URL(reportLink(group, period), url).searchParams)).toMatchObject({ group: '8', pm: '7' });
  const member = new URL(reportLink(group, period, 9), url).searchParams;
  expect(member.get('project')).toBe('9');
  expect(member.has('group')).toBe(false);
});
