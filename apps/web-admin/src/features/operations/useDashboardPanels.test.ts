import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { dashboardApi, type DashboardReadQuery } from './dashboardApi';
import { useDashboardPanels } from './useDashboardPanels';

type Aggregate = Awaited<ReturnType<typeof dashboardApi.read>>;
type Comparison = Awaited<ReturnType<typeof dashboardApi.comparison>>;
const query: DashboardReadQuery = { kind: 'week', selected_date: '2026-11-18' };

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}

function snapshot(id: number): Aggregate {
  const period = { start: '2026-11-16', end: '2026-11-22' };
  const metric = { permitted: true, value: '0', complete: true, confirmed: true, issues: [], missing_project_count: 0 };
  return {
    summary: { period, computed_at: null, project_count: 1, quick: {}, issues: [], unconfirmed_week_count: 0,
      unconfirmed_project_count: 0, incomplete_project_count: 0, source_issue_project_count: 0,
      totals: { value: metric, cost: metric, profit: metric, margin: metric } },
    periods: { current: null, previous: null, metrics: {}, excluded_source_project_count: 0,
      periods: { query_range: period, comparison_status: 'waiting', current_range: null, previous_range: null, is_fallback: false, through_yesterday: false } },
    trend: { project_ids: [id], points: [] },
    comparison: { project_ids: [id], items: [], mode: 'default', ranking_permitted: true },
    margin_comparison: { project_ids: [id], items: [], mode: 'default', ranking_permitted: true },
  };
}

afterEach(() => { vi.restoreAllMocks(); });

it('invalidates hidden amounts immediately and ignores stale responses until returning to the latest query', async () => {
  const stale = deferred<Aggregate>();
  const read = vi.spyOn(dashboardApi, 'read').mockResolvedValueOnce(snapshot(1))
    .mockReturnValueOnce(stale.promise).mockResolvedValueOnce(snapshot(3));
  const view = renderHook(({ active, project }: { active: boolean; project: string }) =>
    useDashboardPanels({ ...query, project_ids: project }, active), { initialProps: { active: true, project: '1' } });
  await act(async () => {});
  act(() => window.dispatchEvent(new Event('focus')));
  view.rerender({ active: false, project: '1' });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(view.result.current.data).toBeUndefined();
  expect(read.mock.calls[1][1].aborted).toBe(true);
  view.rerender({ active: false, project: '3' });
  await act(async () => stale.resolve(snapshot(1)));
  expect(view.result.current.data).toBeUndefined();
  expect(read).toHaveBeenCalledTimes(2);
  view.rerender({ active: true, project: '3' });
  await act(async () => {});
  expect(read).toHaveBeenCalledTimes(3);
  expect(read.mock.lastCall?.[0].project_ids).toBe('3');
  expect(view.result.current.trend.data?.project_ids).toEqual([3]);
});

it('reuses an in-flight aggregate on return and keeps a denied scope closed across tab switches', async () => {
  const pending = deferred<Aggregate>();
  const read = vi.spyOn(dashboardApi, 'read').mockReturnValue(pending.promise);
  const view = renderHook((active: boolean) => useDashboardPanels(query, active), { initialProps: true });
  view.rerender(false);
  view.rerender(true);
  expect(read).toHaveBeenCalledTimes(1);
  expect(read.mock.calls[0][1].aborted).toBe(false);
  view.rerender(false);
  await act(async () => pending.reject(new ApiError(403, '范围已不可访问')));
  view.rerender(true);
  expect(view.result.current.error?.message).toBe('范围已不可访问');
  expect(read).toHaveBeenCalledTimes(1);
});

