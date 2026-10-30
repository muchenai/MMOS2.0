import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Descriptions, Form, Input, Space, Table, Tag } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useMutation } from '../projects/useResource';
import { useWeeklyResource } from './useWeeklyResource';
import { WeeklyRefreshWarning } from './WeeklyRefreshWarning';
import { reportApi, type WeeklyReport } from './reportApi';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import './weekly-reports.css';
import { WeeklyAmount, WeeklyCalculationTables, WeeklyCostBreakdown, WeeklyMetricAmount, WeeklyQuality, WeeklySourceVerification, WeeklyStaffing } from './WeeklyCalculation';
import { calculationDetail, formatWeeklyNumber } from './weeklyCalculationModel';
import { WeeklyBillingBasis, WeeklyCheckedQuantity, WeeklySystemQuantity } from './WeeklyBillingQuantities';

const statuses: Record<string, string> = { PENDING: '待重算', RUNNING: '计算中', SUCCEEDED: '已计算', FAILED: '计算失败' };
const financeStatuses: Record<string, string> = { NOT_APPLICABLE: '不适用', UNPAID: '未回款', PAID: '已回款', PARTIAL: '部分完成', INVOICED: '已开票', UNINVOICED: '未开票', ADJUSTMENT_PENDING: '差额待处理', PENDING: '待开票', COMPLETED: '开票已完成' };
const pricingNames: Record<string, string> = { 计件: '计件', 包时: '包时', 包天: '包天', 包月: '包月', PIECEWORK: '计件', HOURLY: '包时', DAILY: '包天', MONTHLY: '包月' };
const timestamp = (value: string | null) => value ? new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) : '—';
const display = (value: string | null | undefined) => value === null || value === undefined || value === '' ? '—' : value;
function returnPath() {
  try {
    const raw: unknown = JSON.parse(sessionStorage.getItem('mmos:operating-report-return') ?? '{}');
    if (raw && typeof raw === 'object' && 'query' in raw && typeof raw.query === 'string' && raw.query.startsWith('?')) return '/' + raw.query;
  } catch { /* A direct detail URL has no stored return location. */ }
  return '/?tab=reports';
}

