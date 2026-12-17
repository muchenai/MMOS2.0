import { useState } from 'react';
import CostEvidenceImport from './CostEvidenceImport';
import { Button, Checkbox, Collapse, Form, Input, InputNumber, Select, Space, Typography } from 'antd';
import type { components } from '@mmos/api-client';

type Inputs = components['schemas']['CommissionInputs'];
type FieldSpec = { key: string; label: string; kind?: 'id' | 'date' | 'flag' | 'kind'; optional?: boolean };
const groups: { key: keyof Inputs; label: string; fields: FieldSpec[] }[] = [
  { key: 'openings', label: 'PM 启用期初（已有结转不再录入）', fields: [
    { key: 'person_id', label: 'PM 人员 ID', kind: 'id' }, { key: 'balance', label: '期初待抵亏损' }, { key: 'basis', label: '交接或清零依据' }] },
  { key: 'teaching', label: '带教提成（财务手录，学员单独算档）', fields: [
    { key: 'manager_id', label: '带教经理 ID', kind: 'id' }, { key: 'learner_income', label: '学员不含税收入合计' }, { key: 'learner_profit', label: '学员税后利润合计' },
    { key: 'amount', label: '财务核定带教提成' }, { key: 'basis', label: '带教期、认证及备案依据' }] },
  { key: 'awards', label: '带教成果补贴（每名学员一次 3,000 元）', fields: [
    { key: 'manager_id', label: '带教经理 ID', kind: 'id' }, { key: 'learner_id', label: '学员 ID', kind: 'id' },
    { key: 'review_date', label: '期末评审日期', kind: 'date' }, { key: 'passed_and_employed', label: '已核实评审通过且当时在职', kind: 'flag' }, { key: 'basis', label: '结业评审及在职依据' }] },
  { key: 'quality_exceptions', label: '亏损项目质检特批（限已审批 100 元）', fields: [
    { key: 'project_id', label: '单项目 ID', kind: 'id' }, { key: 'person_id', label: '质检员 ID', kind: 'id' }, { key: 'approval_ref', label: '特批审批依据' }] },
  { key: 'assessments', label: 'AI 职能绩效核定', fields: [
    { key: 'person_id', label: '人员 ID（与工号至少填一项）', kind: 'id', optional: true }, { key: 'employee_no', label: '员工编号', optional: true }, { key: 'no_project_commission', label: '另已核实本月无项目提成及保底', kind: 'flag', optional: true }, { key: 'kind', label: '考核序列', kind: 'kind' },
    { key: 'leverage', label: '经理：F 岗位杠杆', optional: true }, { key: 'base_score', label: '经理：G 基础达标', optional: true }, { key: 'evidence_score', label: '经理：H 价值举证', optional: true },
    { key: 'base_amount', label: '专员/主管：基数', optional: true }, { key: 'factor', label: '专员/主管：系数', optional: true }, { key: 'amount', label: '专员/主管：金额', optional: true }, { key: 'basis', label: '方案、考核或不适用依据' }] },
];