it('merges a global response only into panels still owned by that request', async () => {
  const first = snapshot(1);
  const poll = deferred<Aggregate>();
  vi.spyOn(dashboardApi, 'read').mockResolvedValueOnce(first).mockReturnValueOnce(poll.promise);
  const latest = deferred<Comparison>();
  vi.spyOn(dashboardApi, 'comparison').mockReturnValueOnce(latest.promise);
  const view = renderHook(useDashboardPanels, { initialProps: query });
  await act(async () => {});
  act(() => window.dispatchEvent(new Event('focus')));
  view.rerender({ ...query, mode: 'positive' });
  expect(view.result.current.comparison.data).toBeUndefined();
  expect(view.result.current.margin_comparison.data).toBe(first.margin_comparison);
  const local = snapshot(3).comparison;
  await act(async () => latest.resolve(local));
  await act(async () => poll.resolve(snapshot(2)));
  expect(view.result.current.comparison.data).toBe(local);
  expect(view.result.current.margin_comparison.data?.project_ids).toEqual([2]);
});

it('re-reads trend with the new pm_id when top PM filter changes and passes pm_id on local grain edits', async () => {
  const read = vi.spyOn(dashboardApi, 'read').mockResolvedValueOnce(snapshot(1)).mockResolvedValueOnce(snapshot(2));
  const trend = vi.spyOn(dashboardApi, 'trend').mockResolvedValueOnce(snapshot(2).trend!);
  const view = renderHook(useDashboardPanels, { initialProps: query });
  await act(async () => {});
  expect(view.result.current.trend.data?.project_ids).toEqual([1]);

  view.rerender({ ...query, pm_id: 8 });
  await act(async () => {});
  expect(read).toHaveBeenCalledTimes(2);
  expect(read.mock.lastCall?.[0]).toMatchObject({ pm_id: 8 });
  expect(read.mock.lastCall?.[0].include_trend).not.toBe(false);
  expect(view.result.current.trend.data?.project_ids).toEqual([2]);

  view.rerender({ ...query, pm_id: 8, granularity: 'week' });
  await act(async () => {});
  expect(read).toHaveBeenCalledTimes(2);
  expect(trend).toHaveBeenCalledTimes(1);
  expect(trend.mock.calls[0][0]).toMatchObject({ pm_id: 8, granularity: 'week' });
});

it('aborts an obsolete pending trend when top scope changes without a pinned trend subset', async () => {
  const read = vi.spyOn(dashboardApi, 'read').mockResolvedValueOnce(snapshot(1)).mockResolvedValueOnce(snapshot(3));
  const pending = deferred<Awaited<ReturnType<typeof dashboardApi.trend>>>();
  const trend = vi.spyOn(dashboardApi, 'trend').mockReturnValue(pending.promise);
  const view = renderHook(useDashboardPanels, { initialProps: query });
  await act(async () => {});
  view.rerender({ ...query, granularity: 'week' });
  view.rerender({ ...query, granularity: 'week', project_ids: '3' });
  expect(read.mock.lastCall?.[0]).toMatchObject({ project_ids: '3', granularity: 'week' });
  expect(read.mock.lastCall?.[0].include_trend).not.toBe(false);
  expect(trend.mock.calls[0][1].aborted).toBe(true);
  await act(async () => pending.resolve(snapshot(99).trend!));
  expect(view.result.current.trend.data?.project_ids).toEqual([3]);
});

it('keeps a matching pinned pending trend alive across a top-level project change', async () => {
  const read = vi.spyOn(dashboardApi, 'read').mockResolvedValue(snapshot(1));
  const pending = deferred<Awaited<ReturnType<typeof dashboardApi.trend>>>();
  const trend = vi.spyOn(dashboardApi, 'trend').mockReturnValue(pending.promise);
  const view = renderHook(useDashboardPanels, { initialProps: { ...query, trend_project_ids: '3' } });
  await act(async () => {});
  view.rerender({ ...query, trend_project_ids: '3', granularity: 'week' });
  view.rerender({ ...query, trend_project_ids: '3', granularity: 'week', project_ids: '3' });
  expect(read.mock.lastCall?.[0]).toMatchObject({ project_ids: '3', trend_project_ids: '3', include_trend: false });
  expect(trend.mock.calls).toHaveLength(1);
  expect(trend.mock.calls[0][1].aborted).toBe(false);
  await act(async () => pending.resolve(snapshot(3).trend!));
  expect(view.result.current.trend.data?.project_ids).toEqual([3]);
});

