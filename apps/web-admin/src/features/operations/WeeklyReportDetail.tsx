import { amountAllowed, quoteAllowed } from './amountVisibility';
import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Form, Input, Space, Table, Tabs, Tag } from 'antd';
import { DetailPageHeader, useStickyStack } from '@mmos/ui';
import { PilotNavigationContext, useReturnOrigin } from '../../shared/navigation/pilotNavigation';
import { usePersistedEntityState } from '../../shared/navigation/usePersistedState';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { formatUnitPrice } from '../../shared/presentation/formatUnitPrice';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useMutation } from '../projects/useResource';
import { useWeeklyResource } from './useWeeklyResource';
import { WeeklyRefreshWarning } from './WeeklyRefreshWarning';
import { reportApi, type WeeklyReport } from './reportApi';
import { legacyWeeklyReturnPath, resolveWeeklyReturnTarget } from './reportLink';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import './weekly-reports.css';
import { WeeklyAmount, WeeklyCalculationTables, WeeklyCostBreakdown, WeeklyMetricAmount, WeeklyReportStatus, WeeklySourceVerification, WeeklyStaffing } from './WeeklyCalculation';
import { calculationDetail, formatWeeklyNumber, managerPeriodSubtotal } from './weeklyCalculationModel';
import { WeeklyBillingBasis, WeeklyCheckedQuantity, WeeklySystemQuantity } from './WeeklyBillingQuantities';

const financeStatuses: Record<string, string> = { NOT_APPLICABLE: '不适用', UNPAID: '未回款', PAID: '已回款', PARTIAL: '部分完成', INVOICED: '已开票', UNINVOICED: '未开票', ADJUSTMENT_PENDING: '差额待处理', PENDING: '待开票', COMPLETED: '开票已完成' };
const pricingNames: Record<string, string> = { 计件: '计件', 包时: '包时', 包天: '包天', 包月: '包月', PIECEWORK: '计件', HOURLY: '包时', DAILY: '包天', MONTHLY: '包月' };
const timestamp = (value: string | null | undefined) => formatDateTime(value);
const display = (value: string | null | undefined) => value === null || value === undefined || value === '' ? '—' : value;
const reportLayers = [':scope > .weekly-report-header', '.weekly-report-tabs > .ant-tabs-nav'];
const REPORT_TABS = ['overview', 'calculation', 'sources', 'finance'];

