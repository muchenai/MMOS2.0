import { operatingAmount } from './amountDisplay';
import { reportLink } from './reportLink';
import { operatingIssueLabel } from './issueLabels';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useCallback, useState } from 'react';
import { Alert, Button, Card, Drawer, Empty, Segmented, Space, Table, Typography } from 'antd';
import type { EChartsOption } from 'echarts';
import type { Schema } from '../projects/api';
import { dashboardApi, type DashboardQuery } from './dashboardApi';
import { useOperatingResource } from './useOperatingResource';
import { OperatingChart } from './OperatingChart';
import { ChartProjectPicker, type ChartProject } from './ChartProjectPicker';
import { OperatingIssues } from '../todos/OperatingTodoPanels';
import { OperatingExplanations } from './OperatingExplanations';

const labels = { value: '产值', cost: '成本', profit: '利润' };
const money = operatingAmount;
const metricKeys = ['value', 'cost', 'profit'] as const;
const displayedAmount = (metric: Schema['OperatingMetric']) => metric.complete ? metric.value : metric.subtotal ?? null;
const missingLabel = (metric: Schema['OperatingMetric']) => `${metric.missing_project_count ?? 0} 个项目待核对`;
function MetricAmount({ metric }: { metric: Schema['OperatingMetric'] }) {
  return <>{money(displayedAmount(metric))}{!metric.complete && <span className="operating-quick-incomplete">{displayedAmount(metric) == null ? '暂无可计算金额' : '可计算小计'} · {missingLabel(metric)}</span>}</>;
}
const colors = ['#3563E9', '#8299B3', '#249B77', '#D34F5B'];
export function OperatingDashboard({ query, projects, isFinance, navigate }: { query: DashboardQuery; projects: ChartProject[]; isFinance: boolean; navigate: (url: string) => void }) {
  const [trendSelected, setTrendSelected] = useState<number[] | undefined>();
  const [grain, setGrain] = useState('day');
  const [amount, setAmount] = useState<ComparisonSelection>({ mode: 'default', selected: [] });
  const [margin, setMargin] = useState<ComparisonSelection>({ mode: 'default', selected: [] });
  const scope = JSON.stringify({ project_ids: query.project_ids, pm_id: query.pm_id });
  const [selectionScope, setSelectionScope] = useState(scope);
  const [selectionAdjusted, setSelectionAdjusted] = useState(false);
  if (selectionScope !== scope) {
    const retain = (selection: ComparisonSelection) => selection.mode !== 'custom' ? selection : {
      ...selection,
      selected: selection.selected.filter(id =>
        (query.project_ids == null || query.project_ids.split(',').includes(String(id)))
        && (query.pm_id == null || projects.some(project => project.id === id && project.pm_id === query.pm_id))),
    };
    const nextAmount = retain(amount); const nextMargin = retain(margin);
    // Adjust before committing this render so no obsolete custom scope is requested.
    // Permission-only project refreshes never clear selections or restart a denied read.
    setSelectionScope(scope);
    setSelectionAdjusted(nextAmount.selected.length !== amount.selected.length || nextMargin.selected.length !== margin.selected.length);
    setAmount(nextAmount); setMargin(nextMargin);
  }
  const key = JSON.stringify({ ...query, trend_project_ids: trendSelected?.join(','), granularity: grain,
    mode: amount.mode, selected_project_ids: amount.mode === 'custom' ? amount.selected.join(',') : undefined,
    margin_mode: margin.mode, margin_selected_project_ids: margin.mode === 'custom' ? margin.selected.join(',') : undefined });
  const state = useOperatingResource(useCallback((signal: AbortSignal) => dashboardApi.read(JSON.parse(key), signal), [key]), key);
  const [drill, setDrill] = useState(false);
  const [explanation, setExplanation] = useState<{ category: string; metric?: string; query?: DashboardQuery }>();
  const data = state.data;
  return <div className="operating-dashboard">
    {selectionAdjusted && <Alert type="info" showIcon title="顶部范围已变化，对比图仅保留仍在范围内的自选项目。" />}
    {state.error && <Alert type="error" showIcon title={state.error.message} description={data ? '部分数据未更新，请重试。' : undefined} action={<Button onClick={state.reload}>重试</Button>} />}
    {!data && !state.error && <Card loading />}
    {data && <>
      <Typography.Paragraph className="operating-method-note" type="secondary">含按周人工核定计费量均摊值，非每日实际产出；人工补贴、额外成本及包月周产值按公司工作日分摊。利润为经营测算值。</Typography.Paragraph>
      <Space wrap size={[24, 4]}>
        <Typography.Text type="secondary">统计项目：{data.summary.project_count} 个</Typography.Text>
        <Typography.Text type="secondary">统计范围：{data.summary.period.start} 至 {data.summary.period.end}</Typography.Text>
        <Typography.Text type="secondary">参与汇总的最早计算时间（北京时间）：{data.summary.computed_at ? formatDateTime(data.summary.computed_at) : '暂无计算结果时间'}</Typography.Text>
      </Space>
      <div className="operating-kpis">{metricKeys.map(key => {
        const total = data.summary.totals[key]; const comparison = data.periods?.metrics[key];
        return <Card key={key} size="small" className={`operating-kpi operating-kpi--${key}`}><Typography.Text type="secondary">合计{labels[key]}（元）</Typography.Text><div className="operating-amount">{money(displayedAmount(total))}</div>
          {!total.complete && <Button type="link" onClick={() => setExplanation({ category: 'incomplete', metric: key })}>{displayedAmount(total) == null ? '暂无可计算金额' : '可计算小计'} · {missingLabel(total)} · 查看原因</Button>}
          <div><Button type="link" disabled={!data.periods} onClick={() => setDrill(true)} style={{ paddingInline: 0, color: comparison?.color === 'green' ? '#16815D' : comparison?.color === 'red' ? '#C13E4B' : undefined }}>{data.periods?.periods.is_fallback ? query.kind === 'month' ? '上月环比：' : '上周环比：' : '环比：'}{state.error ? '数据未更新' : !data.periods ? '正在读取' : comparison?.label ?? '暂无结果'}{!state.error && comparison?.percent != null ? ` ${comparison.percent}%` : ''}</Button></div>
          {data.periods?.periods.through_yesterday && <Typography.Text type="secondary">环比截至昨日{data.periods.periods.current_range?.end ? `（${data.periods.periods.current_range.end}）` : ''}</Typography.Text>}
        </Card>;
      })}</div>
      {(data.summary.source_issue_project_count ?? 0) > 0 && <Alert
        type="warning" showIcon
        title={`${data.summary.source_issue_project_count}个项目暂无实际数据，未纳入金额统计`}
        description="产出来源尚待核对，可查看具体项目、同步状态和异常原因。"
        action={<Button onClick={() => setExplanation({ category: 'source' })}>查看来源异常</Button>}
      />}
      <div className="operating-quick"><table aria-label="当日当周当月经营概览"><thead><tr><th scope="col">快捷概览</th>{metricKeys.map(key => <th key={key} scope="col">{labels[key]}（元）</th>)}</tr></thead><tbody>{Object.entries(data.summary.quick).map(([period, totals]) => <tr key={period}><th scope="row">{({ day: '当日', week: '当周', month: '当月' } as Record<string, string>)[period] ?? period}</th>{metricKeys.map(key => <td key={key}><MetricAmount metric={totals[key]} /></td>)}</tr>)}</tbody></table></div>
      {(data.summary.unconfirmed_project_count ?? 0) > 0 && <Alert type="info" showIcon title={`${data.summary.unconfirmed_project_count}个项目、${data.summary.unconfirmed_week_count}个业务周尚未提交周报`} description="当前包含来源数据自动预览，不代表权限不足。" action={<Button onClick={() => setExplanation({ category: 'unconfirmed' })}>查看未提交明细</Button>} />}
      {data.summary.unconfirmed_project_count === undefined && data.summary.project_count > 0 && !data.summary.totals.value.confirmed && <Alert type="warning" showIcon title="统计中含未提交周报预览" description="当前后端尚未提供确认状态明细，请同步更新后端服务；暂时不能确定具体数量。" />}
      {(data.summary.incomplete_project_count ?? 0) > 0 && <Alert type="warning" showIcon title={`${data.summary.incomplete_project_count}个项目数据不完整，当前金额为可计算小计`} description="异常项目仍在统计范围内，请核对来源、成本配置或计算状态。" action={<Button onClick={() => setExplanation({ category: 'incomplete' })}>查看待核对原因</Button>} />}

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
        <Table pagination={false} rowKey="key" scroll={{ x: 550 }} dataSource={metricKeys.map(key => ({ key, label: labels[key], current: data.periods?.current?.[key].value, previous: data.periods?.previous?.[key].value, comparison: data.periods?.metrics[key] }))} columns={[{ title: '指标', dataIndex: 'label' }, { title: '本期金额', dataIndex: 'current', render: money }, { title: '上期金额', dataIndex: 'previous', render: money }, { title: '变化金额', render: (_, row) => money(row.comparison?.display_difference) }, { title: '结果', render: (_, row) => row.comparison?.label ?? '—' }]} />
        {metricKeys.map(key => <Typography.Paragraph key={key}>{labels[key]}：{data.periods?.metrics[key]?.reasons.map(operatingIssueLabel).join('；') || '无额外说明'}</Typography.Paragraph>)}
        <Space wrap>{data.periods.periods.current_range && <Button onClick={() => { setDrill(false); navigate(reportLink(query, data.periods!.periods.current_range!)); }}>查看本期周报</Button>}{data.periods.periods.previous_range && <Button onClick={() => { setDrill(false); navigate(reportLink(query, data.periods!.periods.previous_range!)); }}>查看上期周报</Button>}</Space>
      </Drawer>}
    </>}
      <TrendPanel projects={projects} selected={trendSelected} onSelected={setTrendSelected} grain={grain} onGrain={setGrain} data={data?.trend} />
      <div className="operating-charts">
        <ComparisonPanel query={query} period={data?.summary.period} projects={projects} navigate={navigate} selection={amount} onSelection={setAmount} state={{ data: data?.comparison, loading: state.loading }} />
        <ComparisonPanel query={query} period={data?.summary.period} projects={projects} navigate={navigate} margin selection={margin} onSelection={setMargin} state={{ data: data?.margin_comparison, loading: state.loading }} />
      </div>
      {!isFinance && <OperatingIssues navigate={navigate} pmId={query.pm_id ?? undefined} />}
      {explanation && <OperatingExplanations key={JSON.stringify({ query, ...explanation })} query={explanation.query ?? query} category={explanation.category} metric={explanation.metric} navigate={navigate} onClose={() => setExplanation(undefined)} />}
  </div>;
}

