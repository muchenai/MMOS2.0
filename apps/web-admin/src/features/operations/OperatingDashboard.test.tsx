import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { Schema } from '../projects/api';
import { OperatingDashboard } from './OperatingDashboard';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
// Canvas layout is unavailable in jsdom; the real dashboard tables expose the same rows.
vi.mock('./OperatingChart', () => ({ OperatingChart: () => null }));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}
const metric = (value: string): Schema['OperatingMetric'] => ({ value, complete: true, confirmed: true, issues: [], missing_project_count: 0, subtotal: value });
const totals: Schema['OperatingTotals'] = { value: metric('12345'), cost: metric('2345'), profit: metric('10000'), margin: metric('0.81') };
const period = { start: '2026-10-23', end: '2026-10-29' };
const summary: Schema['OperatingSummaryOut'] = { source_issue_project_count: 0, totals, period, project_count: 3, quick: { day: totals, week: totals, month: totals }, computed_at: null, issues: [], incomplete_project_count: 0, unconfirmed_project_count: 0, unconfirmed_week_count: 0 };
const comparison: Schema['OperatingAmountComparison'] = { color: 'green', label: '增长', percent: '20', includes_unconfirmed: false, reasons: [], status: 'available', display_difference: '2000', raw_difference: '2000', change: 'increase', direction: 'up' };
const periods: Schema['OperatingPeriodComparisonOut'] = { excluded_source_project_count: 0, current: totals, previous: totals, metrics: { value: comparison, cost: comparison, profit: comparison }, periods: { current_range: period, previous_range: { start: '2026-10-16', end: '2026-10-22' }, query_range: period, comparison_status: 'ready', is_fallback: false, through_yesterday: false, reason: null } };
const projects = [
  { id: 1, name: '项目甲', code: 'P1', pm_id: 10, pm_name: '经理' },
  { id: 2, name: '项目乙', code: 'P2', pm_id: 10, pm_name: '经理' },
  { id: 3, name: '项目丙', code: 'P3', pm_id: 10, pm_name: '经理' },
];
const query = { kind: 'week', selected_date: '2026-10-23' };
type Options = { signal: AbortSignal; params?: { query?: { mode?: string; selected_project_ids?: string } } };
const ok = (data: unknown) => ({ response: new Response(), data });
const denied = (status: number) => ({ response: new Response(null, { status }), error: { detail: '范围已不可访问' } });
function respond(path: string, options: Options) {
  if (path.endsWith('/summary')) return ok(summary);
  if (path.endsWith('/comparison-periods')) return ok(periods);
  if (path.endsWith('/trend')) return ok({ points: [], project_ids: [] });
  if (path.endsWith('/comparison')) {
    const ids = options.params?.query?.selected_project_ids?.split(',').map(Number) ?? [1];
    const items: Schema['OperatingComparisonItem'][] = projects.filter(p => ids.includes(p.id)).map(p => ({ project_id: p.id, project_name: p.name, value: '12345', cost: '2345', profit: '10000', margin: '0.81', metrics: totals }));
    return ok({ items, project_ids: ids, mode: options.params?.query?.mode ?? 'default' } satisfies Schema['OperatingComparisonOut']);
  }
  throw new Error(`Unexpected request ${path}`);
}
beforeEach(() => { get.mockReset().mockImplementation(async (path: string, options: Options) => respond(path, options)); });
afterEach(() => vi.useRealTimers());
const panel = (title: string) => within(screen.getByText(title).closest('.ant-card') as HTMLElement);
const comparisonCalls = () => get.mock.calls.filter(([path]) => (path as string).endsWith('/comparison'));

