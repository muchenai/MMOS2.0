import { useEffect, useState } from 'react';
import { Button, Descriptions, Space, Table, Tag, Tooltip, type TableColumnsType } from 'antd';
import { outputApi } from '../output/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import type { WeeklyReport } from './reportApi';
import { CostMethod, CostQuantity, CostQuantitySource, CostUnitPrice } from './costBasisPresentation';
import { calculationDetail, formatWeeklyNumber, type CalculatedReport, type CalculationDetail, type CalculationMetric, type CalculationRow } from './weeklyCalculationModel';

const scalarKeys = { automatic_quantity: 'automatic_quantity', value: 'output_value', cost: 'total_cost', profit: 'profit', margin: 'profit_margin' } as const;
export function WeeklyAmount({ report, metricKey }: { report: CalculatedReport; metricKey: keyof typeof scalarKeys | 'internal_cost' | 'external_cost' }) {
  const metric = calculationDetail(report)?.metrics.find(item => item.key === metricKey);
  const fallback = metricKey === 'internal_cost' || metricKey === 'external_cost' ? null : report[scalarKeys[metricKey]];
  return <MetricAmount metric={metric} fallback={fallback} kind={metricKey === 'automatic_quantity' ? 'quantity' : metricKey === 'margin' ? 'percent' : 'money'} allowSubtotal={metricKey !== 'profit' && metricKey !== 'margin'} />;
}

export function WeeklyMetricAmount({ report, metric }: { report: CalculatedReport; metric: WeeklyReport['metrics'][number] }) {
  const detailMetric = calculationDetail(report)?.metrics.find(item => item.key === metric.key);
  const kind = metric.unit === '元' ? 'money' : metric.unit === '%' ? 'percent' : 'quantity';
  return <span title={detailMetric ? undefined : metric.issues.join('；')}><MetricAmount metric={detailMetric} fallback={metric.value} kind={kind} />{metric.unit && metric.unit !== '%' && <span className="weekly-note"> {metric.unit}</span>}{!detailMetric && !metric.complete && <span className="weekly-note"> · 待补齐</span>}</span>;
}

function MetricAmount({ metric, fallback, kind = 'money', allowSubtotal = true }: { metric?: CalculationMetric; fallback?: string | null; kind?: 'money' | 'quantity' | 'percent'; allowSubtotal?: boolean }) {
  const value = metric ? !allowSubtotal && !metric.complete ? null : metric.value ?? (allowSubtotal ? metric.subtotal : null) : fallback;
  const partial = metric && !metric.complete;
  const formatted = formatWeeklyNumber(value, kind);
  const explanation = metric ? [`已知${metric.known_count}项，缺${metric.missing_count}项`, ...metric.issues.map(issue => issue.message)].join('；') : undefined;
  return <span className="weekly-amount"><span className={`weekly-number${value && Number(value) < 0 ? ' weekly-negative' : ''}`}>{formatted}</span>{partial && <Tooltip title={explanation}><span className="weekly-subtotal">{allowSubtotal && formatted !== '—' ? '已知小计' : '待补齐'} · 缺{metric.missing_count}项</span></Tooltip>}</span>;
}

export function WeeklyQuality({ report, issues }: { report: CalculatedReport; issues: { message: string }[] }) {
  const detail = calculationDetail(report);
  const status = detail?.status;
  const messages = detail ? detail.issues.map(issue => `${issue.message}（${issue.count}项）`) : issues.map(issue => issue.message);
  return <Tooltip title={messages.join('；') || undefined}><Tag color={status === 'COMPLETE' ? 'success' : 'warning'}>{status === 'COMPLETE' ? '数据完整' : status === 'PARTIAL' ? '数据不完整' : status === 'UNAVAILABLE' ? '数据不可用' : issues.length ? '数据待核对' : '待核验'}</Tag></Tooltip>;
}