function TrendPanel({ projects, selected, onSelected, grain, onGrain, data }: { projects: ChartProject[]; selected?: number[]; onSelected: (ids: number[]) => void; grain: string; onGrain: (value: string) => void; data?: Schema['OperatingTrendOut'] }) {
  const [editing, setEditing] = useState(false);
  const option: EChartsOption = { tooltip: { trigger: 'axis', renderMode: 'richText', formatter: params => {
    const items = Array.isArray(params) ? params : [params];
    const point = data?.points[items[0]?.dataIndex];
    return [items[0]?.name ?? '', ...metricKeys.map(k => point ? `${labels[k]}：${money(displayedAmount(point.metrics[k]))}${point.metrics[k].complete ? '' : `（可计算部分，${missingLabel(point.metrics[k])}）`}` : '')].join('\n');
  } }, legend: { top: 0, data: ['产值', '成本', '利润'] }, grid: { left: 65, right: 20, top: 45, bottom: 45 }, xAxis: { type: 'category', data: data?.points.map(p => p.start) ?? [] }, yAxis: { type: 'value', name: '元' }, series: metricKeys.map((k, i) => ({ type: 'line', name: labels[k], connectNulls: false, itemStyle: { color: colors[i] }, data: data?.points.map(p => displayedAmount(p.metrics[k]) == null ? null : Number(displayedAmount(p.metrics[k]))) ?? [] })) };
  return <Card className="operating-panel operating-trend-panel" title="经营趋势" size="small" extra={<Space wrap><Segmented aria-label="趋势粒度" value={grain} onChange={onGrain} options={[{ label: '日', value: 'day' }, { label: '周', value: 'week' }, { label: '月', value: 'month' }]} /><Button onClick={() => setEditing(true)}>配置趋势项目</Button></Space>}>
    <Typography.Text className="operating-panel-note" type="secondary">独立项目范围：{selected === undefined ? '权限内全部项目' : `${selected.length} 个项目`}；仅与顶部共用日期。</Typography.Text>
    {data?.points.some(point => !point.complete) && <Typography.Paragraph className="operating-chart-warning" type="warning">部分日期的数据不完整，图中数值仅包含可计算部分；空值表示暂无可计算结果。</Typography.Paragraph>}
    {selected?.length === 0 ? <Empty description="尚未选择趋势项目" /> : <OperatingChart title="项目产值、成本与利润趋势" option={option} />}
    {editing && <ChartProjectPicker title="经营趋势项目" projects={projects} selected={selected ?? projects.map(p => p.id)} onClose={() => setEditing(false)} onApply={ids => { onSelected(ids); setEditing(false); }} />}
  </Card>;
}