it('renders KPI and quick totals before the slower comparison periods finish', async () => {
  const pending = deferred<ReturnType<typeof ok>>();
  get.mockImplementation(async (path: string, options: Options) => path.endsWith('/comparison-periods') ? pending.promise : respond(path, options));
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  expect(await screen.findByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  expect(screen.getByText('统计项目：3 个')).toBeVisible();
  expect(screen.getAllByRole('button', { name: /环比：正在读取/ })).toHaveLength(3);
  expect(screen.getAllByRole('button', { name: /环比：正在读取/ })[0]).toBeDisabled();
  await act(async () => { pending.resolve(ok(periods)); });
  expect(screen.getAllByRole('button', { name: '环比：增长 20%' })).toHaveLength(3);
});

it('keeps available KPI totals when only comparison periods fail transiently', async () => {
  get.mockImplementation(async (path: string, options: Options) => {
    if (path.endsWith('/comparison-periods')) throw new Error('环比网络中断');
    return respond(path, options);
  });
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  expect(await screen.findByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  expect(screen.getByText('环比网络中断')).toBeVisible();
  expect(screen.getAllByRole('button', { name: /环比：数据未更新/ })).toHaveLength(3);
});

it('aborts pending periods when summary access is denied and ignores a late successful response', async () => {
  const pending = deferred<ReturnType<typeof ok>>();
  get.mockImplementation(async (path: string, options: Options) => {
    if (path.endsWith('/summary')) return denied(401);
    if (path.endsWith('/comparison-periods')) return pending.promise;
    return respond(path, options);
  });
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await screen.findByText('范围已不可访问');
  const periodsCall = get.mock.calls.find(([path]) => (path as string).endsWith('/comparison-periods'))!;
  expect(periodsCall[1].signal.aborted).toBe(true);
  await act(async () => { pending.resolve(ok(periods)); });
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /环比：增长/ })).not.toBeInTheDocument();
});

it('invalidates both shared chart views when the query changes and ignores the old response', async () => {
  const old = deferred<ReturnType<typeof ok>>();
  const current = deferred<ReturnType<typeof ok>>();
  let calls = 0;
  get.mockImplementation(async (path: string, options: Options) => path.endsWith('/comparison') ? (++calls === 1 ? old.promise : current.promise) : respond(path, options));
  const { rerender } = render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await screen.findByText('统计项目：3 个');
  const oldSignal = comparisonCalls()[0][1].signal as AbortSignal;
  rerender(<OperatingDashboard query={{ ...query, project_ids: '2' }} projects={projects} isFinance navigate={vi.fn()} />);
  expect(oldSignal.aborted).toBe(true);
  await act(async () => { old.resolve(respond('/comparison', { signal: oldSignal })); });
  expect(screen.queryByRole('button', { name: '项目甲' })).not.toBeInTheDocument();
  await act(async () => { current.resolve(respond('/comparison', { signal: new AbortController().signal, params: { query: { selected_project_ids: '2' } } })); });
  expect(screen.getAllByRole('button', { name: '项目乙' })).toHaveLength(2);
  expect(comparisonCalls()).toHaveLength(2);
});

it.each([401, 403, 404])('revokes both summary reads after a periods %i and retries both explicitly', async status => {
  vi.useFakeTimers();
  let rejectPeriods = false;
  get.mockImplementation(async (path: string, options: Options) => path.endsWith('/comparison-periods') && rejectPeriods ? denied(status) : respond(path, options));
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await act(async () => {});
  expect(screen.getByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  rejectPeriods = true;
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  expect(screen.getByText('范围已不可访问')).toBeVisible();
  const calls = get.mock.calls.filter(([path]) => /\/(summary|comparison-periods)$/.test(path)).length;
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); window.dispatchEvent(new Event('focus')); });
  expect(get.mock.calls.filter(([path]) => /\/(summary|comparison-periods)$/.test(path))).toHaveLength(calls);
  rejectPeriods = false;
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /重\s*试/ })); });
  expect(screen.getByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  expect(screen.queryByText('范围已不可访问')).not.toBeInTheDocument();
});

