import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { Schema } from '../projects/api';
import { OperatingDashboard } from './OperatingDashboard';
import WeeklyGroupTotals from './WeeklyGroupTotals';

const { get, drawChart } = vi.hoisted(() => ({ get: vi.fn(), drawChart: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
vi.mock('echarts/core', () => ({
  use: vi.fn(),
  init: (node: HTMLElement) => ({
    setOption: (option: unknown) => drawChart(node.getAttribute('aria-label'), option),
    on: (event: string, listener: (point: { name: string; dataIndex: number }) => void) => {
      if (event === 'click') node.onclick = () => listener({ name: '项目甲', dataIndex: 0 });
    },
    resize: vi.fn(), dispose: () => { node.onclick = null; },
  }),
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}
const metric = (value: string): Schema['OperatingMetric'] => ({ permitted: true, value, complete: true, confirmed: true, issues: [], missing_project_count: 0, subtotal: value });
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
type Options = { signal: AbortSignal; params?: { query?: { mode?: string; selected_project_ids?: string; margin_mode?: string; margin_selected_project_ids?: string; project_ids?: string; trend_project_ids?: string; include_trend?: boolean } } };
const ok = (data: unknown) => ({ response: new Response(), data });
const denied = (status: number) => ({ response: new Response(null, { status }), error: { detail: '范围已不可访问' } });
function comparisonResult(mode = 'default', selected?: string, scope?: string): Schema['OperatingComparisonOut'] {
  const ids = (selected ?? scope)?.split(',').filter(Boolean).map(Number) ?? [1];
  const items = projects.filter(p => ids.includes(p.id)).map(p => ({ project_id: p.id, project_name: p.name, value: '12345', cost: '2345', profit: '10000', margin: '0.81', metrics: totals }));
  return { items, project_ids: ids, mode, ranking_permitted: true };
}
function respond(path: string, options: Options) {
  const q = options.params?.query;
  const points = [{ ...period, value: '12345', cost: '2345', profit: '10000', complete: true, metrics: totals }];
  const trendIds = path.endsWith('/trend') ? q?.project_ids : q?.trend_project_ids;
  const trend = { points, project_ids: trendIds?.split(',').filter(Boolean).map(Number) ?? [1, 2, 3] };
  if (path.endsWith('/trend')) return ok(trend);
  if (path.endsWith('/comparison')) return ok(comparisonResult(q?.mode, q?.selected_project_ids, q?.project_ids));
  if (!path.endsWith('/dashboard/read')) throw new Error(`Unexpected request ${path}`);
  return ok({
    summary, periods, trend: q?.include_trend === false ? null : trend,
    comparison: comparisonResult(q?.mode, q?.selected_project_ids, q?.project_ids),
    margin_comparison: comparisonResult(q?.margin_mode, q?.margin_selected_project_ids, q?.project_ids),
  } satisfies Schema['OperatingDashboardOut']);
}
beforeEach(() => {
  drawChart.mockClear();
  get.mockReset().mockImplementation(async (path: string, options: Options) => respond(path, options));
});
afterEach(() => vi.useRealTimers());
const panel = (title: string) => within(screen.getByText(title).closest('.ant-card') as HTMLElement);
const calls = (endpoint: string) => get.mock.calls.filter(([path]) => (path as string).endsWith('/' + endpoint));
const readCalls = () => calls('dashboard/read');
const trendTitle = '项目产值、理论成本与利润趋势';
const trendDraws = () => drawChart.mock.calls.filter(([title]) => title === trendTitle);

function openPicker(title: string) {
  fireEvent.click(panel(title).getByRole('button', { name: title === '经营趋势' ? '配置趋势项目' : '配置项目' }));
  return within(screen.getByRole('dialog'));
}

async function closePicker(action: 'apply' | 'cancel') {
  const dialog = within(screen.getByRole('dialog'));
  fireEvent.click(dialog.getByRole('button', { name: action === 'apply' ? /应\s*用/ : /取\s*消/ }));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
}

it('keeps the exact member when a ranked group row only counts that member', async () => {
  const navigate = vi.fn();
  const members = projects.slice(0, 2).map(project => ({ ...project, group_id: 7 }));
  get.mockImplementation(async (path: string, options: Options) => {
    const data = respond(path, options).data as Schema['OperatingDashboardOut'];
    const groupRow = { ...data.comparison.items[0], project_id: 7, project_name: '联合组' };
    const ranked = { ...data.comparison, project_ids: [7], items: [groupRow] };
    return ok({ ...data, comparison: ranked, margin_comparison: ranked });
  });
  render(<OperatingDashboard query={{ ...query, project_ids: '2', pm_id: 10 }} projects={members} isFinance navigate={navigate} />);
  for (const title of ['项目金额对比', '项目利润率对比']) {
    fireEvent.click(await panel(title).findByRole('button', { name: '联合组' }));
    fireEvent.click(panel(title).getByRole('img', { name: title }));
  }
  const expected = `/workbench?tab=reports&start=${period.start}&end=${period.end}&project=2&pm=10`;
  expect(navigate.mock.calls).toEqual([[expected], [expected], [expected], [expected]]);
});

it('opens the group from ranked bars and table rows, and the member from a custom comparison', async () => {
  const navigate = vi.fn();
  const members = projects.slice(0, 2).map(project => ({ ...project, group_id: 1 }));
  render(<OperatingDashboard query={{ ...query, group_ids: '1', pm_id: 10 }} projects={members} isFinance navigate={navigate} />);
  const title = '项目金额对比';
  const clickBoth = async (scope: 'group' | 'project') => {
    navigate.mockClear();
    fireEvent.click(await panel(title).findByRole('button', { name: '项目甲' }));
    fireEvent.click(panel(title).getByRole('img', { name: title }));
    const expected = `/workbench?tab=reports&start=${period.start}&end=${period.end}&${scope}=1&pm=10`;
    expect(navigate.mock.calls).toEqual([[expected], [expected]]);
  };
  await clickBoth('group');
  fireEvent.click(panel(title).getByRole('radio', { name: '自选' }));
  await closePicker('apply');
  await clickBoth('project');
});

it('uses one consolidated read for each 15 second dashboard refresh', async () => {
  vi.useFakeTimers();
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await act(async () => {});
  expect(get.mock.calls.map(([path]) => path)).toEqual(['/api/v1/annotation-projects/operations/dashboard/read']);
  expect(screen.getByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  expect(screen.getAllByRole('button', { name: '环比：增长 20%' })).toHaveLength(3);
  await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
  expect(get.mock.calls).toHaveLength(2);
});

it('labels retained snapshots on the KPI, ranking and weekly total without disclosing forbidden ranges', async () => {
  const span = { project_id: 5, start: '2026-10-24', end: '2026-10-25', computed_at: '2026-10-26T01:02:00Z' };
  const marked = { ...totals, value: { ...totals.value, stale_ranges: [span] }, cost: { ...totals.cost, permitted: false, stale_ranges: [{ ...span, project_id: 999 }] } };
  get.mockImplementation(async (path: string, options: Options) => {
    if (path.endsWith('/weekly-groups')) return ok({ total: 1, items: [{ week_start: period.start, week_end: period.end, totals: marked, groups: [] }] });
    const data = respond(path, options).data as Schema['OperatingDashboardOut'];
    return ok({ ...data, summary: { ...summary, totals: marked }, comparison: { ...data.comparison, ranked_groups: [{ group_id: 5, group_name: '甲组', rank: 1, metrics: marked, members: [] }] } });
  });
  render(<><OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} /><WeeklyGroupTotals navigate={vi.fn()} /></>);
  const label = '重算失败，沿用上次结果';
  await waitFor(() => expect(screen.getAllByText(label)).toHaveLength(3));
  for (const notice of screen.getAllByText(label)) {
    fireEvent.click(notice);
    expect(within(notice.parentElement!).getByText(/项目 #5：2026-10-24 至 2026-10-25；上次计算：2026-10-26 09:02/)).toBeVisible();
  }
  expect(screen.queryByText(/项目 #999/)).not.toBeInTheDocument();
});

it('keeps the last successful dashboard on transient refresh failure', async () => {
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  get.mockRejectedValueOnce(new Error('网络中断'));
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  expect(screen.getByText('网络中断')).toBeVisible();
  expect(screen.getByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  expect(screen.getAllByRole('button', { name: '项目甲' })).toHaveLength(2);
  expect(screen.getAllByRole('button', { name: /环比：数据未更新/ })).toHaveLength(3);
});

it('invalidates every panel on filter changes and ignores the aborted old response', async () => {
  const old = deferred<ReturnType<typeof ok>>();
  const current = deferred<ReturnType<typeof ok>>();
  get.mockImplementationOnce(() => old.promise).mockImplementationOnce(() => current.promise);
  const { rerender } = render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  const oldSignal = readCalls()[0][1].signal as AbortSignal;
  rerender(<OperatingDashboard query={{ ...query, project_ids: '2' }} projects={projects} isFinance navigate={vi.fn()} />);
  expect(oldSignal.aborted).toBe(true);
  await act(async () => { old.resolve(respond('/dashboard/read', { signal: oldSignal })); });
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '项目甲' })).not.toBeInTheDocument();
  await act(async () => { current.resolve(respond('/dashboard/read', { signal: new AbortController().signal, params: { query: { project_ids: '2' } } })); });
  expect(screen.getAllByRole('button', { name: '项目乙' })).toHaveLength(2);
  expect(readCalls()).toHaveLength(2);
});

it.each([401, 403, 404])('revokes every financial panel on %i and only retries explicitly', async status => {
  vi.useFakeTimers();
  let rejectRead = false;
  get.mockImplementation(async (path: string, options: Options) => rejectRead ? denied(status) : respond(path, options));
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await act(async () => {});
  expect(screen.getByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  rejectRead = true;
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '项目甲' })).not.toBeInTheDocument();
  expect(screen.getByText('范围已不可访问')).toBeVisible();
  const calls = readCalls().length;
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); window.dispatchEvent(new Event('focus')); });
  expect(readCalls()).toHaveLength(calls);
  rejectRead = false;
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /重\s*试/ })); });
  expect(screen.getByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  expect(screen.queryByText('范围已不可访问')).not.toBeInTheDocument();
});