export default function WeeklyReportDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const inPilot = useContext(PilotNavigationContext) !== null;
  const origin = useReturnOrigin(`weekly-report:${id}`);
  const backTarget = resolveWeeklyReturnTarget(
    origin,
    inPilot ? '/?tab=reports' : legacyWeeklyReturnPath('/?tab=reports'),
    '返回周报列表',
  );
  const state = useWeeklyResource(useCallback((signal: AbortSignal) => reportApi.detail(id, signal), [id]));
  const { data, reload } = state;
  const root = useRef<HTMLElement>(null);
  useStickyStack(root, data ? reportLayers : undefined);
  const [editing, setEditing] = useState(false);
  const [tab, setTab] = usePersistedEntityState<string>('detail.weeklyReport', id, 'overview', {
    normalize: (raw, fallback) => (typeof raw === 'string' && REPORT_TABS.includes(raw) ? raw : fallback),
  });
  const [commentDirty, setCommentDirty] = useState(false);
  useEffect(() => {
    const close = () => { setEditing(false); setCommentDirty(false); };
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
  const periodSubtotal = managerPeriodSubtotal(report);
  const metricItems = (section: 'operating' | 'staffing') => report.metrics.filter(metric => metric.section === section && !(detail && ['automatic_quantity', 'value', 'cost', 'profit', 'margin', 'internal_cost', 'external_cost', 'external_trial_cost'].includes(metric.key))).map(metric => ({ key: metric.key, label: metric.label, children: <WeeklyMetricAmount report={report} metric={metric} /> }));
  const sourceIssues = [...new Map([...(detail?.issues ?? []), ...report.issues, ...(report.scope_issues ?? [])].map(issue => [issue.code, issue])).values()];
  const pending = report.calculated_version !== report.input_version;
  return <article ref={root} className="weekly-report-detail weekly-report-workspace erp-sticky-list">
    <WeeklyRefreshWarning error={state.error} />
    <DetailPageHeader
      className="weekly-report-header"
      title={report.project_name}
      back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
      status={<WeeklyReportStatus report={report} submitted />}
      description={<>
        <span>经营周报</span>
        <div className="weekly-report-meta"><span>{report.project_code}</span><span>PM：{report.pm_name || '未指定'}</span><span>业务周：{report.week_start} 至 {report.week_end}</span></div>
      </>}
      actions={<Space wrap>
        <Button disabled={commentDirty} onClick={state.reload}>刷新</Button>
        {report.can_edit && <Button type="primary" onClick={() => setEditing(true)}>修改周报</Button>}
      </Space>}
    />
    <div className="weekly-report-summary">
      {(sourceIssues.length > 0 || commentDirty) && <div className="weekly-report-status">
        {sourceIssues.length > 0 && <Button type="link" onClick={() => setTab('sources')}>待核对 {sourceIssues.length} 项</Button>}
        {commentDirty && <span className="weekly-note">批注尚未保存</span>}
      </div>}
      <dl className="weekly-report-metrics" aria-label="本周经营指标">
        {([['value', '产值（元）'], ['cost', periodSubtotal ? '范围内理论成本（元）' : '原单整周理论成本（元）'], ['profit', '利润（元）'], ['margin', '利润率']] as const).map(([key, label]) => <div key={key}><dt>{label}</dt><dd><WeeklyAmount report={report} metricKey={key} /></dd></div>)}
      </dl>
      <p className="weekly-note">{periodSubtotal ?? '原单保留整周成本。按周合计按所选期间汇总项目成本，并扣除失败试标期间由公司承担的成本。'}</p>
    </div>
    {report.calculation_status === 'FAILED' && <Alert type="error" showIcon title="本次更新失败" description={report.computed_at ? `当前显示上次成功结果（${timestamp(report.computed_at)}）。` : '本次尚未生成计算结果。'} action={sourceIssues.length > 0 && <Button size="small" onClick={() => setTab('sources')}>查看核对项</Button>} />}
    {pending && report.calculation_status !== 'FAILED' && report.computed_at && <Alert type="info" showIcon title={`当前显示上次成功结果（${timestamp(report.computed_at)}），新输入仍待计算`} />}
    <Tabs className="weekly-report-tabs" activeKey={tab} onChange={setTab} destroyOnHidden={false} items={[
      { key: 'overview', label: '周报概览', children: <div className="weekly-report-overview">
        <div className="weekly-report-main">
    <section className="weekly-report-section"><h3>计费与成本</h3><Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: 'number', label: '周报编号', children: `#${report.id}` },
      { key: 'main-project', label: '主项目', children: report.lookups.main_project_name ?? '—' },
      { key: 'method', label: '计价方式', children: pricingNames[report.lookups.pricing_method ?? ''] ?? '—' },
      { key: 'mentor', label: '带教PM', children: report.lookups.mentor_pm_name ?? '未指定' },
      { key: 'auto', label: '系统产值计费量', children: <WeeklySystemQuantity report={report} /> },
      { key: 'checked', label: '核对有效量', children: <WeeklyCheckedQuantity report={report} /> },
      { key: 'price', label: '报价单价（元）', children: quoteAllowed(report) ? formatUnitPrice(report.lookups.unit_price) : '无权限' },
      ...metricItems('operating'),
    ]} /><WeeklyBillingBasis report={report} pending={report.calculated_version !== report.input_version} /><WeeklyCostBreakdown report={report} /></section>

          <WeeklyStaffing report={report} />
        </div>
        <aside className="weekly-report-aside" aria-label="本周说明与计划">
    <section className="weekly-report-section"><h3>周补充</h3><Descriptions size="small" column={1} items={[
      { key: 'subsidy', label: '项目补贴（元）', children: amountAllowed(report, 'cost') ? formatWeeklyNumber(report.subsidy) : '无权限' },
      { key: 'extra', label: '额外成本（元）', children: amountAllowed(report, 'cost') ? formatWeeklyNumber(report.extra_cost) : '无权限' },
      { key: 'deviation', label: '关键偏差', children: display(report.deviation) }, { key: 'measures', label: '应对措施', children: display(report.measures) },
      { key: 'plan', label: '下周计划完成量', children: display(report.plan_quantity) }, { key: 'staffing', label: '下周上人计划', children: display(report.staffing_plan) },
      { key: 'remarks', label: '补充备注', children: display(report.remarks) },
    ]} />{report.can_comment ? <PmoComment key={report.id} report={report} onChanged={setCommentDirty} onSaved={() => { setCommentDirty(false); state.reload(); }} onDenied={state.deny} /> : <Descriptions column={1} items={[{ key: 'comment', label: 'PMO批注', children: display(report.pmo_comment) }]} />}</section>

        </aside>
      </div> },
      { key: 'calculation', label: '计算明细', children: <WeeklyCalculationTables detail={detail} /> },
      { key: 'sources', label: '来源与核对', children: <>
        {report.inclusion_reasons?.length > 0 && <div className="weekly-report-inclusion"><span className="weekly-note">纳入本周原因</span><Space wrap>{report.inclusion_reasons.map(reason => <Tag key={reason}>{reason}</Tag>)}</Space></div>}
        {report.scope_issues?.map(issue => <Alert key={issue.code} type="warning" showIcon title={issue.message} />)}
        <WeeklySourceVerification detail={detail} issues={report.issues} projectId={report.project_id} navigate={navigate} />
      </> },
      { key: 'finance', label: '财务与记录', children: <>
    <section className="weekly-report-section"><h3>开票与回款</h3><p className="weekly-note">项目累计财务汇总，不限于本周。</p>{report.financial_summary?.available ? <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={[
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
      { key: 'computed', label: '成功计算时间', children: timestamp(report.computed_at) },
    ]} /><Table sticky rowKey="id" dataSource={report.audit} size="small" pagination={{ pageSize: 10, showSizeChanger: false, hideOnSinglePage: true }} scroll={{ x: 560 }} columns={[
      { title: '时间', dataIndex: 'created_at', render: timestamp }, { title: '实际操作者', dataIndex: 'actor_name' },
      { title: '操作', dataIndex: 'action', render: value => ({ created: '首次提交', updated: '修改周报', commented: '保存批注' }[value as 'created' | 'updated' | 'commented'] ?? value) },
      { title: '结果', key: 'outcome', render: () => '成功' },
    ]} /></section>

      </> },
    ]} />
    {editing && <WeeklySupplementDrawer projectId={report.project_id} report={report} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); state.reload(); }} />}
  </article>;
}

