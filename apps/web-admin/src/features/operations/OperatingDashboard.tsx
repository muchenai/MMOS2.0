import { amountAllowed, marginAllowed, metricPermitted } from './amountVisibility';
import { operatingAmount, staleRangeLabel } from './amountDisplay';
import { StaleAmountNotice } from './StaleAmountNotice';
import { reportLink } from './reportLink';
import { operatingIssueLabel } from './issueLabels';
import { ExclamationCircleOutlined, InfoCircleOutlined } from '@ant-design/icons';
import { ContextHint } from '@mmos/ui';
import { memo, useCallback, useMemo, useState, type Dispatch, type SetStateAction } from 'react';
import { Alert, Button, Card, Collapse, Drawer, Empty, Segmented, Space, Table, Tooltip, Typography } from 'antd';
import type { EChartsOption } from 'echarts';
import { usePersistedState } from '../../shared/navigation/usePersistedState';
import type { Schema } from '../projects/api';
import type { DashboardQuery } from './dashboardApi';
import { useDashboardPanels } from './useDashboardPanels';
import { OperatingChart } from './OperatingChart';
import { ChartProjectPicker } from './ChartProjectPicker';
import { managersOf, type ChartProject } from './projectManagers';
import { OperatingIssues } from '../todos/OperatingTodoPanels';
import { OperatingExplanations } from './OperatingExplanations';
import { OperatingDataStatus } from './OperatingDataStatus';

const labels = { value: '产值', cost: '理论成本', profit: '利润' };
const money = operatingAmount;
const metricKeys = ['value', 'cost', 'profit'] as const;
const displayedAmount = (metric: Schema['OperatingMetric']) => !metricPermitted(metric) ? null : metric.complete ? metric.value : metric.subtotal ?? null;
const missingLabel = (metric: Schema['OperatingMetric']) => `${metric.missing_project_count ?? 0} 个项目待核对`;
function MetricAmount({ metric, suffix }: { metric: Schema['OperatingMetric']; suffix?: string }) {
  if (!metricPermitted(metric)) return <>无权限</>;
  const amount = displayedAmount(metric);
  const formatted = money(amount);
  const hasAmount = formatted !== '—';
  return <>
    {formatted}
    {hasAmount && suffix}
    {hasAmount && metric.scope_label && metric.scope_label !== '完整合计'
      ? <> <Typography.Text type="secondary">{metric.scope_label}</Typography.Text></>
      : hasAmount && !metric.complete && (
        <Tooltip trigger={['hover', 'focus', 'click']} title={`当前仅展示可计算小计；${missingLabel(metric)}。`}>
          <span tabIndex={0} className="operating-quick-incomplete">可计算小计 <InfoCircleOutlined aria-hidden /></span>
        </Tooltip>
      )}
    <StaleAmountNotice metric={metric} />
  </>;
}
const colors = ['#3563E9', '#8299B3', '#249B77', '#D34F5B'];
type ComparisonSelection = { mode: string; selected?: number[] };
type DashboardViewState = {
  grain: string;
  trendSelected?: number[];
  amount: ComparisonSelection;
  margin: ComparisonSelection;
};

const VALID_GRAINS = ['day', 'week', 'month'];
const VALID_COMPARISON_MODES = ['default', 'positive', 'negative', 'custom'];
const INITIAL_DASHBOARD_VIEW: DashboardViewState = {
  grain: 'day',
  trendSelected: undefined,
  amount: { mode: 'default' },
  margin: { mode: 'default' },
};

function normalizeIdList(raw: unknown): number[] | undefined {
  if (!Array.isArray(raw)) return undefined;
  return raw.filter((id): id is number => typeof id === 'number' && Number.isSafeInteger(id) && id > 0);
}

function normalizeComparison(raw: unknown, fallback: ComparisonSelection): ComparisonSelection {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Record<string, unknown>;
  const mode = typeof candidate.mode === 'string' && VALID_COMPARISON_MODES.includes(candidate.mode) ? candidate.mode : fallback.mode;
  const selected = normalizeIdList(candidate.selected);
  return selected !== undefined ? { mode, selected } : { mode };
}

