import { amountAllowed, marginAllowed, metricPermitted } from '../operations/amountVisibility';
import { lazy, Suspense, useCallback, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { Alert, Button, DatePicker, Descriptions, Empty, Popover, Segmented, Space, Table, Tabs, type TabsProps, Tag, Typography } from 'antd';
import { AccountBookOutlined, CalendarOutlined, CheckCircleOutlined, ClockCircleOutlined, FileTextOutlined, InfoCircleOutlined, SettingOutlined, TeamOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { operatingIssueLabel } from '../operations/issueLabels';
import { operatingAmount } from '../operations/amountDisplay';
import { usePeriodLoader } from './usePeriodLoader';
import { readPersonCosts, readPersonValues } from './personMoneyApi';
import { PersonCostDetails } from './PersonCostDetails';
import { reportLink } from '../operations/reportLink';
import { ProjectPersonValueDetails } from './ProjectOutputValue';
import { ProjectCostTrend } from './ProjectCostTrend';
import { ProjectMetricSync } from './ProjectMetricSync';
import { result, type Schema } from './api';
import { useResource } from './useResource';
import { ResourceState } from './ResourceState';
import { costCategories, costComposition } from './costComposition';
import './project-cost-profit.css';

type Range = { date_from: string; date_to: string };
type Props = { projectId: number; navigate: (path: string) => void; memberActions?: string[] };
type Metric = Schema['ProjectCostMetric'];
type OutputReadiness = Schema['ProjectOutputReadinessOut'];
const CostCompositionChart = lazy(() => import('./CostCompositionChart').then(module => ({ default: module.CostCompositionChart })));
const labels = { value: '产值', cost: '理论成本', profit: '利润', margin: '利润率' };
const syncStatusLabels: Record<string, string> = {
  NOT_SYNCED: '待同步',
  QUEUED: '排队中',
  RUNNING: '同步中',
  PENDING_APPROVAL: '待补采审核',
  SUCCEEDED: '同步成功',
  PARTIAL: '部分成功',
  FAILED: '同步失败',
  REJECTED: '补采被退回',
  CANCELED: '已取消',
};

function percent(value: string | null | undefined) {
  if (value == null) return '—';
  const match = /^(-?)(\d+)(?:\.(\d*))?$/.exec(value);
  if (!match) return '—';
  const decimals = (match[3] ?? '').padEnd(2, '0');
  return `${operatingAmount(`${match[1]}${BigInt(match[2]) * 100n + BigInt(decimals.slice(0, 2))}.${decimals.slice(2) || '0'}`)}%`;
}

function Quality({ metric, suppressed = false }: { metric?: Metric; suppressed?: boolean }) {
  if (suppressed || !metricPermitted(metric) || (metric?.complete && metric.confirmed)) return null;
  return <Space size={4} wrap>{!metric?.complete && <Tag color="warning">{metric?.issues.includes('zero:value') ? '产值为0，无法计算' : '数据不完整'}</Tag>}{metric && !metric.confirmed && <Tag>含未确认数据</Tag>}</Space>;
}

function CostBreakdown({ data, readinessStatus }: {
  data: Schema['ProjectCostProfitOut'];
  readinessStatus: string | null;
}) {
  const canViewCost = amountAllowed(data, 'cost');
  const slices = useMemo(() => canViewCost ? costComposition(data.totals.cost, data.components) : [], [canViewCost, data]);
  const items = costCategories.map(({ key, label, basis }) => ({ key, label, basis }));
  if (Number(data.components.external_trial_cost?.value) && metricPermitted(data.components.external_trial_cost)) {
    items.push({ key: 'external_trial_cost', label: '其中：试标成本', basis: '已包含在外部成本中，不再计入一次总成本' });
  }
  const rows = items.map(item => ({
    ...item, metric: data.components[item.key], slice: slices.find(slice => slice.key === item.key),
  }));
  return <section className="project-cost-breakdown" aria-label="成本构成">
    <h3>成本构成</h3>
    {canViewCost ? <div className={slices.length ? 'project-cost-breakdown-grid' : undefined}>
      {slices.length > 0 && <div className="project-cost-chart"><Suspense fallback={null}><CostCompositionChart slices={slices} /></Suspense></div>}
      <Table size="small" rowKey="key" pagination={false} dataSource={rows} columns={[
        { title: '成本项目', key: 'item', render: (_, row) => <span className="project-cost-item">
          {row.slice && <i className="project-cost-swatch" style={{ backgroundColor: row.slice.color }} aria-hidden />}
          <span>{row.label}</span>
          <Popover content={row.basis} trigger="click"><Button className="project-cost-info" type="text" size="small" aria-label={row.label + '计算口径'} icon={<InfoCircleOutlined />} /></Popover>
        </span> },
        { title: '金额（元）', key: 'amount', align: 'right', className: 'project-cost-number', render: (_, row) => metricPermitted(row.metric) ? operatingAmount(row.metric?.value) : '无权限' },
        { title: '占比', key: 'share', align: 'right', hidden: !slices.length, className: 'project-cost-share', render: (_, row) => row.slice ? row.slice.percentage.toFixed(1) + '%' : '—' },
        { title: '数据状态', key: 'quality', render: (_, row) => {
          if (!metricPermitted(row.metric)) return '无权限';
          if (readinessStatus) return readinessStatus;
          return row.metric?.complete && row.metric.confirmed
            ? <span className="project-cost-checked"><CheckCircleOutlined aria-hidden />已核对</span>
            : <Quality metric={row.metric} />;
        } },
        { title: '计算口径', dataIndex: 'basis', className: 'project-cost-basis' },
      ]} />
    </div> : <Typography.Text type="secondary">无成本查看权限</Typography.Text>}
  </section>;
}

function readinessMetricStatus(readiness: OutputReadiness) {
  if (readiness.source_status === 'UNCONFIGURED') return '待配置';
  if (readiness.source_status === 'NEEDS_VALIDATION') return '待校验';
  if (readiness.source_status === 'DISABLED') return '来源已停用';
  if (readiness.sync_status !== 'SUCCEEDED') return syncStatusLabels[readiness.sync_status] ?? '待同步';
  return null;
}

function readinessNotice(readiness: OutputReadiness) {
  if (readiness.source_status === 'UNCONFIGURED') return { title: '未配置产出表', description: '请先配置产出表，再同步数据。', type: 'info' as const };
  if (readiness.source_status === 'NEEDS_VALIDATION') return { title: '产出表待校验', description: '请完成产出表校验后再同步。', type: 'warning' as const };
  if (readiness.source_status === 'DISABLED') return { title: '产出来源已停用', description: '请维护产出表后再同步。', type: 'warning' as const };
  const descriptions: Record<string, string> = {
    NOT_SYNCED: '产出表已配置，请先同步数据。',
    QUEUED: '产出同步任务正在排队。',
    RUNNING: '产出同步任务正在处理。',
    PENDING_APPROVAL: '产出补采申请待审核。',
    PARTIAL: '同步已部分完成，请核对异常记录。',
    FAILED: '最近一次同步失败，请修复后重试。',
    REJECTED: '同步补采申请未通过，请检查后重试。',
    CANCELED: '同步任务已取消，请重新同步。',
  };
  return readiness.sync_status === 'SUCCEEDED' ? null : {
    title: syncStatusLabels[readiness.sync_status] ?? '产出数据待核对',
    description: descriptions[readiness.sync_status] ?? '请核对产出来源后再计算成本与利润。',
    type: 'warning' as const,
  };
}

function settlementStatus(settlement: Schema['ApprovedSettlementCostOut']) {
  if (settlement.issues.includes('incompatible:approval_cost_currency')) return '待核对';
  if (settlement.pending_count > 0) return '归集处理中';
  if (!settlement.complete) return '待核对';
  return settlement.record_count > 0 ? '已归集' : '暂无结算';
}

export function ProjectCostProfit(props: Props) {
  return <CostFilters key={props.projectId} {...props} />;
}

function CostFilters({ projectId, navigate, memberActions }: Props) {
  const today = dayjs(formatDateTime(new Date().toISOString()).slice(0, 10));
  const [mode, setMode] = useState('all');
  const [range, setRange] = useState<Range>();
  const [draft, setDraft] = useState<Range>();
  const [detailTab, setDetailTab] = useState('settlement');
  const [reportSlot, setReportSlot] = useState<HTMLDivElement | null>(null);
  const monthRange = (month: dayjs.Dayjs) => ({ date_from: month.startOf('month').format('YYYY-MM-DD'), date_to: (month.endOf('month').isAfter(today) ? today : month.endOf('month')).format('YYYY-MM-DD') });
  const apply = (next?: Range) => { setRange(next); };
  const query = useMemo(() => ({ ...range, offset: 0, limit: 50 }), [range]);
  return <section className="project-cost-profit" aria-label="项目成本与利润">
    <div className="project-cost-toolbar">
      <Space wrap>
        <Segmented aria-label="成本统计范围" value={mode} options={[{ label: '项目全部期间', value: 'all' }, { label: '按月', value: 'month' }, { label: '自定义', value: 'custom' }]} onChange={value => { setMode(value); if (value === 'all') apply(); if (value === 'month') apply(monthRange(today)); if (value === 'custom') setDraft(range); }} />
        {mode === 'month' && <DatePicker picker="month" aria-label="成本统计月份" allowClear={false} value={dayjs(range?.date_from)} disabledDate={day => day.startOf('month').isAfter(today)} onChange={day => { if (day) apply(monthRange(day)); }} />}
        {mode === 'custom' && <><DatePicker.RangePicker aria-label="成本起止日期" value={draft ? [dayjs(draft.date_from), dayjs(draft.date_to)] : null} disabledDate={day => day.isAfter(today, 'day')} onChange={days => setDraft(days?.[0] && days[1] ? { date_from: days[0].format('YYYY-MM-DD'), date_to: days[1].format('YYYY-MM-DD') } : undefined)} /><Button disabled={!draft} onClick={() => apply(draft)}>查询</Button></>}
      </Space>
      <div className="project-cost-actions" role="group" aria-label="经营操作">
        {(!memberActions || memberActions.includes("weekly_read")) && <div ref={setReportSlot} className="project-cost-report-slot" />}
        {!memberActions && <Button icon={<SettingOutlined aria-hidden />} onClick={() => navigate(`/projects/${projectId}/pricing`)}>维护经营参数</Button>}
      </div>
    </div>
    <CostResults key={`${projectId}:${JSON.stringify(query)}`} projectId={projectId} query={query} navigate={navigate} memberActions={memberActions} detailTab={detailTab} onDetailTabChange={setDetailTab} reportSlot={reportSlot} />
  </section>;
}

type CostResultsProps = Props & {
  query: Partial<Range> & { offset: number; limit: number };
  detailTab: string;
  reportSlot: HTMLDivElement | null;
  onDetailTabChange: (key: string) => void;
};

function CostResults({ projectId, query, navigate, memberActions, detailTab, onDetailTabChange, reportSlot }: CostResultsProps) {
  const [syncOpen, setSyncOpen] = useState(false);
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/projects/{project_id}/cost-profit', { params: { path: { project_id: projectId }, query }, signal })), [projectId, query]), { refreshOnPermissionsChanged: true });
  const data = state.data;
  const loadCosts = usePeriodLoader(useCallback((signal: AbortSignal) => readPersonCosts(projectId, query, data!, signal), [projectId, query, data]));
  const loadValues = usePeriodLoader(useCallback((signal: AbortSignal) => readPersonValues(projectId, data!.date_from!, data!.date_to!, signal), [projectId, data]));
  const loadValueRows = useCallback(async () => (await loadValues()).rows, [loadValues]);
  if (!data) return <ResourceState error={state.error} reload={state.reload} />;
  const readiness: OutputReadiness = data.output_readiness ?? {
    source_status: 'CONFIGURED',
    sync_status: 'SUCCEEDED',
    latest_job_id: null,
    latest_sync_at: null,
    can_manage: false,
    can_sync: false,
  };
  const hasCalculatedData = data.row_count > 0
    || [...Object.values(data.totals), ...Object.values(data.components)].some(metric => metric?.value != null);
  const suppressQuality = !hasCalculatedData
    && (readiness.source_status !== 'CONFIGURED' || readiness.sync_status !== 'SUCCEEDED');
  const notice = readinessNotice(readiness);
  const syncDates = data.date_from && data.date_to ? { from: data.date_from, to: data.date_to } : null;
  const openConfiguration = () => navigate(`/projects/${projectId}/startup/OUTPUT`);
  const action = notice && (
    readiness.source_status === 'UNCONFIGURED' && readiness.can_manage
      ? <Button onClick={openConfiguration}>配置产出表</Button>
      : readiness.source_status !== 'CONFIGURED' && readiness.can_manage
        ? <Button onClick={openConfiguration}>维护产出表</Button>
        : readiness.source_status === 'CONFIGURED' && readiness.can_sync && syncDates
          ? <Button onClick={() => setSyncOpen(true)}>{readiness.sync_status === 'NOT_SYNCED' ? '同步产出' : '重新同步'}</Button>
          : null
  );
  const visibleIssues = suppressQuality ? data.issues.filter(issue => issue.code !== 'no_records') : data.issues;
  const partialLabelCost = !data.totals.cost?.complete && data.totals.cost?.value != null &&
    visibleIssues.some(issue => issue.code === 'missing:monthly_cost_label' || issue.code === 'missing:monthly_cost_rate');
  const reportsPath = data.date_from && data.date_to
    ? reportLink({}, { start: data.date_from, end: data.date_to }, projectId)
    : memberActions?.includes("weekly_read") ? `/workbench?tab=reports&project=${projectId}` : null;
  const longPeriod = Boolean(data.date_from && data.date_to && dayjs(data.date_to).diff(dayjs(data.date_from), 'day') > 366);
  const tabs: NonNullable<TabsProps['items']> = [];
  const settlement = data.approved_settlement;
  if (settlement?.permitted === true) {
    const amount = (value: string | null) => {
      const formatted = operatingAmount(value);
      return formatted === '—' || !settlement.currency ? formatted : <><span>{formatted}</span> {settlement.currency}</>;
    };
    tabs.push({
      key: 'settlement',
      label: '财务结算成本',
      icon: <AccountBookOutlined aria-hidden />,
      children: <section aria-label="项目付款"><Descriptions bordered size="small" items={[
        { key: 'amount', label: '已归集金额', children: amount(settlement.value) },
        { key: 'subtotal', label: '已知小计', children: amount(settlement.subtotal) },
        { key: 'count', label: '归集单数', children: settlement.record_count },
        { key: 'pending', label: '待归集', children: settlement.pending_count },
        { key: 'state', label: '归集状态', children: settlementStatus(settlement) },
        { key: 'period', label: '期间状态', children: settlement.undated_count > 0 ? '日期缺失' : settlement.period_complete ? '完整' : '待核对' },
        { key: 'undated', label: '缺日期数', children: settlement.undated_count },
        { key: 'undatedAmount', label: '缺日金额', children: amount(settlement.undated_amount) },
      ]} /></section>,
    });
  }
  const actual = data.actual;
  if (actual && ['value', 'cost', 'profit'].every(key => metricPermitted(data.totals[key]))) {
    const metrics = [
      ['验收不含税金额', actual.acceptance_net], ['真实产值', actual.invoiced_net],
      ['真实成本', actual.cost], ['公司承担成本', actual.company_borne_cost], ['真实利润', actual.profit],
    ] as const;
    const issues = [...new Set(metrics.flatMap(([, metric]) => metric.issues.map(operatingIssueLabel)))];
    tabs.push({
      key: 'actual', label: '期间真实利润',
      children: <section aria-label="期间真实利润">
        <Descriptions bordered size="small" items={metrics.map(([label, metric]) => ({
          key: label, label, children: metric.complete ? operatingAmount(metric.value)
            : metric.subtotal != null ? '已知小计 ' + operatingAmount(metric.subtotal) : '待核对',
        }))} />
        {issues.length > 0 && <Alert type="warning" showIcon title={issues.join('、')} />}
      </section>,
    });
  }
  if (!memberActions && syncDates && amountAllowed(data, 'value') && metricPermitted(data.totals.value)) {
    tabs.push({
      key: 'person-value',
      label: '人员产值明细',
      icon: <TeamOutlined aria-hidden />,
      children: <ProjectPersonValueDetails loadOther={data.can_view_details && amountAllowed(data, 'cost') ? loadCosts : undefined} load={loadValues} />,
    });
  }
  if (data.can_view_details && amountAllowed(data, 'cost')) {
    tabs.push({
      key: 'personnel',
      label: '人员成本明细',
      icon: <TeamOutlined aria-hidden />,
      children: <section aria-label="人员成本明细"><PersonCostDetails loadOther={syncDates && metricPermitted(data.totals.value) && amountAllowed(data, 'value') ? loadValueRows : undefined} load={loadCosts} /></section>,
    });
  }
  return <>
    {reportSlot && reportsPath && createPortal(
      <Button icon={<FileTextOutlined aria-hidden />} onClick={() => navigate(longPeriod ? `${reportsPath}&reportStatus=CONFIRMED` : reportsPath)}>
        {longPeriod ? '查看已提交周报' : '查看经营周报'}
      </Button>, reportSlot,
    )}
    {notice && <Alert type={notice.type} showIcon title={notice.title} description={notice.description} action={action} />}
    <section className="project-cost-summary" aria-label="期间经营指标">
      <div className="project-cost-context">
        <span><CalendarOutlined aria-hidden />{data.scope === 'all' ? '项目全部期间' : '当前查询期间'}<b>{data.date_from && data.date_to ? `${data.date_from} 至 ${data.date_to}` : '暂无可统计期间'}</b></span>
        <span><ClockCircleOutlined aria-hidden />本次查询 {formatDateTime(data.computed_at)}</span>
      </div>
      <div className="project-cost-overview">
        <section className="project-cost-trend" aria-label="每日经营趋势">
          <h3>每日经营趋势</h3>
          {syncDates && hasCalculatedData && (['value', 'cost', 'profit'] as const).some(key => metricPermitted(data.totals[key]) && amountAllowed(data, key))
            ? <ProjectCostTrend summary={data} />
            : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可展示的趋势数据" />}
        </section>
      <div className="project-cost-totals">{Object.entries(labels).map(([key, label]) => {
        const metric = data.totals[key];
        const permitted = metricPermitted(metric) && (key === 'margin' ? marginAllowed(data)
          : key === 'cost' ? amountAllowed(data, 'cost')
          : key === 'profit' ? amountAllowed(data, 'profit') : amountAllowed(data, 'value'));
        const isProfit = key === 'profit' || key === 'margin';
        const formatted = key === 'margin' ? percent(metric?.value) : operatingAmount(metric?.value);
        const deferred = key !== 'cost' && !metric?.complete && metric?.issues.includes('missing:deferred_quote');
        const value = permitted ? deferred ? '待补报价' : formatted : '无权限';
        const tone = !permitted || formatted === '—' ? 'muted' : isProfit && Number(metric?.value) !== 0
          ? Number(metric?.value) < 0 ? 'negative' : 'positive' : undefined;
        return <div key={key} className="project-cost-total" data-metric={key}>
          <Typography.Text type="secondary">{key === 'cost' && partialLabelCost ? '已算成本' : label}{key !== 'margin' ? '（元）' : ''}</Typography.Text>
          <strong data-tone={tone}>{value}</strong>
          {permitted && key === 'value' && <Typography.Text type="secondary">按本项目产量表</Typography.Text>}
          {permitted && !metric?.complete && metric?.subtotal != null && <Typography.Text>已知小计：{operatingAmount(metric.subtotal)}</Typography.Text>}
          {permitted && <Quality metric={metric} suppressed={suppressQuality} />}
        </div>;
      })}</div>
      </div>
    </section>
    {longPeriod && <Typography.Text type="secondary">跨年范围查看全部已提交周报；未提交周请按月核对。</Typography.Text>}
    {visibleIssues.length > 0 && <Alert type="warning" showIcon title={`${new Set(visibleIssues.map(issue => issue.message)).size} 项经营数据需核对`} description={<><ul>{[...new Set(visibleIssues.map(issue => issue.message))].map(message => <li key={message}>{message}</li>)}</ul>{data.missing_week_count > 0 && <span>{data.missing_week_count} 周缺少产出来源，未按零计入。</span>}</>} />}
    <CostBreakdown data={data} readinessStatus={suppressQuality ? readinessMetricStatus(readiness) : null} />
    {tabs.length > 0 && <Tabs className="project-cost-detail-tabs" aria-label="经营明细"
      activeKey={tabs.some(tab => tab.key === detailTab) ? detailTab : tabs[0].key}
      onChange={onDetailTabChange} items={tabs} />}
    {!data.can_view_details && <Typography.Text type="secondary">{!amountAllowed(data, 'cost') ? '无人员成本明细查看权限。' : '人员成本明细需「查看项目人员成本明细」权限。'}</Typography.Text>}
    {syncOpen && syncDates && <ProjectMetricSync projectId={projectId} from={syncDates.from} to={syncDates.to} onClose={() => setSyncOpen(false)} onSaved={() => { setSyncOpen(false); state.reload(); }} onDenied={error => { setSyncOpen(false); state.deny(error); }} />}
  </>;
}