export default function WeeklyReportDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useWeeklyResource(useCallback((signal: AbortSignal) => reportApi.detail(id, signal), [id]));
  const { data, reload } = state;
  const [editing, setEditing] = useState(false);
  const [commentDirty, setCommentDirty] = useState(false);
  useEffect(() => {
    const close = () => setEditing(false);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  useEffect(() => {
    if (!data || !['PENDING', 'RUNNING'].includes(data.calculation_status) || editing || commentDirty) return;
    const timeout = window.setTimeout(() => { if (!document.hidden) reload(); }, 5000);
    return () => window.clearTimeout(timeout);
  }, [data, reload, editing, commentDirty]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const report = state.data;
  const detail = calculationDetail(report);
  const metricItems = (section: 'operating' | 'staffing') => report.metrics.filter(metric => metric.section === section && !(detail && ['automatic_quantity', 'value', 'cost', 'profit', 'margin', 'internal_cost', 'external_cost', 'external_trial_cost'].includes(metric.key))).map(metric => ({ key: metric.key, label: metric.label, children: <WeeklyMetricAmount report={report} metric={metric} /> }));
  return <article className="weekly-report-detail">
    <WeeklyRefreshWarning error={state.error} />
    <Space wrap>{report.inclusion_reasons?.map(reason => <Tag key={reason}>{reason}</Tag>)}</Space>
    {report.scope_issues?.map(issue => <Alert key={issue.code} type="warning" showIcon title={issue.message} />)}
    <div className="weekly-report-toolbar"><Space><Button onClick={() => navigate(returnPath())}>返回</Button><h2>{report.project_name}</h2></Space><Space><Button disabled={commentDirty} onClick={state.reload}>刷新</Button>{report.can_edit && <Button type="primary" onClick={() => setEditing(true)}>填写周补充</Button>}</Space></div>
    <div><span>{report.project_code} · {report.pm_name || '未指定PM'} · {report.week_start} 至 {report.week_end}</span><Tag color="success" style={{ marginLeft: 12 }}>已确认</Tag><WeeklyQuality report={report} issues={report.issues} /><Tag>{statuses[report.calculation_status] ?? report.calculation_status}</Tag></div>
    {report.calculated_version !== report.input_version && report.computed_at && <Alert type="info" showIcon title={`当前显示上次成功结果（${timestamp(report.computed_at)}），新输入仍待计算`} />}
    <section className="weekly-report-section"><h3>经营数据</h3><Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: 'number', label: '周报编号', children: `#${report.id}` },
      { key: 'main-project', label: '主项目', children: report.lookups.main_project_name ?? '—' },
      { key: 'method', label: '计价方式', children: pricingNames[report.lookups.pricing_method ?? ''] ?? '—' },
      { key: 'pm', label: '项目经理', children: report.pm_name || '未指定' },
      { key: 'mentor', label: '带教PM', children: report.lookups.mentor_pm_name ?? '未指定' },
      { key: 'auto', label: '系统产值计费量', children: <WeeklySystemQuantity report={report} /> },
      { key: 'checked', label: '人工核定计费量', children: <WeeklyCheckedQuantity report={report} /> },
      { key: 'price', label: '报价单价（元）', children: display(report.lookups.unit_price) },
      { key: 'value', label: '产值（元）', children: <WeeklyAmount report={report} metricKey="value" /> },
      { key: 'cost', label: '成本（元）', children: <WeeklyAmount report={report} metricKey="cost" /> },
      { key: 'profit', label: '利润（元）', children: <WeeklyAmount report={report} metricKey="profit" /> },
      { key: 'margin', label: '利润率', children: <WeeklyAmount report={report} metricKey="margin" /> },
      ...metricItems('operating'),
    ]} /><WeeklyBillingBasis report={report} pending={report.calculated_version !== report.input_version} /><WeeklyCostBreakdown report={report} /></section>
    <WeeklyCalculationTables detail={detail} />
    <WeeklyStaffing report={report} />
    <section className="weekly-report-section"><h3>周补充</h3><Descriptions size="small" column={1} items={[
      { key: 'subsidy', label: '项目补贴（元）', children: formatWeeklyNumber(report.subsidy) },
      { key: 'extra', label: '额外成本（元）', children: formatWeeklyNumber(report.extra_cost) },
      { key: 'deviation', label: '关键偏差', children: report.deviation }, { key: 'measures', label: '应对措施', children: report.measures },
      { key: 'plan', label: '下周计划完成量', children: display(report.plan_quantity) }, { key: 'staffing', label: '下周上人计划', children: display(report.staffing_plan) },
      { key: 'remarks', label: '补充备注', children: display(report.remarks) },
    ]} />{report.can_comment ? <PmoComment key={`${report.id}-${report.comment_version}`} report={report} onChanged={() => setCommentDirty(true)} onSaved={() => { setCommentDirty(false); state.reload(); }} onDenied={state.deny} /> : <Descriptions column={1} items={[{ key: 'comment', label: 'PMO批注', children: display(report.pmo_comment) }]} />}</section>
    <WeeklySourceVerification detail={detail} issues={report.issues} projectId={report.project_id} navigate={navigate} />
    <section className="weekly-report-section"><h3>开票与回款</h3><p className="weekly-note">项目累计财务汇总，按现有开票和回款记录实时读取。</p>{report.financial_summary?.available ? <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: 'accepted', label: '累计验收金额（元）', children: formatWeeklyNumber(report.financial_summary.accepted_amount) },
      { key: 'invoiced', label: '累计开票金额（元）', children: formatWeeklyNumber(report.financial_summary.invoiced_amount) },
      { key: 'received', label: '累计已分配回款（元）', children: formatWeeklyNumber(report.financial_summary.received_amount) },
      { key: 'outstanding', label: '应收未收金额（元）', children: formatWeeklyNumber(report.financial_summary.outstanding_amount) },
      { key: 'unallocated', label: '到账未分配金额（元）', children: formatWeeklyNumber(report.financial_summary.unallocated_amount) },
      { key: 'invoice-status', label: '开票状态', children: financeStatuses[report.financial_summary.invoice_status ?? ''] ?? '—' },
      { key: 'receipt-status', label: '回款状态', children: financeStatuses[report.financial_summary.receipt_status ?? ''] ?? '—' },
    ]} /> : <p className="weekly-note">{report.financial_summary?.reason ?? '财务汇总暂不可用'}</p>}<Button onClick={() => navigate(`/projects/${report.project_id}`)}>查看项目财务汇总</Button></section>
    <section className="weekly-report-section"><h3>操作记录</h3><Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
      { key: 'first', label: '首次提交', children: timestamp(report.first_submitted_at) }, { key: 'updated', label: '最近修改', children: timestamp(report.updated_at) },
      { key: 'baseline', label: '计算基线', children: report.baseline_version }, { key: 'computed', label: '成功计算时间', children: timestamp(report.computed_at) },
      { key: 'version', label: '输入 / 结果版本', children: `${report.input_version} / ${report.calculated_version}` }, { key: 'versions', label: '周补充 / 批注版本', children: `${report.version} / ${report.comment_version}` },
    ]} /><Table rowKey="id" dataSource={report.audit} size="small" pagination={false} scroll={{ x: 560 }} columns={[
      { title: '时间', dataIndex: 'created_at', render: timestamp }, { title: '实际操作者', dataIndex: 'actor_name' },
      { title: '操作', dataIndex: 'action', render: value => ({ created: '首次提交', updated: '修改周补充', commented: '保存批注' }[value as 'created' | 'updated' | 'commented'] ?? value) },
      { title: '输入版本', dataIndex: 'version' },
      { title: '结果', key: 'outcome', render: () => '成功' },
    ]} /></section>
    {editing && <WeeklySupplementDrawer projectId={report.project_id} report={report} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); state.reload(); }} />}
  </article>;
}

function PmoComment({ report, onSaved, onDenied, onChanged }: { report: WeeklyReport; onSaved: () => void; onDenied: (error: Error) => void; onChanged: () => void }) {
  const mutation = useMutation(onDenied);
  return <Form className="weekly-report-comment" layout="vertical" initialValues={{ comment: report.pmo_comment }} onValuesChange={onChanged} onFinish={(values: { comment: string }) => void mutation.run(() => reportApi.comment(report.id, { version: report.comment_version, comment: values.comment }), onSaved)}>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    <Form.Item name="comment" label="PMO批注"><Input.TextArea rows={3} disabled={mutation.pending} /></Form.Item>
    <Button htmlType="submit" loading={mutation.pending}>保存批注</Button>
  </Form>;
}