it('reads each comparison independently and uses both applied selections for date changes and polling', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
  const { rerender } = render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await waitFor(() => expect(screen.getAllByRole('button', { name: '项目甲' })).toHaveLength(2));
  const amount = openPicker('项目金额对比');
  fireEvent.click(amount.getByRole('button', { name: /清\s*空/ }));
  fireEvent.click(amount.getByRole('checkbox', { name: /项目乙/ }));
  await closePicker('apply');
  expect(await panel('项目金额对比').findByRole('button', { name: '项目乙' })).toBeVisible();
  expect(panel('项目利润率对比').getByRole('button', { name: '项目甲' })).toBeVisible();
  const margin = openPicker('项目利润率对比');
  fireEvent.click(margin.getByRole('button', { name: /清\s*空/ }));
  fireEvent.click(margin.getByRole('checkbox', { name: /项目丙/ }));
  await closePicker('apply');
  expect(await panel('项目利润率对比').findByRole('button', { name: '项目丙' })).toBeVisible();
  expect(panel('项目金额对比').getByRole('button', { name: '项目乙' })).toBeVisible();
  const local = calls('comparison').map(([, options]) => options.params.query);
  expect(local).toHaveLength(2);
  expect(local[0]).toMatchObject({ ...query, mode: 'custom', selected_project_ids: '2' });
  expect(local[0].metric).not.toBe('margin');
  expect(local[1]).toMatchObject({ ...query, mode: 'custom', selected_project_ids: '3', metric: 'margin' });
  expect(get).toHaveBeenCalledTimes(3);
  const nextQuery = { ...query, selected_date: '2026-11-06' };
  rerender(<OperatingDashboard query={nextQuery} projects={projects} isFinance navigate={vi.fn()} />);
  await act(async () => {});
  await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
  expect(get).toHaveBeenCalledTimes(5);
  expect(readCalls()).toHaveLength(3);
  for (const [, options] of readCalls().slice(1)) {
    expect(options.params.query).toMatchObject({ ...nextQuery, mode: 'custom', selected_project_ids: '2', margin_mode: 'custom', margin_selected_project_ids: '3' });
    expect(options.params.query.include_trend).not.toBe(false);
  }
});