it('shares the default comparison but preserves each chart’s custom project selection', async () => {
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await waitFor(() => expect(screen.getAllByRole('button', { name: '项目甲' })).toHaveLength(2));
  expect(comparisonCalls()).toHaveLength(1);
  fireEvent.click(panel('项目金额对比').getByRole('button', { name: '配置项目' }));
  let dialog = within(screen.getByRole('dialog'));
  fireEvent.click(dialog.getByRole('button', { name: /清\s*空/ }));
  fireEvent.click(dialog.getByRole('checkbox', { name: /项目乙/ }));
  fireEvent.click(dialog.getByRole('button', { name: /应\s*用/ }));
  await waitFor(() => expect(panel('项目金额对比').getByRole('button', { name: '项目乙' })).toBeVisible());
  expect(panel('项目利润率对比').getByRole('button', { name: '项目甲' })).toBeVisible();
  expect(comparisonCalls()).toHaveLength(2);
  expect(comparisonCalls()[1][1].params.query).toEqual({ ...query, mode: 'custom', selected_project_ids: '2' });
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  fireEvent.click(panel('项目利润率对比').getByRole('button', { name: '配置项目' }));
  dialog = within(screen.getByRole('dialog'));
  fireEvent.click(dialog.getByRole('button', { name: /清\s*空/ }));
  fireEvent.click(dialog.getByRole('checkbox', { name: /项目丙/ }));
  fireEvent.click(dialog.getByRole('button', { name: /应\s*用/ }));
  await waitFor(() => expect(panel('项目利润率对比').getByRole('button', { name: '项目丙' })).toBeVisible());
  expect(panel('项目金额对比').getByRole('button', { name: '项目乙' })).toBeVisible();
  expect(comparisonCalls()).toHaveLength(3);
  expect(comparisonCalls()[2][1].params.query).toEqual({ ...query, mode: 'custom', selected_project_ids: '3' });
});

it('shares matching non-default comparison queries and stops unused default polling', async () => {
  vi.useFakeTimers();
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await act(async () => {});
  await act(async () => { fireEvent.click(panel('项目金额对比').getByRole('radio', { name: '仅正值' })); });
  await act(async () => { fireEvent.click(panel('项目利润率对比').getByRole('radio', { name: '仅正值' })); });
  expect(screen.getAllByRole('button', { name: '项目甲' })).toHaveLength(2);
  expect(comparisonCalls()).toHaveLength(2);
  await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
  expect(comparisonCalls()).toHaveLength(3);
  expect(comparisonCalls()[2][1].params.query).toEqual({ ...query, mode: 'positive' });
});


it('keeps available comparisons with a separate empty-source warning', async () => {
  get.mockImplementation(async (path: string, options: Options) => {
    if (path.endsWith('/explanations')) return ok({ period, total: 0, items: [], matching_project_count: 0, checked_at: '2026-11-04T00:00:00Z' });
    if (path.endsWith('/summary')) return ok({ ...summary, source_issue_project_count: 2 });
    if (path.endsWith('/comparison-periods')) return ok({ ...periods, excluded_source_project_count: 3 });
    return respond(path, options);
  });
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  expect(await screen.findByText('2个项目暂无实际数据，未纳入金额统计')).toBeVisible();
  expect(screen.getByRole('button', { name: '查看来源异常' })).toBeVisible();
  expect(screen.getAllByRole('button', { name: '环比：增长 20%' })).toHaveLength(3);
  fireEvent.click(screen.getAllByRole('button', { name: '环比：增长 20%' })[0]);
  fireEvent.click(await screen.findByRole('button', { name: '查看上期数据问题' }));
  await waitFor(() => expect(get.mock.calls.some(([path, options]) =>
    path.endsWith('/explanations') && options.params.query.kind === 'custom'
    && options.params.query.selected_date === '2026-10-16'
    && options.params.query.custom_end === '2026-10-22'
  )).toBe(true));
});
