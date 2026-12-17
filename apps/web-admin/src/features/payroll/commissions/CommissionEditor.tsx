import { useState } from 'react';
import { COMMISSION_ROLE_LABELS as roles } from '../presentation';
import CostEvidenceImport from './CostEvidenceImport';
import { Button, Checkbox, Collapse, Form, Input, InputNumber, Select, Space, Typography } from 'antd';
import type { components } from '@mmos/api-client';

type Inputs = components['schemas']['CommissionInputs'];
type FieldSpec = { key: string; label: string; kind?: 'id' | 'date' | 'flag' | 'kind'; optional?: boolean };
const groups: { key: keyof Inputs; label: string; fields: FieldSpec[] }[] = [
  { key: 'openings', label: 'PM 期初亏损余额（已有结转请勿重复填写）', fields: [
    { key: 'person_id', label: 'PM 人员编号', kind: 'id' }, { key: 'balance', label: '期初待抵亏损' }, { key: 'basis', label: '交接或清零依据' }] },
  { key: 'teaching', label: '带教提成（财务填写，学员单独计算提成比例）', fields: [
    { key: 'manager_id', label: '带教经理编号', kind: 'id' }, { key: 'learner_income', label: '学员不含税收入合计' }, { key: 'learner_profit', label: '学员税后利润合计' },
    { key: 'amount', label: '财务核定带教提成' }, { key: 'basis', label: '带教期、认证及备案依据' }] },
  { key: 'awards', label: '带教成果补贴（每名学员一次 3,000 元）', fields: [
    { key: 'manager_id', label: '带教经理编号', kind: 'id' }, { key: 'learner_id', label: '学员编号', kind: 'id' },
    { key: 'review_date', label: '期末评审日期', kind: 'date' }, { key: 'passed_and_employed', label: '已核实评审通过且当时在职', kind: 'flag' }, { key: 'basis', label: '结业评审及在职依据' }] },
  { key: 'quality_exceptions', label: '亏损项目质检特批（限已审批 100 元）', fields: [
    { key: 'project_id', label: '项目编号', kind: 'id' }, { key: 'person_id', label: '质检员编号', kind: 'id' }, { key: 'approval_ref', label: '特批审批依据' }] },
  { key: 'assessments', label: '职能绩效录入', fields: [
    { key: 'person_id', label: '人员编号（与员工编号至少填一项）', kind: 'id', optional: true }, { key: 'employee_no', label: '员工编号', optional: true }, { key: 'no_project_commission', label: '另已核实本月无项目提成及保底', kind: 'flag', optional: true }, { key: 'kind', label: '人员类别', kind: 'kind' },
    { key: 'leverage', label: '经理岗位系数', optional: true }, { key: 'base_score', label: '经理基础达标分', optional: true }, { key: 'evidence_score', label: '经理价值举证分', optional: true },
    { key: 'base_amount', label: '专员/主管：基数', optional: true }, { key: 'factor', label: '专员/主管：系数', optional: true }, { key: 'amount', label: '专员/主管：金额', optional: true }, { key: 'basis', label: '方案、考核或不适用依据' }] },
];

function fieldInput(spec: FieldSpec) {
  if (spec.kind === 'id') return <InputNumber min={1} precision={0} />;
  if (spec.kind === 'flag') return <Checkbox />;
  if (spec.kind === 'kind') return <Select style={{ minWidth: 240 }} options={[
    { value: 'MANAGER', label: '经理（按平均提成测算）' }, { value: 'STAFF', label: '专员/主管（按基数和系数测算）' }, { value: 'NOT_APPLICABLE', label: '不适用职能绩效（记 0 元）' }, { value: 'PROJECT_ONLY', label: '仅核对项目提成，不报职能绩效' },
  ]} />;
  return <Input type={spec.kind === 'date' ? 'date' : 'text'} maxLength={240} />;
}

