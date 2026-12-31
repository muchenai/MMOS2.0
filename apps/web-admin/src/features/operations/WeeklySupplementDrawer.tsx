import { amountAllowed, type AmountPermissions } from './amountVisibility';
import { useEffect, useId, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Form, Input, Modal } from 'antd';
import { ApiError, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useMutation } from '../projects/useResource';
import { reportApi, type WeeklyReport } from './reportApi';
import './weekly-reports.css';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { refreshTodos } from '../todos/api';
import { WeeklyAmount, WeeklyQuality } from './WeeklyCalculation';
import { WeeklyBillingBasis, WeeklySystemQuantity } from './WeeklyBillingQuantities';
import { billingQuantityContext } from './billingQuantityModel';
import type { UnsubmittedReport } from './previewApi';

type Fields = Omit<Schema['OperatingReportCreate'], 'project_id' | 'idempotency_key' | 'week_start'>;
const fieldKeys = ['checked_quantity', 'subsidy', 'extra_cost', 'deviation', 'measures', 'plan_quantity', 'staffing_plan', 'remarks'] as const;
const NON_NEGATIVE_DECIMAL = /^\d+(?:\.\d+)?$/;
const decimalRule = {
  validator: (_: unknown, value: unknown) =>
    !value || (typeof value === 'string' && (!value.trim() || NON_NEGATIVE_DECIMAL.test(value.trim())))
      ? Promise.resolve()
      : Promise.reject(new Error('请输入非负十进制数值')),
};

