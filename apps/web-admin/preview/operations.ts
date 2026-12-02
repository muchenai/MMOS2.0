import { demoQuote } from './billingSamples';
import { outputBillingEntries } from './outputData';
import { projectMasterSamples } from './projectMaster';
import { savedProjectManager } from './projectManager';
import type { components } from '@mmos/api-client';
import { previewProjects } from '../../../tests/e2e/fixtures/preview/project-catalog';

type Schema = components['schemas'];
type Range = Schema['OperatingDateRange'];
type Amount = 'value' | 'cost' | 'profit';
type Entry = { date: string; project: number; quantity: number; value: number; cost: number };

// Frozen demonstration snapshot. All prices and daily costs below are in cents.
const snapshot = '2026-11-23';
const production: Record<number, { units: number; price: number; hours: number; hourlyRate: number }> = {
  12: { units: 5900, price: 215, hours: 210, hourlyRate: 4550 },
  13: { units: 1840, price: 790, hours: 320, hourlyRate: 5050 },
  14: { units: 920, price: 1240, hours: 168, hourlyRate: 5150 },
  15: { units: 3400, price: 430, hours: 255, hourlyRate: 4920 },
  16: { units: 1260, price: 965, hours: 216, hourlyRate: 4820 },
};
const managerIds: Record<string, number> = { '林清': 7, '周然': 8, '沈晓': 9 };
const operatingProjects = [...previewProjects, ...projectMasterSamples.filter(p => demoQuote(p.project_id).method !== '计件')];
const projects = operatingProjects.map(p => ({
  id: p.project_id, name: p.project_name, code: p.project_code, pm_name: p.pm_name,
  pm_id: managerIds[p.pm_name], can_submit: false,
})) satisfies Schema['OperatingProject'][];

const oneDay = 86_400_000;
const toDay = (iso: string) => Date.parse(iso + 'T00:00:00Z') / oneDay;
const toISO = (day: number) => new Date(day * oneDay).toISOString().slice(0, 10);
const weekStart = (day: number) => day - (new Date(day * oneDay).getUTCDay() + 2) % 7;
function dateRange(kind: string, anchor: string, customEnd: string): Range {
  const day = toDay(anchor);
  if (kind === 'week') return { start: toISO(weekStart(day)), end: toISO(weekStart(day) + 6) };
  if (kind === 'month') {
    const date = new Date(day * oneDay);
    return { start: anchor.slice(0, 7) + '-01', end: toISO(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0) / oneDay) };
  }
  return { start: anchor, end: kind === 'custom' ? customEnd : anchor };
}

// One row per project and delivery day. Lower weekend staffing and changing
// acceptance volume produce repeatable variation without inventing new totals per request.
const entries: Entry[] = operatingProjects.flatMap(p => {
  if (demoQuote(p.project_id).method !== "计件") return outputBillingEntries(p.project_id);
  const seed = production[p.project_id];
  if (!seed) return [];
  const rows: Entry[] = [];
  const last = Math.min(toDay(p.ended_on), toDay(snapshot));
  for (let day = toDay(p.started_on); day <= last; day++) {
    const weekday = new Date(day * oneDay).getUTCDay();
    const staffing = [0.34, 1, 1, 1, 1, 0.96, 0.55][weekday];
    const batch = 0.87 + ((day * 13 + p.project_id * 19) % 29) / 100;
    const hours = Math.round(seed.hours * staffing);
    const accepted = Math.round(seed.units * staffing * batch);
    rows.push({ date: toISO(day), project: p.project_id, quantity: accepted, value: accepted * seed.price, cost: hours * seed.hourlyRate });
  }
  return rows;
});