it('settles the retained trend when its background aggregate is aborted by a scope change keeping the same pinned trend', async () => {
  const previous = snapshot(1);
  const obsolete = deferred<Aggregate>();
  const read = vi.spyOn(dashboardApi, 'read').mockResolvedValueOnce(previous).mockReturnValueOnce(obsolete.promise).mockResolvedValue(snapshot(2));
  const view = renderHook(useDashboardPanels, { initialProps: { ...query, trend_project_ids: '1' } });
  await act(async () => {});
  act(() => window.dispatchEvent(new Event('focus')));
  view.rerender({ ...query, trend_project_ids: '1', project_ids: '1' });
  await act(async () => {});
  expect(read.mock.calls[1][1].aborted).toBe(true);
  expect(view.result.current.trend.loading).toBe(false);
  await act(async () => obsolete.resolve(snapshot(99)));
  expect(view.result.current.trend.data).toBe(previous.trend);
});

it('clears the current scope when a retained, pinned trend loses authorization', async () => {
  const read = vi.spyOn(dashboardApi, 'read').mockResolvedValue(snapshot(1));
  const checkPermission = deferred<void>();
  vi.spyOn(dashboardApi, 'trend').mockImplementation(async () => {
    await checkPermission.promise;
    throw new ApiError(403, '范围已不可访问');
  });
  const view = renderHook(useDashboardPanels, { initialProps: { ...query, trend_project_ids: '1' } });
  await act(async () => {});
  view.rerender({ ...query, trend_project_ids: '1', granularity: 'week' });
  view.rerender({ ...query, trend_project_ids: '1', granularity: 'week', project_ids: '1' });
  await act(async () => checkPermission.resolve());
  expect(view.result.current.error?.message).toBe('范围已不可访问');
  expect(view.result.current.data).toBeUndefined();
  expect(view.result.current.comparison.data).toBeUndefined();
  const count = read.mock.calls.length;
  act(() => window.dispatchEvent(new CustomEvent(PERMISSIONS_CHANGED_EVENT, { detail: { reason: 'access-denied' } })));
  act(() => window.dispatchEvent(new Event('focus')));
  expect(read).toHaveBeenCalledTimes(count);
  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(read).toHaveBeenCalledTimes(count + 1);
  expect(view.result.current.comparison.data?.project_ids).toEqual([1]);
});

it('retains successful dashboard data through focus refresh and ordinary errors', async () => {
  const first = snapshot(1);
  const failed = deferred<Aggregate>();
  const read = vi.spyOn(dashboardApi, 'read').mockResolvedValueOnce(first).mockReturnValueOnce(failed.promise);
  const view = renderHook(useDashboardPanels, { initialProps: query });
  await act(async () => {});
  expect(view.result.current.data?.summary).toBe(first.summary);
  act(() => window.dispatchEvent(new Event('focus')));
  await act(async () => failed.reject(new Error('网络暂时不可用')));
  expect(read).toHaveBeenCalledTimes(2);
  expect(view.result.current.data?.summary).toBe(first.summary);
  expect(view.result.current.error?.message).toBe('网络暂时不可用');
});

it('clears data on permission invalidation and does not revive access-denied on focus or poll', async () => {
  const first = snapshot(1);
  const read = vi.spyOn(dashboardApi, 'read').mockResolvedValue(first);
  const view = renderHook(useDashboardPanels, { initialProps: query });
  await act(async () => {});
  act(() => window.dispatchEvent(new CustomEvent(PERMISSIONS_CHANGED_EVENT, { detail: { reason: 'access-denied' } })));
  expect(view.result.current.data).toBeUndefined();
  const count = read.mock.calls.length;
  act(() => window.dispatchEvent(new Event('focus')));
  expect(read).toHaveBeenCalledTimes(count);
});