it('keeps the summary, amount and trend visible while a margin read is pending, without redrawing the trend', async () => {
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  const overview = await screen.findByRole('table', { name: '当日当周当月经营概览' });
  const trend = screen.getByRole('img', { name: trendTitle });
  const draws = trendDraws().length;
  expect(draws).toBeGreaterThan(0);
  const pending = deferred<ReturnType<typeof ok>>();
  get.mockImplementationOnce(() => pending.promise);
  fireEvent.click(panel('项目利润率对比').getByRole('radio', { name: '仅正值' }));
  expect(calls('comparison')).toHaveLength(1);
  expect(calls('comparison')[0][1].params.query).toMatchObject({ metric: 'margin', mode: 'positive' });
  expect(overview).toBeVisible();
  expect(trend).toBeVisible();
  expect(panel('项目金额对比').getByRole('button', { name: '项目甲' })).toBeVisible();
  await act(async () => { pending.resolve(ok(comparisonResult('positive', '3'))); });
  expect(panel('项目利润率对比').getByRole('button', { name: '项目丙' })).toBeVisible();
  expect(trendDraws()).toHaveLength(draws);
  expect(get).toHaveBeenCalledTimes(2);
});

it('scopes trend picker and local trend reads to the top PM filter, and polls with the latest grain', async () => {
  const scopedProjects = projects.map(project => project.id === 3 ? { ...project, pm_id: 20, pm_name: '经理乙' } : project);
  const scoped = { ...query, pm_id: 10 };
  render(<OperatingDashboard query={scoped} projects={scopedProjects} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  expect(panel('经营趋势').getByText('跟随顶部筛选范围：2 个项目')).toBeVisible();
  const dialog = openPicker('经营趋势');
  expect(dialog.queryByRole('checkbox', { name: /项目丙/ })).not.toBeInTheDocument();
  fireEvent.click(dialog.getByRole('button', { name: /清\s*空/ }));
  fireEvent.click(dialog.getByRole('checkbox', { name: /项目乙/ }));
  await closePicker('apply');
  await act(async () => { fireEvent.click(panel('经营趋势').getByRole('radio', { name: '周' })); });
  expect(calls('trend').map(([, options]) => options.params.query)).toEqual([
    { ...query, pm_id: 10, project_ids: '2', granularity: 'day' },
    { ...query, pm_id: 10, project_ids: '2', granularity: 'week' },
  ]);
  expect(get).toHaveBeenCalledTimes(3);
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  expect(readCalls()).toHaveLength(2);
  expect(readCalls()[1][1].params.query).toMatchObject({ ...scoped, trend_project_ids: '2', granularity: 'week' });
  expect(readCalls()[1][1].params.query.include_trend).not.toBe(false);
});

it.each(['经营趋势', '项目金额对比', '项目利润率对比'])('dismisses cancelled and unchanged picker edits for %s without reading', async title => {
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  const dialog = openPicker(title);
  fireEvent.click(dialog.getByRole('button', { name: /清\s*空/ }));
  await closePicker('cancel');
  const reopened = openPicker(title);
  expect(reopened.getByRole('checkbox', { name: /项目甲/ })).toBeChecked();
  await closePicker('apply');
  expect(get).toHaveBeenCalledTimes(1);
});

it('updates the operating trend chart when filtering by project manager and lets custom selection reset to top scope', async () => {
  const scopedProjects = projects.map(project => project.id === 2 ? { ...project, pm_id: 20, pm_name: '经理乙' } : project);
  const { rerender } = render(<OperatingDashboard query={query} projects={scopedProjects} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  const initialDraws = trendDraws().length;

  rerender(<OperatingDashboard query={{ ...query, pm_id: 20 }} projects={scopedProjects} isFinance navigate={vi.fn()} />);
  await waitFor(() => expect(readCalls()).toHaveLength(2));
  expect(readCalls()[1][1].params.query).toMatchObject({ ...query, pm_id: 20 });
  expect(readCalls()[1][1].params.query.include_trend).not.toBe(false);
  expect(panel('经营趋势').getByText('跟随顶部筛选范围：1 个项目')).toBeVisible();
  expect(trendDraws().length).toBeGreaterThan(initialDraws);

  // Return to all PMs, pick a subset [1], then switch to PM 20 -> clipped to 0 with reset button
  rerender(<OperatingDashboard query={query} projects={scopedProjects} isFinance navigate={vi.fn()} />);
  await waitFor(() => expect(readCalls()).toHaveLength(3));
  const picker = openPicker('经营趋势');
  fireEvent.click(picker.getByRole('button', { name: /清\s*空/ }));
  fireEvent.click(picker.getByRole('checkbox', { name: /项目甲/ }));
  await closePicker('apply');
  expect(calls('trend').at(-1)?.[1].params.query).toMatchObject({ project_ids: '1' });

  rerender(<OperatingDashboard query={{ ...query, pm_id: 20 }} projects={scopedProjects} isFinance navigate={vi.fn()} />);
  await waitFor(() => expect(readCalls()).toHaveLength(4));
  expect(readCalls()[3][1].params.query).toMatchObject({ pm_id: 20, trend_project_ids: '' });
  expect(panel('经营趋势').getByText('顶部范围已变化，趋势图仅保留范围内 0 个自选项目')).toBeVisible();

  fireEvent.click(panel('经营趋势').getByRole('button', { name: '恢复跟随顶部' }));
  await waitFor(() => expect(calls('trend').at(-1)?.[1].params.query).toMatchObject({ pm_id: 20 }));
  expect(calls('trend').at(-1)?.[1].params.query.project_ids).toBeUndefined();
  expect(panel('经营趋势').getByText('跟随顶部筛选范围：1 个项目')).toBeVisible();
});

it.each([
  { scope: { project_ids: '2' }, amountIds: '2', marginIds: '' },
  { scope: { pm_id: 20 }, amountIds: '2', marginIds: '' },
  { scope: { project_ids: '3' }, amountIds: '', marginIds: '3' },
])('uses the intersection for $scope, refreshes trend with top scope, and restores both custom selections when the scope widens', async ({ scope, amountIds, marginIds }) => {
  const candidates = projects.map(project => project.id === 2 ? { ...project, pm_id: 20 } : project);
  const { rerender } = render(<OperatingDashboard query={query} projects={candidates} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  fireEvent.click(openPicker('项目金额对比').getByRole('checkbox', { name: /项目乙/ }));
  await closePicker('apply');
  fireEvent.click(openPicker('项目利润率对比').getByRole('checkbox', { name: /项目丙/ }));
  await closePicker('apply');
  expect(calls('comparison').map(([, options]) => options.params.query.selected_project_ids)).toEqual(['1,2', '1,3']);
  const draws = trendDraws().length;
  expect(draws).toBeGreaterThan(0);
  rerender(<OperatingDashboard query={{ ...query, ...scope }} projects={candidates} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  expect(readCalls()).toHaveLength(2);
  expect(readCalls()[1][1].params.query).toMatchObject({
    ...query, ...scope, mode: 'custom', selected_project_ids: amountIds, margin_mode: 'custom', margin_selected_project_ids: marginIds,
  });
  expect(readCalls()[1][1].params.query.include_trend).not.toBe(false);
  expect(screen.getByText('顶部范围已变化，对比图仅保留仍在范围内的自选项目。')).toBeVisible();
  expect(trendDraws().length).toBeGreaterThan(draws);
  for (const [title, ids] of [['项目金额对比', amountIds], ['项目利润率对比', marginIds]]) {
    const dialog = openPicker(title);
    expect(dialog.queryByRole('checkbox', { name: /项目甲/ })).not.toBeInTheDocument();
    const checkbox = dialog.getByRole('checkbox');
    if (ids) expect(checkbox).toBeChecked();
    else expect(checkbox).not.toBeChecked();
    await closePicker('apply');
  }
  expect(get).toHaveBeenCalledTimes(4);
  rerender(<OperatingDashboard query={query} projects={candidates} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  expect(readCalls()).toHaveLength(3);
  expect(readCalls()[2][1].params.query).toMatchObject({ selected_project_ids: '1,2', margin_selected_project_ids: '1,3' });
  expect(readCalls()[2][1].params.query.include_trend).not.toBe(false);
  expect(panel('项目金额对比').getByRole('button', { name: '项目甲' })).toBeVisible();
  expect(panel('项目利润率对比').getByRole('button', { name: '项目丙' })).toBeVisible();
});

it('lets the user explicitly replace a revoked trend selection after 403 without reviving old data', async () => {
  let revoked = false;
  get.mockImplementation(async (path: string, options: Options) => revoked && options.params?.query?.trend_project_ids === '1' ? denied(403) : respond(path, options));
  const { rerender } = render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  fireEvent.click(panel('经营趋势').getByRole('button', { name: '配置趋势项目' }));
  let dialog = within(screen.getByRole('dialog'));
  fireEvent.click(dialog.getByRole('button', { name: /清\s*空/ }));
  fireEvent.click(dialog.getByRole('checkbox', { name: /项目甲/ }));
  fireEvent.click(dialog.getByRole('button', { name: /应\s*用/ }));
  await waitFor(() => expect(calls('trend')[0]?.[1].params.query.project_ids).toBe('1'));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  revoked = true;
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  await screen.findByText('范围已不可访问');
  rerender(<OperatingDashboard query={query} projects={projects.slice(1)} isFinance navigate={vi.fn()} />);
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '项目乙' })).not.toBeInTheDocument();
  fireEvent.click(panel('经营趋势').getByRole('button', { name: '配置趋势项目' }));
  dialog = within(screen.getByRole('dialog'));
  expect(dialog.queryByRole('checkbox', { name: /项目甲/ })).not.toBeInTheDocument();
  fireEvent.click(dialog.getByRole('button', { name: /清\s*空/ }));
  fireEvent.click(dialog.getByRole('checkbox', { name: /项目乙/ }));
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  fireEvent.click(dialog.getByRole('button', { name: /应\s*用/ }));
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  expect(readCalls().at(-1)![1].params.query).toMatchObject({ trend_project_ids: '2' });
  expect(screen.queryByText('范围已不可访问')).not.toBeInTheDocument();
});


it('keeps available comparisons with a separate empty-source warning', async () => {
  get.mockImplementation(async (path: string, options: Options) => {
    if (path.endsWith('/explanations')) return ok({ period, total: 0, items: [], matching_project_count: 0, checked_at: '2026-11-04T00:00:00Z' });
    const result = respond(path, options);
    return ok({ ...result.data as Schema['OperatingDashboardOut'], summary: { ...summary, source_issue_project_count: 2 }, periods: { ...periods, excluded_source_project_count: 3 } });
  });
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  const sourceHint = await screen.findByRole('button', { name: '来源待核对 2 个项目' });
  expect(screen.queryByRole('button', { name: '查看来源异常' })).not.toBeInTheDocument();
  fireEvent.mouseEnter(sourceHint);
  // jsdom has no popup alignment; browser coverage verifies visibility and pointer travel.
  await waitFor(() => expect(sourceHint).toHaveAttribute('aria-expanded', 'true'));
  expect(await screen.findByRole('button', { name: '查看来源异常' })).toBeInTheDocument();
  fireEvent.mouseLeave(sourceHint);
  expect(screen.getAllByRole('button', { name: '环比：增长 20%' })).toHaveLength(3);
  fireEvent.click(screen.getAllByRole('button', { name: '环比：增长 20%' })[0]);
  fireEvent.click(await screen.findByRole('button', { name: '查看上期数据问题' }));
  await waitFor(() => expect(get.mock.calls.some(([path, options]) =>
    path.endsWith('/explanations') && options.params.query.kind === 'custom'
    && options.params.query.selected_date === '2026-10-16'
    && options.params.query.custom_end === '2026-10-22'
  )).toBe(true));
});

it.each([
  ['来源待核对 23 个项目', '查看来源异常', 'source'],
  ['周报未提交 1 个项目', '查看未提交明细', 'unconfirmed'],
  ['数据不完整 1 个项目', '查看待核对原因', 'incomplete'],
])('opens %s details with the current filter scope', async (label, action, category) => {
  get.mockImplementation(async (path: string, options: Options) => {
    if (path.endsWith('/explanations')) return ok({ period, total: 0, items: [], matching_project_count: 0, checked_at: '2026-11-04T00:00:00Z' });
    return ok({ ...respond(path, options).data as Schema['OperatingDashboardOut'], summary: {
      ...summary, source_issue_project_count: 23, unconfirmed_project_count: 1,
      unconfirmed_week_count: 2, incomplete_project_count: 1,
    } });
  });
  const scope = { ...query, project_ids: '1', pm_id: 10 };
  render(<OperatingDashboard query={scope} projects={projects} isFinance navigate={vi.fn()} />);
  const hint = await screen.findByRole('button', { name: label });
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: action })).not.toBeInTheDocument();
  fireEvent.click(hint);
  const detail = await screen.findByRole('button', { name: action });
  expect(get.mock.calls).toHaveLength(1);
  fireEvent.click(detail);
  await waitFor(() => expect(get.mock.calls.find(([path]) => path.endsWith('/explanations'))?.[1].params.query)
    .toMatchObject({ ...scope, category }));
  expect(hint).toHaveAttribute('aria-expanded', 'false');
});