const within = (rows: Entry[], r: Range) => rows.filter(e => e.date >= r.start && e.date <= r.end);
export function weeklyBillingSample(projectId: number, week: string) {
  const seed = production[projectId];
  const quote = demoQuote(projectId);
  if (!seed && quote.method === '计件') return undefined;
  const period = dateRange('week', week, week);
  const selected = within(entries.filter(row => row.project === projectId), period);
  return {
    automatic_quantity: String(selected.reduce((sum, row) => sum + row.quantity, 0)),
    pricing_method: quote.method, quantity_unit: quote.method === '包月' ? '人月' : quote.method === '计件' ? '件' : '小时',
    reference_unit: quote.method === '计件' ? '件' : '小时',
    unit_price: (quote.method === '计件' ? seed.price / 100 : quote.price).toFixed(2),
  };
}
function totals(rows: Entry[]): Schema['OperatingTotals'] {
  const value = rows.reduce((sum, row) => sum + row.value, 0);
  const cost = rows.reduce((sum, row) => sum + row.cost, 0);
  const money = (cents: number) => (cents / 100).toFixed(2);
  const metric = (amount: string | null) => ({ value: amount, subtotal: amount, complete: true, confirmed: true, permitted: true, issues: [], missing_project_count: 0 });
  return { value: metric(money(value)), cost: metric(money(cost)), profit: metric(money(value - cost)),
    margin: metric(value ? ((value - cost) / value).toFixed(6) : null) };
}

function trend(rows: Entry[], range: Range, grain: string, projectIds: number[]): Schema['OperatingTrendOut'] {
  const buckets = new Map<string, Entry[]>();
  for (const row of within(rows, range)) {
    const group = dateRange(grain, row.date, row.date);
    const groupRows = buckets.get(group.start) ?? [];
    groupRows.push(row);
    buckets.set(group.start, groupRows);
  }
  const points = [...buckets].sort(([a], [b]) => a.localeCompare(b)).map(([, group]) => {
    const dates = group.map(e => e.date).sort();
    const metrics = totals(group);
    return { start: dates[0], end: dates[dates.length - 1], metrics, complete: true,
      value: metrics.value.value, cost: metrics.cost.value, profit: metrics.profit.value };
  });
  return { points, project_ids: projectIds };
}

const matchesIds = (id: number, ids: string | null) => ids === null || ids.split(',').includes(String(id));

function comparison(rows: Entry[], metric: string, mode: string, ids: string | null): Schema['OperatingComparisonOut'] {
  const ranked = projects.flatMap(p => {
    const selected = rows.filter(row => row.project === p.id);
    if (!selected.length || (mode === 'custom' && !matchesIds(p.id, ids ?? ''))) return [];
    const metrics = totals(selected);
    return [{ project_id: p.id, project_name: p.name, metrics, value: metrics.value.value, cost: metrics.cost.value,
      profit: metrics.profit.value, margin: metrics.margin.value }];
  });
  const score = (item: typeof ranked[number]) => Number(metric === 'margin' ? item.margin : item.profit);
  ranked.sort((a, b) => score(b) - score(a));
  const positive = ranked.filter(p => score(p) > 0);
  const negative = ranked.filter(p => score(p) < 0).reverse();
  let items = ranked;
  if (mode === 'default') items = [...positive.slice(0, 5), ...negative.slice(0, 5)];
  if (mode === 'positive') items = positive;
  if (mode === 'negative') items = negative;
  return { items, project_ids: items.map(p => p.project_id), mode, ranking_permitted: true };
}

function comparePeriods(rows: Entry[], range: Range, kind: string): Schema['OperatingPeriodComparisonOut'] {
  const start = toDay(range.start);
  const partial = range.start <= snapshot && range.end >= snapshot && ['week', 'month'].includes(kind);
  const end = partial ? toDay(snapshot) - 1 : toDay(range.end);
  const currentRange = end >= start ? { start: range.start, end: toISO(end) } : null;
  const previousEnd = start - 1;
  const previousStart = kind === 'month' ? toDay(toISO(previousEnd).slice(0, 7) + '-01') : start - (toDay(range.end) - start + 1);
  const previousRange = currentRange ? { start: toISO(previousStart), end: toISO(partial ? Math.min(previousEnd, previousStart + end - start) : previousEnd) } : null;
  const current = currentRange && totals(within(rows, currentRange));
  const previous = previousRange && totals(within(rows, previousRange));
  const change = (key: Amount): Schema['OperatingAmountComparison'] => {
    const a = Number(current?.[key].value), b = Number(previous?.[key].value);
    if (!current || !previous || !b) return { status: 'not_calculable', label: '暂无可比基数', color: 'neutral', includes_unconfirmed: false, reasons: [] };
    const delta = a - b;
    const favorable = key === 'cost' ? delta < 0 : delta > 0;
    return { status: 'available', label: delta === 0 ? '持平' : delta > 0 ? '增长' : '下降', percent: Math.abs(delta / b * 100).toFixed(2),
      display_difference: delta.toFixed(2), raw_difference: delta.toFixed(2), color: delta === 0 ? 'neutral' : favorable ? 'green' : 'red',
      includes_unconfirmed: false, reasons: [] };
  };
  return { current, previous, metrics: { value: change('value'), cost: change('cost'), profit: change('profit') },
    periods: { current_range: currentRange, previous_range: previousRange, query_range: range, comparison_status: currentRange ? 'ready' : 'waiting',
      is_fallback: false, through_yesterday: partial, reason: null }, excluded_source_project_count: 0 };
}

