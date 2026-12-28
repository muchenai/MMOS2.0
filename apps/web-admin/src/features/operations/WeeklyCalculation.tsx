import { amountAllowed, marginAllowed, metricPermitted, quoteAllowed } from './amountVisibility';
import { billingUnitLabel } from './billingQuantityModel';
import { useEffect, useState } from 'react';
import { Button, Descriptions, Space, Table, Tag, Tooltip, type TableColumnsType } from 'antd';
import { outputApi } from '../output/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import type { WeeklyReport } from './reportApi';
import { CostMethod, CostQuantity, CostQuantitySource, CostUnitPrice } from './costBasisPresentation';
import { calculationDetail, formatWeeklyNumber, type CalculatedReport, type CalculationDetail, type CalculationMetric, type CalculationRow } from './weeklyCalculationModel';

const scalarKeys = { automatic_quantity: 'automatic_quantity', value: 'output_value', cost: 'total_cost', profit: 'profit', margin: 'profit_margin' } as const;
export function WeeklyAmount({ report, metricKey }: { report: CalculatedReport; metricKey: keyof typeof scalarKeys | 'internal_cost' | 'external_cost' }) {
  if (metricKey === 'margin' ? !marginAllowed(report) : metricKey !== 'automatic_quantity' && !amountAllowed(report, metricKey === 'value' ? 'value' : metricKey === 'profit' ? 'profit' : 'cost')) return <span className="weekly-note">无权限</span>;
  const metric = calculationDetail(report)?.metrics.find(item => item.key === metricKey);
  const fallback = metricKey === 'internal_cost' || metricKey === 'external_cost' ? null : report[scalarKeys[metricKey]];
  return <MetricAmount metric={metric} fallback={fallback} kind={metricKey === 'automatic_quantity' ? 'quantity' : metricKey === 'margin' ? 'percent' : 'money'} allowSubtotal={metricKey !== 'profit' && metricKey !== 'margin'} />;
}

export function WeeklyMetricAmount({ report, metric }: { report: CalculatedReport; metric: WeeklyReport['metrics'][number] }) {
  if (!metricPermitted(metric) || metric.key === 'formula_price' && !quoteAllowed(report) || ['margin', 'profit_margin'].includes(metric.key) && !marginAllowed(report)) return <span className="weekly-note">无权限</span>;
  const detailMetric = calculationDetail(report)?.metrics.find(item => item.key === metric.key);
  const kind = metric.unit === '元' ? 'money' : metric.unit === '%' ? 'percent' : 'quantity';
  const unit = metric.key === 'automatic_quantity' ? billingUnitLabel(metric.unit) : metric.unit;
  const rawValue = detailMetric ? detailMetric.value ?? detailMetric.subtotal : metric.value;
  const hasValue = formatWeeklyNumber(rawValue, kind) !== '—';
  return <span title={detailMetric ? undefined : metric.issues.join('；')}><MetricAmount metric={detailMetric} fallback={metric.value} kind={kind} />{hasValue && unit && unit !== '%' && <span className="weekly-note"> {unit}</span>}{!detailMetric && !metric.complete && hasValue && <span className="weekly-note"> · 待补齐</span>}</span>;
}

function MetricAmount({ metric, fallback, kind = 'money', allowSubtotal = true }: { metric?: CalculationMetric; fallback?: string | null; kind?: 'money' | 'quantity' | 'percent'; allowSubtotal?: boolean }) {
  if (!metricPermitted(metric)) return <span className="weekly-note">无权限</span>;
  const value = metric ? !allowSubtotal && !metric.complete ? null : metric.value ?? (allowSubtotal ? metric.subtotal : null) : fallback;
  const partial = metric && !metric.complete;
  const formatted = formatWeeklyNumber(value, kind);
  const upstreamPending = Boolean(metric && metric.missing_count === 0);
  const explanation = metric
    ? upstreamPending
      ? (metric.issues.length ? metric.issues.map(issue => issue.message).join('；') : '依赖上游产值或成本指标尚未补齐')
      : [`已知${metric.known_count}项，缺${metric.missing_count}项`, ...metric.issues.map(issue => issue.message)].join('；')
    : undefined;
  const partialLabel = metric
    ? upstreamPending
      ? (allowSubtotal && formatted !== '—' ? '已知小计 · 待上游补齐' : '待上游补齐')
      : `${allowSubtotal && formatted !== '—' ? '已知小计' : '待补齐'} · 缺${metric.missing_count}项`
    : '';
  return <span className="weekly-amount"><span className={`weekly-number${value && Number(value) < 0 ? ' weekly-negative' : ''}`}>{formatted}</span>{partial && <Tooltip title={explanation}><span className="weekly-subtotal">{partialLabel}</span></Tooltip>}</span>;
}