function normalizeDashboardView(raw: unknown, fallback: DashboardViewState): DashboardViewState {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Record<string, unknown>;
  return {
    grain: typeof candidate.grain === 'string' && VALID_GRAINS.includes(candidate.grain) ? candidate.grain : fallback.grain,
    trendSelected: normalizeIdList(candidate.trendSelected),
    amount: normalizeComparison(candidate.amount, fallback.amount),
    margin: normalizeComparison(candidate.margin, fallback.margin),
  };
}

function ActualTotals({ actual }: { actual: Schema['OperatingActualSummaryOut'] }) {
  const metrics = [
    { label: '验收不含税金额', metric: actual.acceptance_net },
    { label: '真实产值', metric: actual.invoiced_net },
    { label: '项目真实成本', metric: actual.cost },
    { label: '项目真实利润', metric: actual.profit },
    ...(actual.cost_including_company && actual.profit_including_company ? [
      { label: '公司承担成本', metric: actual.company_borne_cost },
      { label: '真实成本合计', metric: actual.cost_including_company },
      { label: '真实利润合计', metric: actual.profit_including_company },
    ] : []),
  ];
  const issues = [...new Set(metrics.flatMap(({ metric }) => metric.issues.map(operatingIssueLabel)))];
  return <section className="operating-quick" aria-label="期间真实核算">
    <table aria-label="期间真实核算金额">
      <thead><tr><th>期间真实核算（元）</th>{metrics.map(({ label }) => <th key={label}>{label}</th>)}</tr></thead>
      <tbody><tr><th>{actual.partial ? '可见小计' : '当前期间'}</th>
        {metrics.map(({ label, metric }) => <td key={label}>{metric.complete ? money(metric.value)
          : metric.subtotal != null ? '已知小计 ' + money(metric.subtotal) : '待核对'}</td>)}
      </tr></tbody>
    </table>
    {issues.length > 0 && <Typography.Text type="warning">{issues.join('、')}</Typography.Text>}
  </section>;
}

function sameProjects(before: number[], after: number[]) {
  return before.length === after.length && before.every(id => after.includes(id));
}

function inScope(selection: ComparisonSelection, candidates: ChartProject[]) {
  if (!selection.selected) return selection;
  const selected = selection.selected.filter(id => candidates.some(project => project.id === id));
  return selected.length === selection.selected.length ? selection : { ...selection, selected };
}

function inTrendScope(selected: number[] | undefined, projects: ChartProject[], candidates: ChartProject[]) {
  if (!selected || !projects.length || candidates.length === projects.length) return selected;
  const knownIds = new Set(projects.map(project => project.id));
  const candidateIds = new Set(candidates.map(project => project.id));
  const next = selected.filter(id => !knownIds.has(id) || candidateIds.has(id));
  return next.length === selected.length ? selected : next;
}