const prefix = '/api/v1/annotation-projects/operations/';
const reads = new Set(['projects', 'dashboard/read', 'summary', 'comparison-periods', 'trend', 'comparison', 'explanations']);
const validDate = (value: string | null): value is string =>
  !!value && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(toDay(value)) && toISO(toDay(value)) === value;

export function operatingPreview(url: URL, savedPages: Record<string, unknown> = {}) {
  if (!url.pathname.startsWith(prefix)) return undefined;
  const route = url.pathname.slice(prefix.length);
  if (!reads.has(route)) return undefined;
  const currentProjects = projects.map(project => ({ ...project, ...savedProjectManager(savedPages, project.id) }));
  const q = url.searchParams;
  const offset = Math.max(0, Number(q.get('offset')) || 0);
  const limit = Math.max(0, Number(q.get('limit') ?? 100));
  if (route === 'projects') return { items: currentProjects.slice(offset, offset + limit), total: currentProjects.length };
  const anchor = q.get('selected_date'), end = q.get('custom_end');
  const date = validDate(anchor) ? anchor : snapshot;
  const kind = q.get('kind') ?? 'week';
  const range = dateRange(kind, date, validDate(end) && end >= date ? end : date);
  const scope = currentProjects.filter(p => matchesIds(p.id, q.get('project_ids')) && (!q.has('pm_id') || String(p.pm_id) === q.get('pm_id')));
  const ids = new Set(scope.map(p => p.id));
  const rows = entries.filter(r => ids.has(r.project));
  const selected = within(rows, range);
  const grain = q.get('granularity') ?? 'day';
  if (route === 'trend') return trend(rows, range, grain, [...ids]);
  const mode = q.get('mode') ?? 'default';
  if (route === 'comparison') return comparison(selected, q.get('metric') ?? 'amount', mode, q.get('selected_project_ids'));
  if (route === 'explanations') return { period: range, checked_at: snapshot + 'T10:00:00Z', items: [], total: 0, offset, limit,
    matching_project_count: 0, unconfirmed_project_count: 0, unconfirmed_week_count: 0 } satisfies Schema['OperatingExplanationsOut'];
  const periods = comparePeriods(rows, range, kind);
  if (route === 'comparison-periods') return periods;
  const quick = (k: string) => totals(within(rows, dateRange(k, date, date)));
  const summary: Schema['OperatingSummaryOut'] = { period: range, totals: totals(selected), project_count: new Set(selected.map(r => r.project)).size,
    quick: { day: quick('day'), week: quick('week'), month: quick('month') }, computed_at: selected.length ? snapshot + 'T10:00:00Z' : null,
    issues: [], incomplete_project_count: 0, source_issue_project_count: 0, unconfirmed_project_count: 0, unconfirmed_week_count: 0 };
  if (route === 'summary') return summary;
  const trendScope = projects.filter(p => matchesIds(p.id, q.get('trend_project_ids'))).map(p => p.id);
  return { summary, periods, trend: q.get('include_trend') === 'false' ? null : trend(entries.filter(r => trendScope.includes(r.project)), range, grain, trendScope),
    comparison: comparison(selected, 'amount', mode, q.get('selected_project_ids')),
    margin_comparison: comparison(selected, 'margin', q.get('margin_mode') ?? 'default', q.get('margin_selected_project_ids')),
  } satisfies Schema['OperatingDashboardOut'];
}