function fieldInput(spec: FieldSpec) {
  if (spec.kind === 'id') return <InputNumber min={1} precision={0} />;
  if (spec.kind === 'flag') return <Checkbox />;
  if (spec.kind === 'kind') return <Select style={{ minWidth: 180 }} options={[
    { value: 'MANAGER', label: '经理：截尾均值公式' }, { value: 'STAFF', label: '专员/主管：核定模板' }, { value: 'NOT_APPLICABLE', label: 'AI 有据不适用（显式零）' }, { value: 'PROJECT_ONLY', label: '仅核对 AH，不申报 AI' },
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
      if (file.size > 1_048_576) throw new Error('模板不得超过 1 MiB');
      const rows: unknown = JSON.parse(await file.text());
      if (!Array.isArray(rows) || !rows.length || rows.length > 10000 || !rows.every(row => row && typeof row === 'object' && typeof row.employee_no === 'string' && row.employee_no.trim() && ['MANAGER', 'STAFF', 'NOT_APPLICABLE', 'PROJECT_ONLY'].includes(row.kind) && typeof row.basis === 'string' && row.basis.trim())) throw new Error('模板须为 JSON 数组，每行必须含员工编号、考核序列和核定依据');
      form.setFieldValue('assessments', [...(form.getFieldValue('assessments') || []), ...rows]);
      setTemplateError(`已暂填 ${rows.length} 行。请展开职能绩效核对，保存试算时按唯一工号匹配并校验算式。`);
    } catch (e) { setTemplateError(e instanceof SyntaxError ? '无法解析 JSON，请核对模板格式' : e instanceof Error ? e.message : '模板无效'); }
  }
  const entries = groups.filter(group => !completion || group.key === 'assessments').map(group => ({ key: group.key, label: group.label, forceRender: true, children:
    <Form.List name={group.key}>{(items, { add, remove }) => <>
      {items.map(item => <Space key={item.key} wrap align="baseline">{group.fields.map(spec => <Form.Item
        key={spec.key} label={spec.label} name={[item.name, spec.key]} valuePropName={spec.kind === 'flag' ? 'checked' : 'value'}
        normalize={spec.optional && spec.kind !== 'flag' ? (v: string | null) => v || null : undefined}
        rules={spec.optional ? [] : [{ required: true, message: '请补齐办理依据' }]}
      >{fieldInput(spec)}</Form.Item>)}<Button type="text" danger onClick={() => remove(item.name)}>移除此行</Button></Space>)}
      <Button onClick={() => add()}>添加一行</Button></>}</Form.List>,
  }));
  return <Form form={form} layout="vertical" initialValues={initial} disabled={busy} onFinish={submit}>
    <Typography.Paragraph>{completion ? '只填此次待核的员工和列。已核列不要重复申报；只核 AH 可选“仅核对 AH”，不能拿空白代替无提成或不适用的依据。' : '按需填写，空表可先拉取真实开票和缺项。调整会保留新版本，旧版不被覆盖。'}</Typography.Paragraph>
    {!completion && <><CostEvidenceImport month={month} lines={lines} knownDigest={() => form.getFieldValue('cost_evidence_sha256')} onReady={sha => form.setFieldValue('cost_evidence_sha256', sha)} onBusy={setImporting} />
    <Form.Item name="cost_evidence_sha256" label="核定成本发布件 SHA-256（缺少归属的分项才需要）" normalize={(v: string) => v?.trim() || null}
      rules={[{ pattern: /^[0-9a-f]{64}$/, message: '请输入完整的 64 位小写 SHA-256' }]}><Input allowClear /></Form.Item></>}
    <Form.Item label="职能绩效模板（可选，按员工编号追加）" extra={'JSON 行示例：{"employee_no":"填写工号","kind":"STAFF","base_amount":"填写基数","factor":"填写系数","amount":"填写金额","basis":"核定依据"}；整个文件为行数组。'}>
      <input aria-label="导入职能绩效模板" type="file" accept=".json,application/json" onChange={e => { void importAssessments(e.target.files?.[0]); e.target.value = ''; }} />
      {templateError && <Typography.Paragraph>{templateError}</Typography.Paragraph>}
    </Form.Item>
    <Collapse defaultActiveKey={completion ? ['assessments'] : []} items={completion ? entries : [{ key: 'splits', label: '共同负责比例（按单项目、角色合计 100%）', forceRender: true, children:
      <Form.List name="splits">{(items, { add, remove }) => <>
        {items.map(item => <div key={item.key}><Space wrap align="baseline">
          <Form.Item label="单项目 ID" name={[item.name, 'project_id']} rules={[{ required: true }]}><InputNumber min={1} precision={0} /></Form.Item>
          <Form.Item label="角色" name={[item.name, 'role']} rules={[{ required: true }]}><Select style={{ width: 110 }} options={['PM','PA','QA','QC'].map(role => ({ value: role, label: role === 'QC' ? '质检员' : role }))} /></Form.Item>
          <Form.Item label="调整理由与依据" name={[item.name, 'basis']} rules={[{ required: true }]}><Input maxLength={240} /></Form.Item>
          <Button type="text" danger onClick={() => remove(item.name)}>移除此组</Button>
        </Space><Form.List name={[item.name, 'shares']}>{(shares, op) => <><Space wrap>{shares.map(share => <Space key={share.key} align="baseline">
          <Form.Item label="人员 ID" name={[share.name, 'person_id']} rules={[{ required: true }]}><InputNumber min={1} precision={0} /></Form.Item>
          <Form.Item label="占比 %" name={[share.name, 'percent']} rules={[{ required: true }]}><Input style={{ width: 80 }} /></Form.Item><Button type="text" onClick={() => op.remove(share.name)}>移除</Button>
        </Space>)}</Space><Button onClick={() => op.add()}>添加分配人员</Button></>}</Form.List></div>)}
        <Button onClick={() => add({ shares: [{}] })}>添加共同负责组</Button></>}</Form.List>,
    }, ...entries]} />
    <Form.Item style={{ marginTop: 16 }}><Button type="primary" htmlType="submit" disabled={importing} loading={busy}>{completion ? '保存绩效补充试算' : '保存依据并拉取试算'}</Button></Form.Item>
  </Form>;
}