export function OperatingDashboard({ active = true, query, projects, isFinance, navigate }: { active?: boolean; query: DashboardQuery; projects: ChartProject[]; isFinance: boolean; navigate: (url: string) => void }) {
  const [view, setView] = usePersistedState<DashboardViewState>('workbench.dashboard', INITIAL_DASHBOARD_VIEW, { normalize: normalizeDashboardView });
  const { grain, trendSelected, amount, margin } = view;
  const setTrendSelected = useCallback((ids?: number[]) => setView(prev => ({ ...prev, trendSelected: ids })), [setView]);
  const setGrain = useCallback((value: string) => setView(prev => ({ ...prev, grain: value })), [setView]);
  const setAmount = useCallback<Dispatch<SetStateAction<ComparisonSelection>>>(
    action => setView(prev => ({ ...prev, amount: typeof action === 'function' ? action(prev.amount) : action })),
    [setView],
  );
  const setMargin = useCallback<Dispatch<SetStateAction<ComparisonSelection>>>(
    action => setView(prev => ({ ...prev, margin: typeof action === 'function' ? action(prev.margin) : action })),
    [setView],
  );
  const candidates = useMemo(() => {
    const ids = query.project_ids?.split(',');
    const groups = query.group_ids?.split(',');
    return projects.filter(project => (query.pm_id == null || managersOf(project).some(m => m.id === query.pm_id)) && ((!ids && !groups) || ids?.includes(String(project.id)) || groups?.includes(String(project.group_id ?? project.id))));
  }, [projects, query.project_ids, query.group_ids, query.pm_id]);
  const effectiveTrendSelected = useMemo(() => inTrendScope(trendSelected, projects, candidates), [trendSelected, projects, candidates]);
  const effectiveAmount = useMemo(() => inScope(amount, candidates), [amount, candidates]);
  const effectiveMargin = useMemo(() => inScope(margin, candidates), [margin, candidates]);
  const trendAdjusted = trendSelected !== undefined && effectiveTrendSelected !== trendSelected;
  const selectionAdjusted = (amount.mode === 'custom' && effectiveAmount !== amount) || (margin.mode === 'custom' && effectiveMargin !== margin);
  const state = useDashboardPanels({ ...query, include_actual: isFinance, trend_project_ids: effectiveTrendSelected?.join(','), granularity: grain,
    mode: amount.mode, selected_project_ids: amount.mode === 'custom' ? effectiveAmount.selected?.join(',') : undefined,
    margin_mode: margin.mode, margin_selected_project_ids: margin.mode === 'custom' ? effectiveMargin.selected?.join(',') : undefined }, active);
  const [drill, setDrill] = useState(false);
  const [explanation, setExplanation] = useState<{ category: string; metric?: string; query?: DashboardQuery }>();
  const data = state.data;
  return <div className="operating-dashboard">
    {selectionAdjusted && <Alert type="info" showIcon title="顶部范围已变化，对比图仅保留仍在范围内的自选项目。" />}
    {state.error && <Alert type="error" showIcon title={state.error.message} description={data ? '部分数据未更新，请重试。' : undefined} action={<Button onClick={state.reload}>重试</Button>} />}
    {!data && !state.error && <Card loading />}
    {data && <>
      <OperatingDataStatus summary={data.summary} onExplain={category => setExplanation({ category })} />
      <div className="operating-kpis">{metricKeys.map(key => {
        const total = data.summary.totals[key]; const comparison = data.periods?.metrics[key];
        return <Card key={key} size="small" className={`operating-kpi operating-kpi--${key}`}><Typography.Text type="secondary">{metricPermitted(total) ? total.scope_label ?? '合计' : ''}{labels[key]}（元）</Typography.Text><div className="operating-amount">{metricPermitted(total) ? money(displayedAmount(total)) : '无权限'}</div>
          {key !== 'cost' && metricPermitted(total) && !total.complete && total.issues.includes('missing:deferred_quote') &&
            <Typography.Text type="warning">待补报价（暂未核算产值）</Typography.Text>}
          <StaleAmountNotice metric={total} />
          {metricPermitted(total) && !total.complete && total.permission_scope !== 'PARTIAL' && <div className="operating-kpi-status"><ContextHint label={displayedAmount(total) == null ? '待核对' : '可计算小计'} title={`${labels[key]}待核对`} accessibleLabel={`${labels[key]}待核对`} tone="warning" icon={<ExclamationCircleOutlined />} description={`${displayedAmount(total) == null ? '暂无可计算金额' : '当前仅展示可计算小计'}；${missingLabel(total)}。`} action={{ label: '查看原因', onClick: () => setExplanation({ category: 'incomplete', metric: key }) }} /></div>}
          <div><Button type="link" disabled={!data.periods || !metricPermitted(total)} onClick={() => setDrill(true)} style={{ paddingInline: 0, color: comparison?.color === 'green' ? '#16815D' : comparison?.color === 'red' ? '#C13E4B' : undefined }}>{data.periods?.periods.is_fallback ? query.kind === 'month' ? '上月环比：' : '上周环比：' : '环比：'}{state.error ? '数据未更新' : !data.periods ? '正在读取' : comparison?.label ?? '暂无结果'}{!state.error && comparison?.percent != null ? ` ${comparison.percent}%` : ''}</Button></div>
          {metricPermitted(total) && data.periods?.periods.through_yesterday && <Typography.Text type="secondary">环比截至昨日{data.periods.periods.current_range?.end ? `（${data.periods.periods.current_range.end}）` : ''}</Typography.Text>}
        </Card>;
      })}</div>
      {data.summary.company_borne_cost && data.summary.cost_including_company && <Typography.Paragraph>公司承担理论成本：<MetricAmount metric={data.summary.company_borne_cost} suffix=" 元" />；含公司承担的理论成本：<MetricAmount metric={data.summary.cost_including_company} suffix=" 元" /></Typography.Paragraph>}
      {isFinance && data.summary.actual && <ActualTotals actual={data.summary.actual} />}
      <div className="operating-quick"><table aria-label="当日当周当月经营概览"><thead><tr><th scope="col">快捷概览</th>{metricKeys.map(key => <th key={key} scope="col">{labels[key]}（元）</th>)}</tr></thead><tbody>{Object.entries(data.summary.quick).map(([period, totals]) => <tr key={period}><th scope="row">{({ day: '当日', week: '当周', month: '当月' } as Record<string, string>)[period] ?? period}</th>{metricKeys.map(key => <td key={key}><MetricAmount metric={totals[key]} /></td>)}</tr>)}</tbody></table></div>

      {data.periods && <Drawer title="环比计算明细" open={drill} onClose={() => setDrill(false)} size={760}>
        {(data.periods.excluded_source_project_count ?? 0) > 0 && <Alert type="info"
          title={`${data.periods.excluded_source_project_count}个项目存在来源异常且暂无实际数据，已从对应期间的环比汇总中排除`}
        />}
        <Space wrap>{(['current_range', 'previous_range'] as const).map(rangeKey => {
          const range = data.periods?.periods[rangeKey];
          return range && <Button key={rangeKey} onClick={() => {
            setDrill(false);
            setExplanation({ category: 'all', query: { ...query, kind: 'custom', selected_date: range.start, custom_end: range.end } });
          }}>{rangeKey === 'current_range' ? '查看本期数据问题' : '查看上期数据问题'}</Button>;
        })}</Space>
        <Typography.Paragraph>本期：{data.periods.periods.current_range?.start ?? '—'} 至 {data.periods.periods.current_range?.end ?? '—'}</Typography.Paragraph>
        <Typography.Paragraph>上期：{data.periods.periods.previous_range?.start ?? '—'} 至 {data.periods.periods.previous_range?.end ?? '—'}</Typography.Paragraph>
        <Table pagination={false} rowKey="key" scroll={{ x: 550 }} dataSource={metricKeys.map(key => ({ key, label: labels[key], current: data.periods?.current?.[key].value, previous: data.periods?.previous?.[key].value, comparison: data.periods?.metrics[key] }))} columns={[{ title: '指标', dataIndex: 'label' }, { title: '本期金额', dataIndex: 'current', render: (value, row) => row.comparison?.status === 'forbidden' ? '无权限' : money(value) }, { title: '上期金额', dataIndex: 'previous', render: (value, row) => row.comparison?.status === 'forbidden' ? '无权限' : money(value) }, { title: '变化金额', render: (_, row) => row.comparison?.status === 'forbidden' ? '无权限' : money(row.comparison?.display_difference) }, { title: '结果', render: (_, row) => row.comparison?.label ?? '—' }]} />
        {metricKeys.map(key => <Typography.Paragraph key={key}>{labels[key]}：{data.periods?.metrics[key]?.reasons.map(operatingIssueLabel).join('；') || '无额外说明'}</Typography.Paragraph>)}
        <Space wrap>{data.periods.periods.current_range && <Button onClick={() => { setDrill(false); navigate(reportLink(query, data.periods!.periods.current_range!)); }}>查看本期周报</Button>}{data.periods.periods.previous_range && <Button onClick={() => { setDrill(false); navigate(reportLink(query, data.periods!.periods.previous_range!)); }}>查看上期周报</Button>}</Space>
      </Drawer>}
    </>}
      <TrendPanel projects={candidates} scoped={Boolean(query.pm_id != null || query.project_ids || query.group_ids)} selected={effectiveTrendSelected} adjusted={trendAdjusted} onSelected={setTrendSelected} grain={grain} onGrain={setGrain} {...state.trend} />
      <div className="operating-charts">
        <ComparisonPanel query={query} period={data?.summary.period} projects={candidates} navigate={navigate} selection={effectiveAmount} onSelection={setAmount} {...state.comparison} />
        <ComparisonPanel query={query} period={data?.summary.period} projects={candidates} navigate={navigate} margin selection={effectiveMargin} onSelection={setMargin} {...state.margin_comparison} />
      </div>
      {state.comparison.data?.ranked_groups && <GroupRanking data={state.comparison.data} />}
      {!isFinance && <OperatingIssues navigate={navigate} pmId={query.pm_id ?? undefined} />}
      {explanation && <OperatingExplanations key={JSON.stringify({ query, ...explanation })} query={explanation.query ?? query} category={explanation.category} metric={explanation.metric} navigate={navigate} onClose={() => setExplanation(undefined)} />}
  </div>;
}