type StatusReport = CalculatedReport & Pick<WeeklyReport, 'issues' | 'scope_issues'> & { confirmation_status: string; calculation_status: string };

export function WeeklyReportStatus({ report, submitted, inclusionReasons }: { report: StatusReport; submitted: boolean; inclusionReasons?: string[] }) {
  function statusTag(label: string, color: string) {
    if (!inclusionReasons?.length) return <Tag color={color}>{label}</Tag>;
    return <Tooltip trigger={['hover', 'focus']} title={<><strong>纳入原因</strong>{inclusionReasons.map(reason => <div key={reason}>{reason}</div>)}</>}>
      <Tag color={color} tabIndex={0}>{label}</Tag>
    </Tooltip>;
  }
  if (!submitted && report.confirmation_status === 'NOT_REQUIRED') return statusTag('本周无需填报', 'default');
  if (!submitted && report.confirmation_status === 'RECONCILIATION_REQUIRED') return statusTag('来源待核对', 'warning');
  const detail = calculationDetail(report);
  const canSeeTotals = (['value', 'cost', 'profit'] as const).every(kind => amountAllowed(report, kind));
  const needsReview = Boolean(report.scope_issues?.length || report.issues.length || detail?.issues.length ||
    (canSeeTotals && (detail?.status === 'PARTIAL' || detail?.status === 'UNAVAILABLE')));
  let notice;
  if (submitted && report.calculation_status === 'FAILED') notice = <Tag color="error">结果未更新</Tag>;
  else if (needsReview) notice = <Tag color="warning">需核对</Tag>;
  else if (submitted && ['PENDING', 'RUNNING'].includes(report.calculation_status)) notice = <Tag color="processing">更新中</Tag>;

  return <Space wrap size={[4, 4]}>
    {statusTag(submitted ? '已提交' : '未提交', submitted ? 'success' : 'default')}
    {notice}
  </Space>;
}

export function WeeklyQuality({ report, issues }: { report: CalculatedReport; issues: { message: string }[] }) {
  const detail = calculationDetail(report);
  if ((['value', 'cost', 'profit'] as const).some(kind => !amountAllowed(report, kind))) {
    return <Tooltip title="部分金额未获授权；请按可见指标核对，受限金额不作为数据缺失。"><Tag>部分金额无权限</Tag></Tooltip>;
  }
  const status = detail?.status;
  if (!detail && !issues.length) return <span className="weekly-note">暂无核验明细</span>;
  const messages = detail ? detail.issues.map(issue => `${issue.message}（${issue.count}项）`) : issues.map(issue => issue.message);
  return <Tooltip title={messages.join('；') || undefined}><Tag color={status === 'COMPLETE' ? 'success' : 'warning'}>{status === 'COMPLETE' ? '数据完整' : status === 'PARTIAL' ? '数据不完整' : status === 'UNAVAILABLE' ? '数据不可用' : issues.length ? '数据待核对' : '待核验'}</Tag></Tooltip>;
}