export function WeeklyCalculationTables({ detail }: { detail: CalculationDetail | null | undefined }) {
  const common: TableColumnsType<CalculationRow> = [
    { title: '日期', dataIndex: 'date', width: 112, fixed: 'left' },
    { title: '人员', key: 'person', width: 150, render: (_, row) => <>{row.person_name || '未识别人员'}<div className="weekly-note">{row.employee_no || '无员工编号'}</div></> },
  ];
  const issueColumn: TableColumnsType<CalculationRow>[number] = { title: '核对项', key: 'issues', width: 200, render: (_, row) => row.issues.map(issue => issue.message).join('；') || '—' };
  const numberColumn = (title: string, field: 'quantity' | 'settlement_hours' | 'attendance_hours' | 'unit_price' | 'hourly_cost' | 'value' | 'cost' | 'additional_trial_cost', kind: 'money' | 'quantity' = 'money'): TableColumnsType<CalculationRow>[number] => ({
    title, key: field, align: 'right', width: 130,
    render: (_, row) => {
      const value = row[field];
      const amount = <span className={`weekly-number${value && Number(value) < 0 ? ' weekly-negative' : ''}`}>{formatWeeklyNumber(value, kind)}</span>;
      return field === 'hourly_cost' && value !== null ? <Tooltip title={`计算使用原始精度：${value} 元/小时`}>{amount}</Tooltip> : amount;
    },
  });
  const piecework = ['计件', 'PIECEWORK'].includes(detail?.pricing_method ?? '');
  const timeBased = ['包时', '包天', '包月', 'HOURLY', 'DAILY', 'MONTHLY'].includes(detail?.pricing_method ?? '');
  const table = (columns: TableColumnsType<CalculationRow>) => detail?.rows.length ? <Table<CalculationRow> rowKey="source_id" size="small" dataSource={detail.rows} columns={columns} scroll={{ x: 1050 }} pagination={{ defaultPageSize: 20, showSizeChanger: false, hideOnSinglePage: true }} /> : <p className="weekly-note">{detail ? '当前授权范围内暂无明细行。' : '此版本暂无逐行计算明细，请刷新后核对来源。'}</p>;
  return <>
    <section className="weekly-report-section"><h3>产值明细</h3><p className="weekly-note">{detail?.trial_only ? '试标阶段产值为0；成本按出勤工时乘岗位小时成本计算。' : '自动行产值按有效产量或结算工时计算；采用人工核定计费量时，周产值使用人工核定值，不向明细行分摊，行产值显示“—”。成本仍按每行出勤工时或产出量独立计算。'}</p>{table([...common, numberColumn(detail?.trial_only ? '试标出勤（小时）' : piecework ? '有效产量（件）' : timeBased ? '结算工时（小时）' : '数量', detail?.trial_only ? 'attendance_hours' : timeBased ? 'settlement_hours' : 'quantity', 'quantity'), numberColumn('计价单价（元）', 'unit_price'), numberColumn('行产值（元）', 'value'), issueColumn])}</section>
    <section className="weekly-report-section"><h3>成本明细</h3><p className="weekly-note">内部人员按出勤工时计算岗位成本；外部人员按已配置的成本结算方式，使用出勤工时或产出量。每条记录只采用一种成本方式；行成本已包含该行附加试标费用，不重复计入合计。</p>{table([...common, { title: '职位', dataIndex: 'position_name', width: 130, render: value => value ?? '—' }, { title: '成本结算方式', key: 'cost_method', width: 160, render: (_, row) => <CostMethod row={row} /> }, { title: '来源字段', key: 'cost_source', width: 110, render: (_, row) => <CostQuantitySource row={row} /> }, { title: '成本计费量', key: 'cost_quantity', width: 130, align: 'right', render: (_, row) => <CostQuantity row={row} /> }, { title: '成本生效月份', dataIndex: 'cost_effective_month', width: 130, render: (value: string | null | undefined) => value ?? '—' }, { title: '成本单价', key: 'cost_unit_price', width: 150, align: 'right', render: (_, row) => <CostUnitPrice row={row} /> }, numberColumn('附加试标费用（已含）', 'additional_trial_cost'), numberColumn('行成本（元）', 'cost'), issueColumn])}</section>
  </>;
}

export function WeeklyCostBreakdown({ report }: { report: CalculatedReport }) {
  const metrics = calculationDetail(report)?.metrics.filter(metric => ['internal_cost', 'external_cost', 'external_trial_cost'].includes(metric.key)) ?? [];
  return metrics.length ? <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={metrics.map(metric => ({ key: metric.key, label: `${metric.label}（${metric.unit}）`, children: <MetricAmount metric={metric} /> }))} /> : null;
}