type ComparisonProps = { query: DashboardQuery; period?: { start: string; end: string }; projects: ChartProject[]; navigate: (url: string) => void };
type ComparisonSelection = { mode: string; selected: number[] };
type ComparisonState = { data?: Schema['OperatingComparisonOut']; loading: boolean };

function ComparisonPanel({ query, period, projects, margin = false, navigate, selection, onSelection, state }: ComparisonProps & { margin?: boolean; selection: ComparisonSelection; onSelection: (value: ComparisonSelection) => void; state: ComparisonState }) {
  const { mode, selected } = selection;
  const [editing, setEditing] = useState(false);
  const title = margin ? '项目利润率对比' : '项目金额对比';
  const openProject = (id: number) => { if (period) navigate(reportLink(query, period, id)); };
  const rows = state.data?.items ?? [];
  const number = (value: string | null) => value == null ? null : Number(value);
  const option: EChartsOption = { tooltip: { trigger: 'axis', renderMode: 'richText' }, legend: { top: 0, data: margin ? ['正利润率', '负利润率', '零利润率'] : ['产值', '成本', '正利润', '负利润'] }, grid: { left: 65, right: 20, top: 45, bottom: 65 }, xAxis: { type: 'category', data: rows.map(r => r.project_name), axisLabel: { width: 90, overflow: 'truncate' } }, yAxis: { type: 'value', name: margin ? '%' : '元' }, series: margin ? [
    { name: '正利润率', type: 'bar', stack: 'margin', itemStyle: { color: colors[2] }, data: rows.map(r => r.margin != null && Number(r.margin) > 0 ? Number(r.margin) * 100 : null) },
    { name: '负利润率', type: 'bar', stack: 'margin', itemStyle: { color: colors[3] }, data: rows.map(r => r.margin != null && Number(r.margin) < 0 ? Number(r.margin) * 100 : null) },
    { name: '零利润率', type: 'bar', stack: 'margin', itemStyle: { color: '#8993A4' }, data: rows.map(r => r.margin != null && Number(r.margin) === 0 ? 0 : null) },
  ] : [
    { name: '产值', type: 'bar', stack: 'amount', itemStyle: { color: colors[0] }, data: rows.map(r => number(displayedAmount(r.metrics.value))) },
    { name: '成本', type: 'bar', stack: 'amount', itemStyle: { color: colors[1] }, data: rows.map(r => number(displayedAmount(r.metrics.cost))) },
    { name: '正利润', type: 'bar', stack: 'amount', itemStyle: { color: colors[2] }, data: rows.map(r => { const value = displayedAmount(r.metrics.profit); return value != null && Number(value) >= 0 ? Number(value) : null; }) },
    { name: '负利润', type: 'bar', stack: 'amount', itemStyle: { color: colors[3] }, data: rows.map(r => { const value = displayedAmount(r.metrics.profit); return value != null && Number(value) < 0 ? Number(value) : null; }) },
  ] };
  const candidates = projects.filter(p => (!query.pm_id || p.pm_id === query.pm_id) && (query.project_ids == null || query.project_ids.split(',').includes(String(p.id))));
  return <Card className="operating-panel operating-comparison-panel" title={title} size="small" extra={<Button onClick={() => setEditing(true)}>配置项目</Button>}>
    <Segmented aria-label={`${title}模式`} value={mode} onChange={v => { if (v === 'custom') setEditing(true); else onSelection({ ...selection, mode: v }); }} options={[{ label: '5正5负', value: 'default' }, { label: '仅正值', value: 'positive' }, { label: '仅负值', value: 'negative' }, { label: '自选', value: 'custom' }]} />
    {rows.some(row => (margin ? [row.metrics.margin] : metricKeys.map(key => row.metrics[key])).some(metric => !metric.complete)) && <Typography.Paragraph className="operating-chart-warning" type="warning">部分项目数据不完整，已显示金额仅为可计算部分，请进入周报核对。</Typography.Paragraph>}
    {!rows.length ? <Empty description={state.loading ? '正在读取' : '没有符合条件的项目'} /> : <><OperatingChart title={title} option={option} onSelect={(_, index) => { if (rows[index]) openProject(rows[index].project_id); }} />
      <Table<Schema['OperatingComparisonItem']> size="small" rowKey="project_id" pagination={false} scroll={{ x: 400 }} dataSource={rows} columns={[{ title: '项目', dataIndex: 'project_name', render: (name, row) => <Button type="link" disabled={!period} onClick={() => openProject(row.project_id)}>{name}</Button> }, ...(margin ? [{ title: '利润率', render: (_: unknown, row: Schema['OperatingComparisonItem']) => row.margin == null ? '—（无有效比例）' : `${(Number(row.margin) * 100).toFixed(2)}%` }] : metricKeys.map(k => ({ title: labels[k], render: (_: unknown, row: Schema['OperatingComparisonItem']) => <MetricAmount metric={row.metrics[k]} /> })))]} /></>}
    {editing && <ChartProjectPicker title={title} projects={candidates} selected={mode === 'custom' ? selected : rows.map(r => r.project_id)} limit={10} onClose={() => setEditing(false)} onApply={ids => { onSelection({ mode: 'custom', selected: ids }); setEditing(false); }} />}
  </Card>;
}