it('hides zero-count hints and keeps an unknown confirmation count distinct from zero', async () => {
  const { unmount } = render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  expect(screen.queryByRole('button', { name: /来源待核对|周报未提交|数据不完整/ })).not.toBeInTheDocument();
  unmount();
  get.mockImplementation(async (path: string, options: Options) => ok({
    ...respond(path, options).data as Schema['OperatingDashboardOut'], summary: {
      ...summary, unconfirmed_project_count: undefined,
      totals: { ...totals, value: { ...totals.value, confirmed: false } },
    },
  }));
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: '周报待确认' }));
  expect(await screen.findByText(/暂时不能确定具体数量/)).toBeInTheDocument();
});

it('removes an open data hint when dashboard permission is revoked', async () => {
  get.mockImplementation(async (path: string, options: Options) => ok({
    ...respond(path, options).data as Schema['OperatingDashboardOut'],
    summary: { ...summary, source_issue_project_count: 23 },
  }));
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: '来源待核对 23 个项目' }));
  expect(await screen.findByRole('button', { name: '查看来源异常' })).toBeInTheDocument();
  get.mockImplementation(async () => denied(403));
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  expect(screen.queryByRole('button', { name: /来源待核对/ })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '查看来源异常' })).not.toBeInTheDocument();
  expect(screen.getByRole('alert')).toHaveTextContent('范围已不可访问');
});