export default function CommissionEditor({ initial, month, lines, busy, completion, submit }: { initial: Inputs; month: string; lines: components['schemas']['CommissionBatchOut']['lines']; busy: boolean; completion: boolean; submit: (value: Inputs) => void }) {
  const [importing, setImporting] = useState(false);
  const [form] = Form.useForm<Inputs>();
  const [templateError, setTemplateError] = useState('');
  async function importAssessments(file: File | undefined) {
    if (!file) return;
    try {
      if (file.size > 1_048_576) throw new Error('文件不能超过 1MB');
      const rows: unknown = JSON.parse(await file.text());
      if (!Array.isArray(rows) || !rows.length || rows.length > 10000 || !rows.every(row => row && typeof row === 'object' && typeof row.employee_no === 'string' && row.employee_no.trim() && ['MANAGER', 'STAFF', 'NOT_APPLICABLE', 'PROJECT_ONLY'].includes(row.kind) && typeof row.basis === 'string' && row.basis.trim())) throw new Error('请按 JSON 模板填写，每行都需提供员工编号、人员类别和核定依据');
      form.setFieldValue('assessments', [...(form.getFieldValue('assessments') || []), ...rows]);
      setTemplateError(`已填入 ${rows.length} 行，请展开职能绩效核对。保存试算时将按工号匹配并检查计算结果。`);
    } catch (e) { setTemplateError(e instanceof SyntaxError ? '文件无法读取，请核对 JSON 模板格式' : e instanceof Error ? e.message : '模板无效'); }
  }
  const entries = groups.filter(group => !completion || group.key === 'assessments').map(group => ({ key: group.key, label: group.label, forceRender: true, children:
    <Form.List name={group.key}>{(items, { add, remove }) => <>
      {items.map(item => <Space key={item.key} wrap align="baseline">{group.fields.map(spec => <Form.Item
        key={spec.key} label={spec.label} name={[item.name, spec.key]} valuePropName={spec.kind === 'flag' ? 'checked' : 'value'}
        normalize={spec.optional && spec.kind !== 'flag' ? (v: string | null) => v || null : undefined}
        rules={spec.optional ? [] : [{ required: true, message: '请填写此项' }]}
      >{fieldInput(spec)}</Form.Item>)}<Button type="text" danger onClick={() => remove(item.name)}>移除此行</Button></Space>)}
      <Button onClick={() => add()}>添加一行</Button></>}</Form.List>,
  }));
  return <Form form={form} layout="vertical" initialValues={initial} disabled={busy} onFinish={submit}>
    <Typography.Paragraph>{completion ? '只补充未核对的项目。仅核对提成时，请选「仅核对项目提成，不报职能绩效」。无提成或不适用时也需填写依据。' : '可先留空试算，查看开票数据和待补项目。调整后会保留原版本。'}</Typography.Paragraph>
    {!completion && <><CostEvidenceImport month={month} lines={lines} knownDigest={() => form.getFieldValue('cost_evidence_sha256')} onReady={sha => form.setFieldValue('cost_evidence_sha256', sha)} onBusy={setImporting} />
    <Form.Item name="cost_evidence_sha256" label="成本文件校验码（缺少成本明细时填写，上传后自动填入）" normalize={(v: string) => v?.trim() || null}
      rules={[{ pattern: /^[0-9a-f]{64}$/, message: '请输入 64 位校验码，仅限数字和小写字母 a 至 f' }]}><Input allowClear /></Form.Item></>}
    <Form.Item label="批量导入职能绩效（可选，JSON 文件）" extra={'JSON 行示例：{"employee_no":"填写工号","kind":"STAFF","base_amount":"填写基数","factor":"填写系数","amount":"填写金额","basis":"核定依据"}；整个文件为行数组。'}>
      <input aria-label="导入职能绩效模板" type="file" accept=".json,application/json" onChange={e => { void importAssessments(e.target.files?.[0]); e.target.value = ''; }} />
      {templateError && <Typography.Paragraph>{templateError}</Typography.Paragraph>}
    </Form.Item>
    <Collapse defaultActiveKey={completion ? ['assessments'] : []} items={completion ? entries : [{ key: 'splits', label: '共同负责比例（同一项目、同一角色合计 100%）', forceRender: true, children:
      <Form.List name="splits">{(items, { add, remove }) => <>
        {items.map(item => <div key={item.key}><Space wrap align="baseline">
          <Form.Item label="项目编号" name={[item.name, 'project_id']} rules={[{ required: true }]}><InputNumber min={1} precision={0} /></Form.Item>
          <Form.Item label="角色" name={[item.name, 'role']} rules={[{ required: true }]}><Select style={{ width: 110 }} options={['PM','PA','QA','QC'].map(role => ({ value: role, label: roles[role] }))} /></Form.Item>
          <Form.Item label="调整理由与依据" name={[item.name, 'basis']} rules={[{ required: true }]}><Input maxLength={240} /></Form.Item>
          <Button type="text" danger onClick={() => remove(item.name)}>移除此组</Button>
        </Space><Form.List name={[item.name, 'shares']}>{(shares, op) => <><Space wrap>{shares.map(share => <Space key={share.key} align="baseline">
          <Form.Item label="人员编号" name={[share.name, 'person_id']} rules={[{ required: true }]}><InputNumber min={1} precision={0} /></Form.Item>
          <Form.Item label="占比 %" name={[share.name, 'percent']} rules={[{ required: true }]}><Input style={{ width: 80 }} /></Form.Item><Button type="text" onClick={() => op.remove(share.name)}>移除</Button>
        </Space>)}</Space><Button onClick={() => op.add()}>添加分配人员</Button></>}</Form.List></div>)}
        <Button onClick={() => add({ shares: [{}] })}>添加共同负责组</Button></>}</Form.List>,
    }, ...entries]} />
    <Form.Item style={{ marginTop: 16 }}><Button type="primary" htmlType="submit" disabled={importing} loading={busy}>{completion ? '保存补充试算' : '保存并开始试算'}</Button></Form.Item>
  </Form>;
}