const isExternalRow = (row: CalculationRow) => row.source_kind.toLowerCase() === 'external';
const isTrialRow = (row: CalculationRow) => row.work_type.trim() === '试标';
const externalCostUnit = (row: CalculationRow) => row.external_pricing_method === '计件' ? '件' : ['包时', '包天', '包月'].includes(row.external_pricing_method ?? '') ? '小时' : '';
const rateIssue = (code: string) => /external_rate|external_pricing_method|cost_pricing_method/.test(code);
const parameterIssue = (code: string) => /external_rate|external_pricing_method|cost_pricing_method|monthly_days|approved_quote|unit_price/.test(code);
const hasRowRate = (row: CalculationRow) => row.cost_quantity_field !== 'project_payment' && row.cost_quantity_field !== 'trial_cost' && !isTrialRow(row);

function useNarrowTableViewport() {
  const [narrow, setNarrow] = useState(() => typeof window !== 'undefined' && Boolean(window.matchMedia?.('(max-width: 600px)').matches));
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const media = window.matchMedia('(max-width: 600px)');
    const update = () => setNarrow(media.matches);
    update();
    media.addEventListener?.('change', update);
    return () => media.removeEventListener?.('change', update);
  }, []);
  return narrow;
}

function ExternalLineCost({ row }: { row: CalculationRow }) {
  if (row.cost_quantity_field === 'project_payment') return <>—</>;
  const trial = isTrialRow(row);
  const extra = row.external_trial_fee;
  const hasExtra = extra != null || row.issues.some(issue => issue.code.endsWith(':trial_cost'));
  const basis = trial ? '本行成本＝试标成本' : hasExtra ? '单价 × 数量 + 独立试标成本' : '单价 × 数量';
  const operands = trial ? `本行成本＝试标成本 ${extra ?? '待补齐'}` : `${row.external_cost_quantity ?? '缺少数量'} × ${row.external_rate ?? '缺少费率'}${hasExtra ? ` + ${extra ?? '待补齐'}` : ''} = ${row.cost ?? '待补齐'}`;
  return <><Tooltip title={`计算使用原始精度：${operands} 元`} trigger={['hover', 'focus']}><span className="weekly-number" tabIndex={0}>{formatWeeklyNumber(row.cost)}</span></Tooltip><div className="weekly-note">{basis}</div></>;
}
export function WeeklyCalculationTables({ detail }: { detail: CalculationDetail | null | undefined }) {
  const narrow = useNarrowTableViewport();
  const personWidth = narrow ? 88 : 136;
  const costWidth = narrow ? 92 : 130;
  const personColumn: TableColumnsType<CalculationRow>[number] = { title: '人员', key: 'person', width: personWidth, fixed: 'left', render: (_, row) => <>{row.person_name || '未识别人员'}<div className="weekly-note">{isExternalRow(row) ? `外部人员 · ${row.external_person_type || '类别待核对'}` : row.employee_no || '无员工编号'}</div></> };
  const dateColumn: TableColumnsType<CalculationRow>[number] = { title: '日期', dataIndex: 'date', width: narrow ? 88 : 104, fixed: narrow ? undefined : 'left' };
  const common: TableColumnsType<CalculationRow> = narrow ? [personColumn, dateColumn] : [dateColumn, personColumn];
  const issueColumn: TableColumnsType<CalculationRow>[number] = { title: '核对项', key: 'issues', width: 200, render: (_, row) => row.issues.map(issue => issue.message).join('；') || '—' };
  const numberColumn = (title: string, field: 'quantity' | 'settlement_hours' | 'attendance_hours' | 'unit_price' | 'hourly_cost' | 'value' | 'cost' | 'additional_trial_cost', kind: 'money' | 'quantity' = 'money'): TableColumnsType<CalculationRow>[number] => ({
    title, key: field, align: 'right', width: field === 'cost' && narrow ? costWidth : 130, fixed: field === 'cost' ? 'right' : undefined,
    render: (_, row) => {
      const value = row[field];
      const amount = <span className={`weekly-number${value && Number(value) < 0 ? ' weekly-negative' : ''}`}>{formatWeeklyNumber(value, kind)}</span>;
      return field === 'hourly_cost' && value !== null ? <Tooltip title={`计算使用原始精度：${value} 元/小时`}>{amount}</Tooltip> : amount;
    },
  });
  const piecework = ['计件', 'PIECEWORK'].includes(detail?.pricing_method ?? '');
  const timeBased = ['包时', '包天', '包月', 'HOURLY', 'DAILY', 'MONTHLY'].includes(detail?.pricing_method ?? '');
  const table = (columns: TableColumnsType<CalculationRow>, rows = detail?.rows, width = 1050) => rows?.length ? <Table<CalculationRow> className="weekly-calculation-table" sticky rowKey="source_id" size="small" dataSource={rows} columns={columns} scroll={{ x: width }} pagination={{ defaultPageSize: 20, showSizeChanger: false, hideOnSinglePage: true }} /> : <p className="weekly-note">{detail ? '当前授权范围内暂无明细行。' : '此版本暂无逐行计算明细，请刷新后核对来源。'}</p>;
  const externalRows = detail?.rows.filter(isExternalRow) ?? [];
  const otherRows = detail?.rows.filter(row => !isExternalRow(row)) ?? [];
  const zeroRevenue = detail?.trial_only || detail?.cost_only;
  const showQuote = quoteAllowed(detail);
  const showValue = amountAllowed(detail, 'value');
  const valueColumns: TableColumnsType<CalculationRow> = [
    ...common,
    numberColumn(detail?.trial_only ? '试标出勤（小时）' : detail?.cost_only ? '出勤参考（小时）' : piecework ? '有效产量（件）' : timeBased ? '结算工时（小时）' : '数量', zeroRevenue ? 'attendance_hours' : timeBased ? 'settlement_hours' : 'quantity', 'quantity'),
    { ...numberColumn('计价单价（元）', 'unit_price'), hidden: !showQuote },
    { ...numberColumn('行产值（元）', 'value'), hidden: !showValue || !showQuote },
    issueColumn,
  ];
  const externalColumns: TableColumnsType<CalculationRow> = [
    ...common,
    { title: '工作阶段 / 类型', key: 'work_stage', width: 130, render: (_, row) => isTrialRow(row) ? '试标' : `生产 · ${row.work_type || '未注明类型'}` },
    { title: '成本方式', dataIndex: 'external_pricing_method', width: 150, render: (value: string | null, row) => row.cost_quantity_field === 'project_payment' ? <CostMethod row={row} /> : isTrialRow(row) ? '按来源表试标成本' : value && ['包天', '包月'].includes(value) ? `${value}（历史按小时）` : value ?? '待配置' },
    { title: '来源字段', key: 'cost_source', width: 130, render: (_, row) => <CostQuantitySource row={row} /> },
    { title: '费率生效日期', dataIndex: 'external_rate_date', width: 120, render: (value: string | null, row) => !hasRowRate(row) ? '不适用' : value ?? '—' },
    { title: '外部成本单价', key: 'external_rate', align: 'right', width: 140, render: (_, row) => !hasRowRate(row) ? '不适用' : row.external_rate === null || row.external_rate === undefined ? '待配置' : <Tooltip title={`计算使用原始精度：${row.external_rate} 元/${externalCostUnit(row)}`}><span className="weekly-number">{formatWeeklyNumber(row.external_rate)} 元/{externalCostUnit(row)}</span></Tooltip> },
    { title: '成本计费数量', key: 'external_cost_quantity', align: 'right', width: 130, render: (_, row) => {
      if (!hasRowRate(row)) return '不适用';
      const formatted = formatWeeklyNumber(row.external_cost_quantity, 'quantity');
      if (formatted === '—') return '—';
      const unit = externalCostUnit(row);
      return <span className="weekly-number">{formatted}{unit ? ` ${unit}` : ''}</span>;
    } },
    { title: '来源表试标成本（元）', dataIndex: 'external_trial_fee', hidden: !externalRows.some(row => row.external_trial_fee != null || row.cost_quantity_field === 'trial_cost' || row.issues.some(issue => issue.code.endsWith(':trial_cost'))), align: 'right', width: 140, render: (value: string | null | undefined) => <span className="weekly-number">{formatWeeklyNumber(value)}</span> },
    { title: '行成本（元）', key: 'cost', align: 'right', width: narrow ? costWidth : 190, fixed: 'right', render: (_, row) => <ExternalLineCost row={row} /> },
    issueColumn,
  ];
  return <>
    <section className="weekly-report-section"><h3>产值明细</h3>{showValue || showQuote ? table(valueColumns) : <p className="weekly-note">无产值查看权限</p>}</section>
    <section className="weekly-report-section"><h3>成本明细</h3>
      {!amountAllowed(detail, 'cost') ? <p className="weekly-note">无成本查看权限</p> : <>

      {(!externalRows.length || otherRows.length > 0) && <>{externalRows.length > 0 && <h4>内部及待核对人员成本</h4>}{table([...common, { title: '职位', dataIndex: 'position_name', width: 130, render: value => value ?? '—' }, { title: '成本结算方式', key: 'cost_method', width: 160, render: (_, row) => <CostMethod row={row} /> }, { title: '来源字段', key: 'cost_source', width: 110, render: (_, row) => <CostQuantitySource row={row} /> }, { title: '成本计费量', key: 'cost_quantity', width: 130, align: 'right', render: (_, row) => <CostQuantity row={row} /> }, { title: '成本生效月份', dataIndex: 'cost_effective_month', width: 130, render: (value: string | null | undefined) => value ?? '—' }, { title: '成本单价', key: 'cost_unit_price', width: 150, align: 'right', render: (_, row) => <CostUnitPrice row={row} /> }, { ...numberColumn('附加试标费用（已含）', 'additional_trial_cost'), hidden: !otherRows.some(row => Number(row.additional_trial_cost)) }, numberColumn('行成本（元）', 'cost'), issueColumn], otherRows)}</>}
      {externalRows.length > 0 && <><h4>外部人员成本</h4>{table(externalColumns, externalRows, 1630)}</>}
      </>}
    </section>
  </>;
}