it.each([
  ['2026-11-04T00:30:00Z', '2026-11-04 08:30'],
  [null, '暂无计算结果时间'],
])('separates the summary period from comparison cutoff and formats %s', async (computedAt, expected) => {
  get.mockImplementation(async () => {
    return ok({
      trend: { points: [], project_ids: [] },
      comparison: comparisonResult(), margin_comparison: comparisonResult(),
      summary: { ...summary, period: { start: '2026-10-30', end: '2026-11-05' }, computed_at: computedAt },
      periods: { ...periods, periods: { ...periods.periods,
        current_range: { start: '2026-10-30', end: '2026-11-03' }, through_yesterday: true,
      } },
    });
  });
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  expect(await screen.findByText('统计范围：2026-10-30 至 2026-11-05')).toBeVisible();
  expect(screen.getByText(`参与汇总的最早计算时间（北京时间）：${expected}`)).toBeVisible();
  expect(screen.getAllByText('环比截至昨日（2026-11-03）')).toHaveLength(3);
  expect(screen.queryByText('截至昨日', { exact: true })).not.toBeInTheDocument();
});

it('distinguishes denied metrics and ranking from missing results without showing zero', async () => {
  const hidden = { ...totals.value, permitted:false, complete:false, value:null, subtotal:null };
  const hiddenTotals = { value:hidden,cost:hidden,profit:hidden,margin:hidden };
  const amount_permissions = {value:false,cost:false,profit:false};
  get.mockResolvedValue(ok({ summary:{...summary,amount_permissions,totals:hiddenTotals,quick:{day:hiddenTotals,week:hiddenTotals,month:hiddenTotals}}, periods:null,trend:{amount_permissions,points:[],project_ids:[]},comparison:{amount_permissions,ranking_permitted:false,items:[],project_ids:[],mode:'default'},margin_comparison:{amount_permissions,ranking_permitted:false,items:[],project_ids:[],mode:'default'} }));
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()}/>);
  expect((await screen.findAllByText('无权限')).length).toBeGreaterThanOrEqual(3);
  expect(screen.getByText('无利润排名查看权限')).toBeVisible();
  expect(screen.getByText('无利润率排名查看权限')).toBeVisible();
  expect(screen.getByText('无经营金额查看权限')).toBeVisible();
  expect(screen.queryByText('可计算小计')).not.toBeInTheDocument();
  expect(screen.queryByText('0.00')).not.toBeInTheDocument();
});