function GroupRanking({ data }: { data: Schema['OperatingComparisonOut'] }) {
  const table = (groups: Schema['OperatingGroupRank'][]) => <Table<Schema['OperatingGroupRank']> size="small" pagination={false} rowKey="group_id" dataSource={groups} scroll={{ x: 580 }}
    expandable={{ expandedRowRender: g => <Table size="small" rowKey="project_id" pagination={false} dataSource={g.members} columns={[{ title: '成员', dataIndex: 'project_name' }, ...metricKeys.map(k => ({ title: labels[k], render: (_: unknown, m: Schema['OperatingRankMember']) => <MetricAmount metric={m.metrics[k]} /> })), { title: '来源', render: (_, m) => m.includes_unsubmitted ? '含产量表预估' : '周报' }]} /> }}
    columns={[{ title: '名次', render: (_, g) => g.rank ?? '—' }, { title: '项目组', render: (_, g) => g.group_name ?? '授权成员所在组' }, ...metricKeys.map(k => ({ title: labels[k], render: (_: unknown, g: Schema['OperatingGroupRank']) => <MetricAmount metric={g.metrics[k]} /> })), { title: '说明', render: (_, g) => g.reason === 'permission_partial' ? '权限范围不完整' : g.reason === 'incomplete_amount' ? [...new Set(metricKeys.flatMap(k => g.metrics[k].issues.map(operatingIssueLabel)))].join('；') || '缺少金额' : g.includes_unsubmitted ? '含未提交周报' : '已提交' }]} />;
  return <Card title="项目组合并利润排名" size="small">
    {table(data.ranked_groups ?? [])}
    {!!data.unranked?.length && (
      <Collapse
        ghost
        size="small"
        style={{ marginTop: 12 }}
        items={[{ key: 'unranked', label: `暂不参排（${data.unranked.length} 组）`, children: table(data.unranked) }]}
      />
    )}
  </Card>;
}