export function WeeklyStaffing({ report }: { report: CalculatedReport & Pick<WeeklyReport, 'metrics'> }) {
  const positions = calculationDetail(report)?.position_attendance;
  const hasPositions = positions !== null && positions !== undefined;
  const otherMetrics = report.metrics.filter(metric => metric.section === 'staffing' && (!hasPositions || !metric.key.endsWith('_days')));
  return <section className="weekly-report-section"><h3>人员与出勤</h3>
    {hasPositions && <>
      <p className="weekly-note">按产出表每日人员记录关联人员主库当前岗位；岗位出勤人天＝出勤工时合计÷8，人数按已关联人员去重。</p>
      <Table rowKey={row => row.position_name ?? '__unmatched__'} size="small" dataSource={positions} pagination={false} scroll={{ x: 730 }} columns={[
        { title: '岗位', dataIndex: 'position_name', width: 250, render: value => value ?? '未关联岗位' },
        { title: '已关联人数', dataIndex: 'person_count', align: 'right', width: 110 },
        { title: '出勤工时', dataIndex: 'attendance_hours', align: 'right', width: 110, render: value => formatWeeklyNumber(value, 'quantity') },
        { title: '出勤人天', dataIndex: 'attendance_days', align: 'right', width: 110, render: value => formatWeeklyNumber(value, 'quantity') },
        { title: '核对情况', key: 'quality', width: 180, render: (_, row) => row.complete ? <Tag color="success">完整</Tag> : <Tooltip title={row.issues.map(issue => issue.message).join('；')}><span className="weekly-subtotal">{row.attendance_hours === null ? '待补齐' : '已知小计'} · {row.missing_count ? `缺${row.missing_count}条` : '来源待核对'}</span></Tooltip> },
      ]} locale={{ emptyText: '暂无本周人员出勤记录' }} />
    </>}
    {otherMetrics.length > 0 && <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={otherMetrics.map(metric => ({ key: metric.key, label: metric.label, children: <WeeklyMetricAmount report={report} metric={metric} /> }))} />}
    {!hasPositions && !otherMetrics.length && <p className="weekly-note">尚无当前版本的人员与出勤计算结果。</p>}
  </section>;
}

function SyncJobLink({ jobId, navigate }: { jobId: number; navigate: (path: string) => void }) {
  const [allowedId, setAllowedId] = useState<number>();
  useEffect(() => {
    const controller = new AbortController();
    const revoke = () => { controller.abort(); setAllowedId(undefined); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    // A denied optional link is not a change to the report's authorization.
    void outputApi.job(jobId, 0, controller.signal, false).then(() => { if (!controller.signal.aborted) setAllowedId(jobId); }).catch(() => { if (!controller.signal.aborted) setAllowedId(undefined); });
    return () => { controller.abort(); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke); };
  }, [jobId]);
  return allowedId === jobId ? <Button type="link" onClick={() => navigate(`/outputs/jobs/${jobId}`)}>查看同步任务 #{jobId}</Button> : <span className="weekly-note">同步任务 #{jobId}</span>;
}

export function WeeklySourceVerification({ detail, issues, warnings = [], navigate, projectId }: { detail?: CalculationDetail | null; issues: { code: string; message: string }[]; warnings?: { code: string; message: string }[]; navigate: (path: string) => void; projectId: number }) {
  const unique = [...new Map(issues.map(issue => [issue.code, issue])).values()];
  const uniqueWarnings = [...new Map(warnings.map(issue => [issue.code, issue])).values()].filter(issue => !detail?.issues.some(existing => existing.code === issue.code || existing.message === issue.message));
  const syncNames: Record<string, string> = { SUCCEEDED: '同步成功', PARTIAL: '部分同步', FAILED: '同步失败', RUNNING: '同步中', PENDING: '等待同步' };
  const sourceUrl = detail?.source_url && /^https?:\/\//i.test(detail.source_url) ? detail.source_url : undefined;
  return <section className="weekly-report-section"><h3>来源核对</h3>
    {detail && <Space wrap className="weekly-source-meta"><span>数据截止 {detail.cutoff}</span>{detail.latest_sync_status && <Tag>{syncNames[detail.latest_sync_status] ?? detail.latest_sync_status}</Tag>}{detail.latest_sync_id !== null && <SyncJobLink jobId={detail.latest_sync_id} navigate={navigate} />}{sourceUrl && <a href={sourceUrl} target="_blank" rel="noopener noreferrer">打开来源表</a>}</Space>}
    {detail ? detail.issues.length ? <ul className="weekly-source-issues">{detail.issues.map(issue => <li key={issue.code}><strong>{issue.message} · {issue.count}项</strong>{issue.dates.length > 0 && <div className="weekly-note">{issue.dates.join('、')}</div>}{/(external_rate|monthly_days|approved_quote|unit_price)/.test(issue.code) && <Button type="link" onClick={() => navigate(`/projects/${projectId}/pricing`)}>前往项目参数</Button>}</li>)}</ul> : <p className="weekly-note">当前计算未发现需补齐的来源项。</p> : unique.length ? <ul>{unique.map(issue => <li key={issue.code}>{issue.message}{/(external_rate|monthly_days|approved_quote|unit_price)/.test(issue.code) && <Button type="link" onClick={() => navigate(`/projects/${projectId}/pricing`)}>前往项目参数</Button>}</li>)}</ul> : <p className="weekly-note">暂无来源核对明细。</p>}
    {detail && uniqueWarnings.length > 0 && <ul className="weekly-note">{uniqueWarnings.map(issue => <li key={issue.code}>{issue.message}</li>)}</ul>}
  </section>;
}