export function WeeklyCostBreakdown({ report }: { report: CalculatedReport }) {
  if (!amountAllowed(report, 'cost')) return <p className="weekly-note">无成本查看权限</p>;
  const metrics = calculationDetail(report)?.metrics.filter(metric => ['internal_cost', 'external_cost'].includes(metric.key) || metric.key === 'external_trial_cost' && Boolean(Number(metric.value ?? metric.subtotal))) ?? [];
  return metrics.length ? <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={metrics.map(metric => ({ key: metric.key, label: `${metric.label}（${metric.unit}）`, children: <MetricAmount metric={metric} /> }))} /> : null;
}

export function WeeklyStaffing({ report }: { report: CalculatedReport & Pick<WeeklyReport, 'metrics'> }) {
  const positions = calculationDetail(report)?.position_attendance;
  const hasPositions = positions !== null && positions !== undefined;
  const otherMetrics = report.metrics.filter(metric => metric.section === 'staffing' && (!hasPositions || !metric.key.endsWith('_days')));
  return <section className="weekly-report-section"><h3>内部岗位与出勤</h3>
    {hasPositions && <>

      <Table sticky rowKey={row => row.position_name ?? '__unmatched__'} size="small" dataSource={positions} pagination={false} scroll={{ x: 730 }} columns={[
        { title: '岗位', dataIndex: 'position_name', width: 250, render: value => value ?? '未关联岗位' },
        { title: '已关联人数', dataIndex: 'person_count', align: 'right', width: 110 },
        { title: '出勤工时', dataIndex: 'attendance_hours', align: 'right', width: 110, render: value => formatWeeklyNumber(value, 'quantity') },
        { title: '出勤人天', dataIndex: 'attendance_days', align: 'right', width: 110, render: value => formatWeeklyNumber(value, 'quantity') },
        { title: '核对情况', key: 'quality', width: 180, render: (_, row) => row.complete ? <Tag color="success">完整</Tag> : <Tooltip title={row.issues.map(issue => issue.message).join('；')}><span className="weekly-subtotal">{row.attendance_hours === null ? '待补齐' : '已知小计'} · {row.missing_count ? `缺${row.missing_count}条` : '来源待核对'}</span></Tooltip> },
      ]} locale={{ emptyText: '暂无本周内部人员出勤记录' }} />
    </>}
    {otherMetrics.length > 0 && <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={otherMetrics.map(metric => ({ key: metric.key, label: metric.label, children: <WeeklyMetricAmount report={report} metric={metric} /> }))} />}
    {!hasPositions && !otherMetrics.length && <p className="weekly-note">尚无当前版本的内部岗位与出勤计算结果。</p>}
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

function ExternalRateIssuePeople({ detail, code }: { detail: CalculationDetail; code: string }) {
  if (!rateIssue(code)) return null;
  const rows = detail.rows.filter(row => isExternalRow(row) && row.issues.some(issue => issue.code === code));
  return rows.length ? <ul className="weekly-note">{rows.map(row => <li key={row.source_id}>{row.person_name || '未识别人员'} · {row.external_person_type || '类别待核对'} · {isTrialRow(row) ? '试标' : '生产'} · {row.date}</li>)}</ul> : null;
}

export function WeeklySourceVerification({ detail, issues, warnings = [], navigate, projectId }: { detail?: CalculationDetail | null; issues: { code: string; message: string }[]; warnings?: { code: string; message: string }[]; navigate: (path: string) => void; projectId: number }) {
  const unique = [...new Map(issues.map(issue => [issue.code, issue])).values()];
  const uniqueWarnings = [...new Map([...issues, ...warnings].map(issue => [issue.code, issue])).values()].filter(issue => !detail?.issues.some(existing => existing.code === issue.code || existing.message === issue.message));
  const syncNames: Record<string, string> = { SUCCEEDED: '同步成功', PARTIAL: '部分同步', FAILED: '同步失败', RUNNING: '同步中', PENDING: '等待同步' };
  const sourceUrl = detail?.source_url && /^https?:\/\//i.test(detail.source_url) ? detail.source_url : undefined;
  return <section className="weekly-report-section"><h3>来源核对</h3>
    {detail && <Space wrap className="weekly-source-meta"><span>数据截止 {detail.cutoff}</span>{detail.latest_sync_status && <Tag>{syncNames[detail.latest_sync_status] ?? detail.latest_sync_status}</Tag>}{detail.latest_sync_id !== null && <SyncJobLink jobId={detail.latest_sync_id} navigate={navigate} />}{sourceUrl && <a href={sourceUrl} target="_blank" rel="noopener noreferrer">打开来源表</a>}</Space>}
    {detail ? detail.issues.length ? <ul className="weekly-source-issues">{detail.issues.map(issue => <li key={issue.code}><strong>{issue.message} · {issue.count}项</strong>{issue.dates.length > 0 && <div className="weekly-note">{issue.dates.join('、')}</div>}<ExternalRateIssuePeople detail={detail} code={issue.code} />{parameterIssue(issue.code) && <Button type="link" onClick={() => navigate(`/projects/${projectId}/pricing`)}>前往项目参数</Button>}</li>)}</ul> : uniqueWarnings.length ? null : <p className="weekly-note">{detail.status === 'PARTIAL' ? '部分计算数据不完整，请查看计算明细中的缺项。' : detail.status === 'UNAVAILABLE' ? '本周计算数据暂不可用。' : '当前计算未发现需补齐的来源项。'}</p> : unique.length ? <ul>{unique.map(issue => <li key={issue.code}>{issue.message}{parameterIssue(issue.code) && <Button type="link" onClick={() => navigate(`/projects/${projectId}/pricing`)}>前往项目参数</Button>}</li>)}</ul> : <p className="weekly-note">暂无来源核对明细。</p>}
    {detail && uniqueWarnings.length > 0 && <ul className="weekly-note">{uniqueWarnings.map(issue => <li key={issue.code}>{issue.message}</li>)}</ul>}
  </section>;
}