function PmoComment({ report, onSaved, onDenied, onChanged }: { report: WeeklyReport; onSaved: () => void; onDenied: (error: Error) => void; onChanged: (dirty: boolean) => void }) {
  const mutation = useMutation(onDenied);
  const [editing, setEditing] = useState(false);
  // A successful PATCH is authoritative even if the following GET cannot refresh.
  const [saved, setSaved] = useState<Pick<WeeklyReport, 'pmo_comment' | 'comment_version'>>();
  const current = saved ?? report;
  const [form] = Form.useForm<{ comment: string }>();
  if (!editing) return <div className="weekly-report-comment">
    <div className="weekly-comment-heading"><h4>PMO批注</h4><Button type="link" onClick={() => { form.setFieldsValue({ comment: current.pmo_comment }); setEditing(true); }}>编辑批注</Button></div>
    <p className="weekly-comment-text">{current.pmo_comment || '暂无批注'}</p>
  </div>;
  return <Form form={form} className="weekly-report-comment" layout="vertical" initialValues={{ comment: current.pmo_comment }} onValuesChange={(_, values) => onChanged(values.comment !== current.pmo_comment)} onFinish={(values: { comment: string }) => void mutation.run(() => reportApi.comment(report.id, { version: current.comment_version, comment: values.comment }), result => { setSaved({ pmo_comment: result.pmo_comment, comment_version: result.comment_version }); setEditing(false); onSaved(); })}>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    <Form.Item name="comment" label="PMO批注"><Input.TextArea autoSize={{ minRows: 3, maxRows: 8 }} disabled={mutation.pending} /></Form.Item>
    <Space><Button htmlType="submit" type="primary" loading={mutation.pending}>保存批注</Button><Button disabled={mutation.pending} onClick={() => { form.resetFields(); setEditing(false); onChanged(false); }}>取消编辑</Button></Space>
  </Form>;
}
