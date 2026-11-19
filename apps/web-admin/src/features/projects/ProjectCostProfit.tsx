import { amountAllowed, marginAllowed, metricPermitted } from '../operations/amountVisibility';
import { useCallback, useMemo, useState } from 'react';
import { Alert, Button, DatePicker, Descriptions, Empty, Segmented, Space, Table, Tag, Typography } from 'antd';
import dayjs from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { operatingAmount } from '../operations/amountDisplay';
import { operatingIssueLabel } from '../operations/issueLabels';
import { reportLink } from '../operations/reportLink';
import { CostMethod, CostQuantity, CostQuantitySource, CostUnitPrice } from '../operations/costBasisPresentation';
import { result, type Schema } from './api';
import { useResource } from './useResource';
import { ResourceState } from './ResourceState';
import './project-cost-profit.css';

type Range = { date_from: string; date_to: string };
type Props = { projectId: number; navigate: (path: string) => void };
type Metric = Schema['ProjectCostMetric'];
const labels = { value: '产值', cost: '理论成本', profit: '利润', margin: '利润率' };
const components = [
  ['internal_cost', '内部出勤成本', '岗位结算成本与内部培训人天成本'],
  ['external_cost', '外部成本', '外部产出对应的计时或计件成本'],
  ['subsidy', '项目补贴', '来自经营周报；非整周期间按公司工作日分摊'],
  ['extra_cost', '额外成本', '来自经营周报；非整周期间按公司工作日分摊'],
  ['external_trial_cost', '其中：试标成本', '已包含在外部成本中，不再计入一次总成本'],
];

function percent(value: string | null | undefined) {
  if (value == null) return '—';
  const match = /^(-?)(\d+)(?:\.(\d*))?$/.exec(value);
  if (!match) return '—';
  const decimals = (match[3] ?? '').padEnd(2, '0');
  return `${operatingAmount(`${match[1]}${BigInt(match[2]) * 100n + BigInt(decimals.slice(0, 2))}.${decimals.slice(2) || '0'}`)}%`;
}

function Quality({ metric }: { metric?: Metric }) {
  if (!metricPermitted(metric)) return null;
  return <Space size={4} wrap>{!metric?.complete && <Tag color="warning">{metric?.issues.includes('zero:value') ? '产值为0，无法计算' : '数据不完整'}</Tag>}{metric && !metric.confirmed && <Tag>含未确认数据</Tag>}</Space>;
}

function settlementStatus(settlement: Schema['ApprovedSettlementCostOut']) {
  if (settlement.pending_count > 0) return '归集处理中';
  if (!settlement.complete) return '待核对';
  return settlement.record_count > 0 ? '已归集' : '暂无结算';
}

export function ProjectCostProfit(props: Props) {
  return <CostFilters key={props.projectId} {...props} />;
}

function CostFilters({ projectId, navigate }: Props) {
  const today = dayjs(formatDateTime(new Date().toISOString()).slice(0, 10));
  const [mode, setMode] = useState('all');
  const [range, setRange] = useState<Range>();
  const [draft, setDraft] = useState<Range>();
  const [offset, setOffset] = useState(0);
  const monthRange = (month: dayjs.Dayjs) => ({ date_from: month.startOf('month').format('YYYY-MM-DD'), date_to: (month.endOf('month').isAfter(today) ? today : month.endOf('month')).format('YYYY-MM-DD') });
  const apply = (next?: Range) => { setRange(next); setOffset(0); };
  const query = useMemo(() => ({ ...range, offset, limit: 50 }), [range, offset]);
  return <section className="project-cost-profit" aria-label="项目成本与利润">
    <div className="project-cost-toolbar">
      <Space wrap>
        <Segmented aria-label="成本统计范围" value={mode} options={[{ label: '项目全部期间', value: 'all' }, { label: '按月', value: 'month' }, { label: '自定义', value: 'custom' }]} onChange={value => { setMode(value); if (value === 'all') apply(); if (value === 'month') apply(monthRange(today)); if (value === 'custom') setDraft(range); }} />
        {mode === 'month' && <DatePicker picker="month" aria-label="成本统计月份" allowClear={false} value={dayjs(range?.date_from)} disabledDate={day => day.startOf('month').isAfter(today)} onChange={day => { if (day) apply(monthRange(day)); }} />}
        {mode === 'custom' && <><DatePicker.RangePicker aria-label="成本起止日期" value={draft ? [dayjs(draft.date_from), dayjs(draft.date_to)] : null} disabledDate={day => day.isAfter(today, 'day')} onChange={days => setDraft(days?.[0] && days[1] ? { date_from: days[0].format('YYYY-MM-DD'), date_to: days[1].format('YYYY-MM-DD') } : undefined)} /><Button disabled={!draft} onClick={() => apply(draft)}>查询</Button></>}
      </Space>
      <Button onClick={() => navigate(`/projects/${projectId}/pricing`)}>维护经营参数</Button>
    </div>
    <CostResults key={`${projectId}:${JSON.stringify(query)}`} projectId={projectId} query={query} navigate={navigate} onPage={setOffset} />
  </section>;
}