export default function WeeklySupplementDrawer({ projectId, projectName, weekStart, report, preview, amountPermissions, onSaved, onClose }: {
  projectId: number; projectName?: string; weekStart?: string; amountPermissions?: AmountPermissions; report?: WeeklyReport; preview?: UnsubmittedReport; onSaved: (report: WeeklyReport) => void; onClose: () => void;
}) {
  const [form] = Form.useForm<Fields>();
  const formId = useId();
  const checkedInput = Form.useWatch('checked_quantity', form);
  const context = report ?? preview;
  const canReadCost = amountAllowed(context ?? { amount_permissions: amountPermissions }, 'cost');
  const quantity = context ? billingQuantityContext(context) : undefined;
  const [idempotencyKey] = useState(createIdempotencyKey);
  const [version, setVersion] = useState(report?.version ?? 1);
  const [closed, setClosed] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState<string>();
  const latest = useRef<AbortController | null>(null);
  const denied = () => { setClosed(true); onClose(); };
  const mutation = useMutation(denied);
  useEffect(() => {
    const close = () => { setClosed(true); onClose(); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close); latest.current?.abort(); };
  }, [onClose]);
  const initial: Fields = {
    checked_quantity: report?.checked_quantity ?? '', subsidy: report?.subsidy ?? '', extra_cost: report?.extra_cost ?? '',
    deviation: report?.deviation ?? '', measures: report?.measures ?? '', plan_quantity: report?.plan_quantity ?? null,
    staffing_plan: report?.staffing_plan ?? '', remarks: report?.remarks ?? '',
  };
  async function refreshVersion() {
    if (!report || mutation.pending) return;
    const controller = new AbortController(); latest.current?.abort(); latest.current = controller;
    setRefreshing(true); setRefreshError(undefined);
    try {
      const updated = await reportApi.detail(report.id, controller.signal);
      if (controller.signal.aborted) return;
      if (!updated.can_edit || amountAllowed(updated, 'cost') !== canReadCost) { denied(); return; }
      setVersion(updated.version);
      mutation.reset();
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) denied();
      else setRefreshError(error instanceof Error ? error.message : '无法读取最新版本');
    } finally { if (!controller.signal.aborted) setRefreshing(false); }
  }
  function save(values: Fields) {
    const saved = (result: WeeklyReport) => { refreshTodos(); onSaved(result); };
    const { subsidy, extra_cost, ...ordinaryFields } = values;
    const fields: Fields = { ...ordinaryFields, checked_quantity: values.checked_quantity?.trim() || '', ...(canReadCost ? { subsidy: subsidy?.trim() || '0', extra_cost: extra_cost?.trim() || '0' } : {}), plan_quantity: values.plan_quantity?.trim() || null, staffing_plan: values.staffing_plan ?? '', remarks: values.remarks ?? '' };
    if (report) {
      const changes: Schema['OperatingReportUpdate'] = { version };
      for (const key of fieldKeys) {
        if (!canReadCost && (key === 'subsidy' || key === 'extra_cost')) continue;
        if (fields[key] !== initial[key]) changes[key] = fields[key];
      }
      void mutation.run(() => reportApi.update(report.id, changes), saved);
    } else void mutation.run(() => reportApi.create({ ...fields, project_id: projectId, week_start: preview?.week_start ?? weekStart, idempotency_key: idempotencyKey }), saved);
  }
  if (closed || (report && !report.can_edit) || (preview && (!preview.can_create || preview.confirmation_status !== 'UNSUBMITTED'))) return null;
  return <Modal open centered width={720} className="weekly-supplement" destroyOnHidden
    title={report ? '修改周报' : '填写周报'}
    okText={report ? '保存修改' : '提交周报'} cancelText="取消"
    okButtonProps={{ htmlType: 'submit', form: formId, disabled: refreshing }}
    confirmLoading={mutation.pending} cancelButtonProps={{ disabled: mutation.pending || refreshing }}
    onCancel={() => { if (!mutation.pending) onClose(); }}
    closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }}
    styles={{ body: { maxHeight: '65dvh', overflowY: 'auto', paddingRight: 8 } }}>
    {report && <Descriptions size="small" column={1} items={[
      { key: 'project', label: '项目', children: report.project_name },
      { key: 'week', label: '业务周', children: `${report.week_start} 至 ${report.week_end}` },
      { key: 'first', label: '首次提交', children: formatDateTime(report.first_submitted_at) },
      { key: 'reference', label: '系统产值计费量', children: <WeeklySystemQuantity report={report} /> },
      { key: 'quality', label: '数据质量', children: <WeeklyQuality report={report} issues={report.issues} /> },
    ]} />}
    {!report && preview && <Descriptions size="small" column={1} items={[
      { key: 'week', label: '来源预览业务周', children: `${preview.week_start} 至 ${preview.week_end}` },
      { key: 'reference', label: '系统产值计费量', children: <WeeklySystemQuantity report={preview} /> },
      { key: 'value', label: '产值预览（元）', children: <WeeklyAmount report={preview} metricKey="value" /> },
      { key: 'cost', label: '理论成本预览（元）', children: <WeeklyAmount report={preview} metricKey="cost" /> },
      { key: 'quality', label: '数据质量', children: <WeeklyQuality report={preview} issues={preview.issues} /> },
    ]} />}
    {!report && <><Descriptions size="small" column={1} items={[{ key: 'project', label: '项目', children: projectName ?? `项目 #${projectId}` }]} /><p className="weekly-note">{preview ? `本次提交归入 ${preview.week_start} 至 ${preview.week_end}，不会改为其他业务周。` : '首次提交归入当前业务周（周五至周四）。'}核对有效量留空使用系统统计。{canReadCost ? '补贴和额外成本留空按0计算。' : '成本补充项无查看权限，本次不会修改。'}</p></>}
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} description={mutation.error instanceof ApiError && mutation.error.status === 409 ? '表单已保留，请刷新后重试。' : undefined} />}
    {refreshError && <Alert showIcon type="error" title={refreshError} />}
    {report && mutation.error instanceof ApiError && mutation.error.status === 409 && <Button loading={refreshing} onClick={() => void refreshVersion()}>读取最新版本并保留输入</Button>}
    <Form id={formId} form={form} layout="vertical" initialValues={initial} onFinish={save} disabled={mutation.pending || refreshing}>
      <Form.Item name="checked_quantity" label="核对有效量（选填）" extra={<><span>{quantity?.trial ? '本周仅有试标，产值固定为0，核对有效量不参与试标产值计算。' : quantity?.deferred ? '待补报价（暂未核算产值）' : quantity?.costOnly ? '尚未报价，产值为0，核对有效量不参与当前产值计算，不修改源记录及成本。' : '留空采用系统统计，0 按零计算。'}</span>{quantity?.monthly && <div>人工核定单位：人月；系统统计单位：小时。</div>}</>} rules={[decimalRule]}><Input inputMode="decimal" suffix={context?.quantity_unit?.trim() || '单位待确认'} /></Form.Item>
      {context && <WeeklyBillingBasis report={context} checkedQuantity={checkedInput === undefined ? initial.checked_quantity : checkedInput} />}
      {canReadCost ? <div className="weekly-form-grid">
        <Form.Item name="subsidy" label="项目补贴（元）" extra={<Button type="link" onClick={() => form.setFieldValue('subsidy', '0')}>确认无补贴</Button>} rules={[decimalRule]}><Input inputMode="decimal" /></Form.Item>
        <Form.Item name="extra_cost" label="额外成本（元）" extra={<Button type="link" onClick={() => form.setFieldValue('extra_cost', '0')}>确认无额外成本</Button>} rules={[decimalRule]}><Input inputMode="decimal" /></Form.Item>
      </div> : <p className="weekly-note">无成本查看权限，项目补贴和额外成本保持原值。</p>}
      <Form.Item name="deviation" label="关键偏差" rules={[{ required: true, whitespace: true, message: '请填写关键偏差，无偏差也请说明' }]}><Input.TextArea rows={3} /></Form.Item>
      <Form.Item name="measures" label="应对措施" rules={[{ required: true, whitespace: true, message: '请填写应对措施' }]}><Input.TextArea rows={3} /></Form.Item>
      <Form.Item name="plan_quantity" label="下周计划完成量" rules={[decimalRule]}><Input inputMode="decimal" placeholder="选填" /></Form.Item>
      <Form.Item name="staffing_plan" label="下周上人计划"><Input.TextArea rows={2} placeholder="选填" /></Form.Item>
      <Form.Item name="remarks" label="补充备注"><Input.TextArea rows={2} placeholder="选填" /></Form.Item>
    </Form>
  </Modal>;
}