type PanelResult<T> = { data?: T; loading: boolean; error?: Error; reload: () => void };
const TrendPanel = memo(function TrendPanel({ projects, scoped, selected, adjusted, onSelected, grain, onGrain, data, error, reload }: { projects: ChartProject[]; scoped: boolean; selected?: number[]; adjusted: boolean; onSelected: (ids?: number[]) => void; grain: string; onGrain: (value: string) => void } & PanelResult<Schema['OperatingTrendOut']>) {
  const [editing, setEditing] = useState(false);
  const visibleKeys = metricKeys.filter(key => amountAllowed(data, key));
  const option: EChartsOption = { tooltip: { trigger: 'axis', renderMode: 'richText', formatter: params => {
    const items = Array.isArray(params) ? params : [params];
    const point = data?.points[items[0]?.dataIndex];
    const stale = new Set(visibleKeys.flatMap(k => point && metricPermitted(point.metrics[k]) ? (point.metrics[k].stale_ranges ?? []).map(staleRangeLabel) : []));
    return [items[0]?.name ?? '', ...visibleKeys.map(k => point ? `${labels[k]}：${money(displayedAmount(point.metrics[k]))}${point.metrics[k].complete ? '' : `（可计算部分，${missingLabel(point.metrics[k])}）`}` : ''), ...(stale.size ? ['重算失败，沿用上次结果', ...stale] : [])].join('\n');
  } }, legend: { top: 0, data: visibleKeys.map(key => labels[key]) }, grid: { left: 65, right: 20, top: 45, bottom: 45 }, xAxis: { type: 'category', data: data?.points.map(p => p.start) ?? [] }, yAxis: { type: 'value', name: '元' }, series: visibleKeys.map((k, i) => ({ type: 'line', name: labels[k], connectNulls: false, itemStyle: { color: colors[i] }, data: data?.points.map(p => displayedAmount(p.metrics[k]) == null ? null : Number(displayedAmount(p.metrics[k]))) ?? [] })) };
  const candidateIds = projects.map(p => p.id);
  const pickerSelected = selected ?? candidateIds;
  const scopeNote = selected === undefined
    ? scoped
      ? `跟随顶部筛选范围：${projects.length} 个项目`
      : '跟随顶部筛选范围：权限内全部项目'
    : adjusted
      ? `顶部范围已变化，趋势图仅保留范围内 ${selected.length} 个自选项目`
      : `已在顶部范围内自选 ${selected.length} 个项目`;
  return <Card className="operating-panel operating-trend-panel" title="经营趋势" size="small" extra={<Space wrap><Segmented aria-label="趋势粒度" value={grain} onChange={onGrain} options={[{ label: '日', value: 'day' }, { label: '周', value: 'week' }, { label: '月', value: 'month' }]} /><Button onClick={() => setEditing(true)}>配置趋势项目</Button></Space>}>
    <Space wrap size={4} className="operating-panel-note">
      <Typography.Text type="secondary">{scopeNote}</Typography.Text>
      {selected !== undefined && <Button type="link" size="small" style={{ paddingInline: 4 }} onClick={() => onSelected(undefined)}>恢复跟随顶部</Button>}
    </Space>
    {data?.points.some(point => visibleKeys.some(key => metricPermitted(point.metrics[key]) && !point.metrics[key].complete)) && <Typography.Paragraph className="operating-chart-warning" type="warning">部分日期的数据不完整，图中数值仅包含可计算部分；空值表示暂无可计算结果。</Typography.Paragraph>}
    {data?.points.some(point => visibleKeys.some(key => metricPermitted(point.metrics[key]) && point.metrics[key].stale_ranges?.length)) && <Typography.Paragraph type="warning">部分项目重算失败；指向趋势点可查看沿用上次结果的范围和时间。</Typography.Paragraph>}
    {!visibleKeys.length ? <Empty description="无经营金额查看权限" /> : selected?.length === 0 ? <Empty description="尚未选择趋势项目" /> : <OperatingChart title="项目产值、理论成本与利润趋势" option={option} />}
    {error && <Alert type="error" title={error.message} action={<Button onClick={reload}>重试</Button>} />}
    {editing && <ChartProjectPicker title="经营趋势项目" projects={projects} selected={pickerSelected} onClose={() => setEditing(false)} onApply={ids => {
      if (!sameProjects(ids, pickerSelected)) {
        onSelected(projects.length > 0 && sameProjects(ids, candidateIds) ? undefined : ids);
      }
      setEditing(false);
    }} />}
  </Card>;
});

