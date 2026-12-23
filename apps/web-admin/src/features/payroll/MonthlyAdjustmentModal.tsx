import { Alert, Button, Col, Form, Input, Modal, Row, Typography } from 'antd';
import { ApiError } from '../projects/api';
import { monthlyTrialApi, type TrialRow } from './monthlyTrialApi';
import { adjustmentColumns } from './monthlyTrialColumns';
import { type OnPayrollDenied, usePayrollAction } from './monthlyTrialRequests';

type Fields = Record<keyof typeof adjustmentColumns, string> & {
  reason: string;
  approval_ref?: string;
  arrears_formula?: string;
  taxable_arrears_formula?: string;
};

const nonNegativeMoney = /^(?:(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?|-0(?:\.0{1,2})?)$/;
const deductionMoney = /^(?:-(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?|0(?:\.0{1,2})?)$/;

export function MonthlyAdjustmentModal({ row, month, onClose, onReload, onDenied }: {
  row: TrialRow; month: string; onClose: () => void; onReload: () => void; onDenied: OnPayrollDenied;
}) {
  const [form] = Form.useForm<Fields>();
  const action = usePayrollAction(onDenied);
  const existing = row.adjustment;
  const conflict = action.error instanceof ApiError && action.error.status === 409;
  const aqVal = Form.useWatch('AQ', form);
  const arVal = Form.useWatch('AR', form);
  const asVal = Form.useWatch('AS', form);
  const hasAQ = /[1-9]/.test(String(aqVal ?? ''));
  const hasAR = /[1-9]/.test(String(arVal ?? ''));
  const hasAS = /[1-9]/.test(String(asVal ?? ''));
  const placeholders: Record<keyof typeof adjustmentColumns, string> = {
    AM: '待核实可留空',
    AQ: '无金额请填 0',
    AR: '无金额请填 0',
    AS: '无金额请填 0',
    AT: '扣款请填负数或 0，例如 -100.00',
  };
  function save(values: Fields) {
    void action.run(idempotency_key => monthlyTrialApi.saveAdjustment(row.person_id, {
      month, expected_version: row.adjustment_version, idempotency_key,
      amounts: { AM: values.AM?.trim() || null, AQ: values.AQ.trim(), AR: values.AR.trim(), AS: values.AS.trim(), AT: values.AT.trim() },
      reason: values.reason.trim(), approval_ref: values.approval_ref?.trim() ?? '',
      arrears_formula: values.arrears_formula?.trim() ?? '', taxable_arrears_formula: values.taxable_arrears_formula?.trim() ?? '',
    }), onReload);
  }
  return <Modal open title={`薪资调整 · ${row.name}（${row.employee_no}）`} okText="保存并刷新" cancelText="取消"
    confirmLoading={action.pending} okButtonProps={{ disabled: conflict }} onOk={() => form.submit()} onCancel={() => { if (!action.pending) onClose(); }}>
    <Typography.Paragraph type="secondary">工资归属月 {month} · 当前版本 V{row.adjustment_version}。确认无金额的项目请填 0，扣款金额请填写负数或 0。</Typography.Paragraph>
    <Form form={form} layout="vertical" disabled={action.pending || conflict} onFinish={save} onValuesChange={action.reset}
      initialValues={{ ...existing?.amounts, reason: existing?.reason, approval_ref: existing?.approval_ref,
        arrears_formula: existing?.arrears_formula, taxable_arrears_formula: existing?.taxable_arrears_formula }}>
      <Row gutter={12}>
        {Object.entries(adjustmentColumns).map(([code, label]) => <Col xs={24} sm={12} key={code}>
          <Form.Item name={code} label={label} rules={[
            { required: code !== 'AM', whitespace: true, message: '请填写核实后的金额，无金额请填 0' },
            { pattern: code === 'AT' ? deductionMoney : nonNegativeMoney,
              message: code === 'AT' ? '扣款请填写负数或 0，最多两位小数' : '请填写非负金额，最多两位小数' },
          ]}>
            <Input inputMode="decimal" autoComplete="off" maxLength={16} placeholder={placeholders[code as keyof typeof adjustmentColumns]} />
          </Form.Item>
        </Col>)}
      </Row>
      <Form.Item name="reason" label="调整原因" rules={[{ required: true, whitespace: true, message: '请填写调整原因' }]}><Input.TextArea rows={2} maxLength={500} placeholder="请简述调整原因或核对说明" /></Form.Item>
      {(hasAQ || Boolean(existing?.approval_ref)) && (
        <Form.Item name="approval_ref" label="审批依据或单号" required={hasAQ} dependencies={['AQ']}
          rules={[({ getFieldValue }) => ({ required: /[1-9]/.test(getFieldValue('AQ') ?? ''), whitespace: true, message: '离职赔偿金不为 0 时，请填写审批依据' })]}>
          <Input maxLength={128} placeholder="例如：飞书审批单号或核准文号" />
        </Form.Item>
      )}
      {(hasAR || Boolean(existing?.arrears_formula)) && (
        <Form.Item name="arrears_formula" label="补发计算过程" required={hasAR} dependencies={['AR']}
          rules={[({ getFieldValue }) => ({ required: /[1-9]/.test(getFieldValue('AR') ?? ''), whitespace: true, message: '补发金额不为 0 时，请填写计算过程' })]}>
          <Input maxLength={200} placeholder="例如：200+50，支持数字、括号和四则运算" />
        </Form.Item>
      )}
      {(hasAS || Boolean(existing?.taxable_arrears_formula)) && (
        <Form.Item name="taxable_arrears_formula" label="补发应报税计算过程" required={hasAS} dependencies={['AS']}
          rules={[({ getFieldValue }) => ({ required: /[1-9]/.test(getFieldValue('AS') ?? ''), whitespace: true, message: '补发应报税金额不为 0 时，请填写计算过程' })]}>
          <Input maxLength={200} placeholder="例如：200+50，支持数字、括号和四则运算" />
        </Form.Item>
      )}
    </Form>
    {action.error && <Alert type="error" showIcon title={action.error.message} action={conflict && <Button onClick={onReload}>刷新最新数据</Button>} />}
  </Modal>;
}