it('hides margin ranking for profit-only permission without hiding profit ranking', async () => {
  get.mockImplementation(async (path: string, options: Options) => {
    const response = respond(path, options);
    return ok({...response.data as Schema['OperatingDashboardOut'], margin_comparison:{...comparisonResult(),amount_permissions:{value:false,cost:false,profit:true},ranking_permitted:false}});
  });
  render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()}/>);
  expect(await screen.findByText('无利润率排名查看权限')).toBeVisible();
  expect(panel('项目金额对比').getByText('10,000.00')).toBeVisible();
  expect(panel('项目利润率对比').queryByText('81.00%')).not.toBeInTheDocument();
});

it('omits suffixes on empty metrics, renders unranked groups in Collapse, and paginates WeeklyGroupTotals', async () => {
  const emptyPartial = { permitted: true, value: null, complete: false, confirmed: false, issues: [], missing_project_count: 1, subtotal: null, scope_label: '已知小计' };
  const emptyTotals: Schema['OperatingTotals'] = { value: emptyPartial, cost: emptyPartial, profit: emptyPartial, margin: emptyPartial };
  get.mockImplementation(async (path: string, options: Options) => {
    if (path.endsWith('/weekly-groups')) {
      return ok({ total: 25, items: [{ week_start: period.start, week_end: period.end, totals: emptyTotals, groups: [] }] });
    }
    const data = respond(path, options).data as Schema['OperatingDashboardOut'];
    return ok({
      ...data,
      summary: { ...summary, company_borne_cost: emptyPartial, cost_including_company: emptyPartial, quick: { day: emptyTotals, week: emptyTotals, month: emptyTotals } },
      comparison: { ...data.comparison, ranked_groups: [], unranked: [{ group_id: 9, group_name: '待核对组', rank: null, metrics: emptyTotals, members: [], reason: 'incomplete_amount' }] },
    });
  });
  const { container } = render(<><OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} /><WeeklyGroupTotals navigate={vi.fn()} /></>);
  await screen.findByText(/公司承担理论成本/);
  expect(container.textContent).not.toContain('— 元');
  expect(container.textContent).not.toContain('— 已知小计');
  expect(container.textContent).not.toContain('—（已知小计）');
  expect(container.querySelector('details')).toBeNull();
  expect(screen.getByText('暂不参排（1 组）')).toBeVisible();
  expect(screen.getByText('共 25 个业务周')).toBeVisible();
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    '/api/v1/annotation-projects/operations/reports/weekly-groups',
    expect.objectContaining({ params: { query: expect.objectContaining({ offset: 20, limit: 20 }) } }),
  ));
});