type ComparisonProps = { query: DashboardQuery; period?: { start: string; end: string }; projects: ChartProject[]; navigate: (url: string) => void };
const ComparisonPanel = memo(function ComparisonPanel({ query, period, projects, margin = false, navigate, selection, onSelection, data, loading, error, reload }: ComparisonProps & { margin?: boolean; selection: ComparisonSelection; onSelection: Dispatch<SetStateAction<ComparisonSelection>> } & PanelResult<Schema['OperatingComparisonOut']>) {
  const { mode, selected } = selection;
  const [editing, setEditing] = useState<'configure' | 'custom'>();
  const title = margin ? '项目利润率对比' : '项目金额对比';
  if (data?.ranking_permitted === false || margin && !marginAllowed(data)) return <Card className="operating-panel operating-comparison-panel" title={title} size="small"><Empty description={margin ? '无利润率排名查看权限' : '无利润排名查看权限'} /></Card>;
  const openRow = (id: number) => {
    if (!period || !data) return;
    // A ranked row carries its group ID even when only the selected member contributed.
    const rankedScope = { pm_id: query.pm_id, group_ids: String(id), project_ids: query.group_ids ? undefined : query.project_ids };
    navigate(reportLink(rankedScope, period, data.mode === 'custom' ? id : undefined));
  };
  const rows = (data?.items ?? []).filter(row => !margin || marginAllowed(row) && metricPermitted(row.metrics.margin));
  const number = (value: string | null) => value == null ? null : Number(value);
  const option: EChartsOption = { tooltip: { trigger: 'axis', renderMode: 'richText' }, legend: { top: 0, data: margin ? ['正利润率', '负利润率', '零利润率'] : ['产值', '理论成本', '正利润', '负利润'] }, grid: { left: 65, right: 20, top: 45, bottom: 65 }, xAxis: { type: 'category', data: rows.map(r => r.project_name), axisLabel: { width: 90, overflow: 'truncate' } }, yAxis: { type: 'value', name: margin ? '%' : '元' }, series: margin ? [
    { name: '正利润率', type: 'bar', stack: 'margin', itemStyle: { color: colors[2] }, data: rows.map(r => r.margin != null && Number(r.margin) > 0 ? Number(r.margin) * 100 : null) },
    { name: '负利润率', type: 'bar', stack: 'margin', itemStyle: { color: colors[3] }, data: rows.map(r => r.margin != null && Number(r.margin) < 0 ? Number(r.margin) * 100 : null) },
    { name: '零利润率', type: 'bar', stack: 'margin', itemStyle: { color: '#8993A4' }, data: rows.map(r => r.margin != null && Number(r.margin) === 0 ? 0 : null) },
  ] : [
    { name: '产值', type: 'bar', stack: 'amount', itemStyle: { color: colors[0] }, data: rows.map(r => number(displayedAmount(r.metrics.value))) },
    { name: '理论成本', type: 'bar', stack: 'amount', itemStyle: { color: colors[1] }, data: rows.map(r => number(displayedAmount(r.metrics.cost))) },
    { name: '正利润', type: 'bar', stack: 'amount', itemStyle: { color: colors[2] }, data: rows.map(r => { const value = displayedAmount(r.metrics.profit); return value != null && Number(value) >= 0 ? Number(value) : null; }) },
    { name: '负利润', type: 'bar', stack: 'amount', itemStyle: { color: colors[3] }, data: rows.map(r => { const value = displayedAmount(r.metrics.profit); return value != null && Number(value) < 0 ? Number(value) : null; }) },
  ] };
  const pickerIds = selected ?? rows.map(row => row.project_id);
  return <Card className="operating-panel operating-comparison-panel" title={title} size="small" extra={<Button onClick={() => setEditing('configure')}>配置项目</Button>}>
    <Segmented aria-label={`${title}模式`} value={mode} onChange={v => { if (v === 'custom') setEditing('custom'); else onSelection(current => ({ ...current, mode: v })); }} options={[{ label: '5正5负', value: 'default' }, { label: '仅正值', value: 'positive' }, { label: '仅负值', value: 'negative' }, { label: '自选', value: 'custom' }]} />
    {rows.some(row => (margin ? [row.metrics.margin] : metricKeys.map(key => row.metrics[key])).some(metric => metricPermitted(metric) && !metric.complete)) && <Typography.Paragraph className="operating-chart-warning" type="warning">部分项目数据不完整，已显示金额仅为可计算部分，请进入周报核对。</Typography.Paragraph>}
    {error && <Alert type="error" title={error.message} action={<Button onClick={reload}>重试</Button>} />}
    {!rows.length ? <Empty description={loading ? '正在读取' : '没有符合条件的项目'} /> : <><OperatingChart title={title} option={option} onSelect={(_, index) => { if (rows[index]) openRow(rows[index].project_id); }} />
      <Table<Schema['OperatingComparisonItem']> size="small" rowKey="project_id" pagination={false} scroll={{ x: 400 }} dataSource={rows} columns={[{ title: '项目', dataIndex: 'project_name', render: (name, row) => <Button type="link" disabled={!period} onClick={() => openRow(row.project_id)}>{name}</Button> }, ...(margin ? [{ title: '利润率', render: (_: unknown, row: Schema['OperatingComparisonItem']) => !metricPermitted(row.metrics.margin) ? '无权限' : <>{row.margin == null ? '—' : `${(Number(row.margin) * 100).toFixed(2)}%`}<StaleAmountNotice metric={row.metrics.margin} /></> }] : metricKeys.map(k => ({ title: labels[k], render: (_: unknown, row: Schema['OperatingComparisonItem']) => <MetricAmount metric={row.metrics[k]} /> })))]} /></>}
    {editing && <ChartProjectPicker title={title} projects={projects} selected={pickerIds} limit={10} onClose={() => setEditing(undefined)} onApply={ids => {
      if (!sameProjects(ids, pickerIds)) onSelection({ mode: 'custom', selected: ids });
      else if (editing === 'custom' && mode !== 'custom') onSelection(current => ({ mode: 'custom', selected: current.selected ?? ids }));
      setEditing(undefined);
    }} />}
  </Card>;
});