function CostResults({ projectId, query, navigate, onPage }: Props & { query: Partial<Range> & { offset: number; limit: number }; onPage: (offset: number) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/projects/{project_id}/cost-profit', { params: { path: { project_id: projectId }, query }, signal })), [projectId, query]), { refreshOnPermissionsChanged: true });
  const data = state.data;
  if (!data) return <ResourceState error={state.error} reload={state.reload} />;
  const entries = components.filter(([key]) => key !== 'external_trial_cost' || Boolean(Number(data.components[key]?.value))).map(([key, label, basis]) => ({ key, label, basis, metric: data.components[key] }));
  const reportsPath = data.date_from && data.date_to ? reportLink({}, { start: data.date_from, end: data.date_to }, projectId) : null;
  const longPeriod = Boolean(data.date_from && data.date_to && dayjs(data.date_to).diff(dayjs(data.date_from), 'day') > 366);
  return <>
    <div className="project-cost-context"><Typography.Text>{data.scope === 'all' ? '项目全部期间' : '当前查询期间'}：{data.date_from && data.date_to ? `${data.date_from} 至 ${data.date_to}` : '暂无可统计期间'}</Typography.Text><Typography.Text type="secondary">本次查询：{formatDateTime(data.computed_at)}</Typography.Text></div>
    <div className="project-cost-totals">{Object.entries(labels).map(([key, label]) => {
      const permitted = metricPermitted(data.totals[key]) && (key !== 'margin' || marginAllowed(data));
      return <div key={key} className="project-cost-total"><Typography.Text type="secondary">{label}{key !== 'margin' ? '（元）' : ''}</Typography.Text><strong>{!permitted ? '无权限' : key === 'margin' ? percent(data.totals[key]?.value) : operatingAmount(data.totals[key]?.value)}</strong>{permitted && <Quality metric={data.totals[key]} />}</div>;
    })}</div>
    {data.issues.length > 0 && <Alert type="warning" showIcon title={`${new Set(data.issues.map(issue => issue.message)).size} 项经营数据需核对`} description={<><ul>{[...new Set(data.issues.map(issue => issue.message))].map(message => <li key={message}>{message}</li>)}</ul>{data.missing_week_count > 0 && <span>{data.missing_week_count} 周缺少产出来源，未按零计入。</span>}</>} />}
    {data.approved_settlement?.permitted === true && <section aria-label="项目付款"><h3>财务结算成本</h3><Descriptions bordered size="small" items={[
      { key: 'amount', label: '已归集金额', children: operatingAmount(data.approved_settlement.value) },
      { key: 'subtotal', label: '已知小计', children: operatingAmount(data.approved_settlement.subtotal) },
      { key: 'count', label: '归集单数', children: data.approved_settlement.record_count },
      { key: 'pending', label: '待归集', children: data.approved_settlement.pending_count },
      { key: 'state', label: '归集状态', children: settlementStatus(data.approved_settlement) },
      { key: 'period', label: '期间状态', children: data.approved_settlement.undated_count > 0 ? '日期缺失' : data.approved_settlement.period_complete ? '完整' : '待核对' },
      { key: 'undated', label: '缺日期数', children: data.approved_settlement.undated_count },
      { key: 'undatedAmount', label: '缺日金额', children: operatingAmount(data.approved_settlement.undated_amount) },
    ]} /></section>}
    <section aria-label="成本构成"><h3>成本构成</h3>{!amountAllowed(data, 'cost') ? <Typography.Text type="secondary">无成本查看权限</Typography.Text> : <Table bordered size="small" rowKey="key" pagination={false} dataSource={entries} scroll={{ x: 620 }} columns={[
      { title: '成本项目', dataIndex: 'label', width: 150 },
      { title: '金额（元）', key: 'amount', width: 145, align: 'right', render: (_, row) => metricPermitted(row.metric) ? operatingAmount(row.metric?.value) : '无权限' },
      { title: '数据状态', key: 'quality', width: 150, render: (_, row) => row.metric?.complete && row.metric.confirmed ? '已核对' : <Quality metric={row.metric} /> },
      { title: '计算口径', dataIndex: 'basis' },
    ]} />}</section>
    {data.can_view_details ? <section aria-label="人员成本明细"><h3>人员成本明细</h3><Table<Schema['ProjectCostLine']> bordered size="small" rowKey="id" dataSource={data.rows} scroll={{ x: 1250 }} locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无当前版本的人员成本明细" /> }} pagination={{ current: Math.floor(data.offset / data.limit) + 1, pageSize: data.limit, total: data.row_count, showSizeChanger: false, onChange: page => onPage((page - 1) * data.limit) }} columns={[
      { title: '日期', dataIndex: 'work_date', width: 110 },
      { title: '员工编号', dataIndex: 'employee_no', width: 120, render: value => value || '未关联' },
      { title: '姓名', dataIndex: 'person_name', width: 100, render: value => value || '未知' },
      { title: '公司职位', dataIndex: 'position_name', width: 150, render: value => value || '—' },
      { title: '类别', dataIndex: 'source_kind', width: 80, render: value => value === 'internal' ? '内部' : value === 'external' ? '外部' : '未明确' },
      { title: '成本结算方式', key: 'cost_method', width: 150, render: (_, row) => <CostMethod row={row} /> },
      { title: '来源字段', key: 'cost_source', width: 110, render: (_, row) => <CostQuantitySource row={row} /> },
      { title: '成本计费量', key: 'cost_quantity', width: 130, align: 'right', render: (_, row) => <CostQuantity row={row} /> },
      { title: '成本单价', key: 'cost_unit_price', width: 150, align: 'right', render: (_, row) => <CostUnitPrice row={row} /> },
      { title: '成本生效月份', dataIndex: 'cost_month', width: 120, render: value => value || '—' },
      { title: '附加试标费用（已含）', dataIndex: 'additional_trial_cost', hidden: !data.rows.some(row => Number(row.additional_trial_cost)), width: 150, align: 'right', render: operatingAmount },
      { title: '成本金额（元）', dataIndex: 'amount', width: 130, align: 'right', render: operatingAmount },
      { title: '来源', key: 'source', width: 150, render: (_, row) => <span>产出记录 #{row.id}</span> },
      { title: '核对情况', dataIndex: 'issues', width: 180, render: (issues: string[]) => issues.length ? issues.map(operatingIssueLabel).join('；') : '无缺项' },
    ]} /></section> : <Typography.Text type="secondary">{!amountAllowed(data, 'cost') ? '无人员成本明细查看权限。' : '人员成本明细需成本管理权限。'}</Typography.Text>}
    <Space wrap>{reportsPath && <Button onClick={() => navigate(longPeriod ? `${reportsPath}&reportStatus=CONFIRMED` : reportsPath)}>{longPeriod ? '查看已提交周报' : '查看经营周报'}</Button>}{longPeriod && <Typography.Text type="secondary">跨年范围查看全部已提交周报；未提交周请按月核对。</Typography.Text>}</Space>
  </>;
}