it('requests actual totals for finance and keeps company-borne cost separate from project cost', async () => {
  get.mockImplementation(async (path: string, options: Options) => {
    const data = respond(path, options).data as Schema['OperatingDashboardOut'];
    return ok({ ...data, summary: { ...summary, actual: {
      partial: false, acceptance_net: metric('2500'), invoiced_net: metric('2000'),
      cost: metric('0'), company_borne_cost: metric('1000'), cost_including_company: metric('1000'),
      profit: metric('2500'), profit_including_company: metric('1500'),
    } } });
  });
  const { rerender } = render(<OperatingDashboard query={query} projects={projects} isFinance navigate={vi.fn()} />);
  const actual = within(await screen.findByRole('region', { name: '期间真实核算' }));
  expect(actual.getByText('公司承担成本')).toBeVisible();
  expect(actual.getByText('1,500.00')).toBeVisible();
  expect(readCalls().at(-1)?.[1].params.query.include_actual).toBe(true);
  rerender(<OperatingDashboard query={query} projects={projects} isFinance={false} navigate={vi.fn()} />);
  expect(screen.queryByRole('region', { name: '期间真实核算' })).not.toBeInTheDocument();
  await waitFor(() => expect(readCalls().at(-1)?.[1].params.query.include_actual).toBe(false));
});
