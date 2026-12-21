import { useState } from 'react';
import { COMMISSION_ROLE_LABELS as roles } from '../presentation';
import CostEvidenceImport from './CostEvidenceImport';
import { Button, Checkbox, Collapse, Form, Input, InputNumber, Select, Space, Typography } from 'antd';
import type { components } from '@mmos/api-client';

type Inputs = components['schemas']['CommissionInputs'];
type AssessmentRow = NonNullable<Inputs['assessments']>[number];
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

const KIND_ALIASES: Record<string, AssessmentRow['kind']> = {
  MANAGER: 'MANAGER',
  经理: 'MANAGER',
  STAFF: 'STAFF',
  '专员/主管': 'STAFF',
  专员: 'STAFF',
  主管: 'STAFF',
  NOT_APPLICABLE: 'NOT_APPLICABLE',
  不适用: 'NOT_APPLICABLE',
  PROJECT_ONLY: 'PROJECT_ONLY',
  仅项目提成: 'PROJECT_ONLY',
};

const HEADER_ALIASES: Record<string, string> = {
  employee_no: 'employee_no', 员工编号: 'employee_no', 工号: 'employee_no',
  kind: 'kind', 人员类别: 'kind', 类别: 'kind',
  base_amount: 'base_amount', 绩效基数: 'base_amount', 基数: 'base_amount',
  factor: 'factor', 考核系数: 'factor', 系数: 'factor',
  amount: 'amount', 绩效金额: 'amount', 金额: 'amount',
  basis: 'basis', 核定依据: 'basis', 依据: 'basis', 备注: 'basis',
  leverage: 'leverage', 经理岗位系数: 'leverage',
  base_score: 'base_score', 经理基础达标分: 'base_score',
  evidence_score: 'evidence_score', 经理价值举证分: 'evidence_score',
  no_project_commission: 'no_project_commission', 无项目提成: 'no_project_commission',
};

function parseCsvRows(text: string): string[][] {
  const clean = text.replace(/^\uFEFF/, '');
  const out: string[][] = [];
  let row: string[] = [];
  let cur = '';
  let inQuotes = false;
  for (let i = 0; i < clean.length; i += 1) {
    const ch = clean[i];
    if (inQuotes) {
      if (ch === '"' && clean[i + 1] === '"') { cur += '"'; i += 1; }
      else if (ch === '"') inQuotes = false;
      else cur += ch;
    } else if (ch === '"') inQuotes = true;
    else if (ch === ',') { row.push(cur.trim()); cur = ''; }
    else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && clean[i + 1] === '\n') i += 1;
      row.push(cur.trim()); cur = '';
      if (row.some(cell => cell !== '')) out.push(row);
      row = [];
    } else cur += ch;
  }
  if (cur.length > 0 || row.length > 0) {
    row.push(cur.trim());
    if (row.some(cell => cell !== '')) out.push(row);
  }
  return out;
}

async function inflateRaw(bytes: Uint8Array): Promise<string> {
  const ds = new DecompressionStream('deflate-raw');
  const writer = ds.writable.getWriter();
  void writer.write(new Uint8Array(bytes));
  void writer.close();
  return new Response(ds.readable).text();
}

async function parseXlsxRows(buffer: ArrayBuffer): Promise<string[][]> {
  const view = new DataView(buffer);
  const bytes = new Uint8Array(buffer);
  const decoder = new TextDecoder('utf-8');
  const entries = new Map<string, string>();
  let eocd = bytes.length - 22;
  while (eocd >= 0 && view.getUint32(eocd, true) !== 0x06054b50) eocd -= 1;
  if (eocd < 0) throw new Error('Excel 文件结构无效');
  const cdCount = view.getUint16(eocd + 10, true);
  let ptr = view.getUint32(eocd + 16, true);
  for (let i = 0; i < cdCount; i += 1) {
    if (view.getUint32(ptr, true) !== 0x02014b50) break;
    const method = view.getUint16(ptr + 10, true);
    const compSize = view.getUint32(ptr + 20, true);
    const nameLen = view.getUint16(ptr + 28, true);
    const extraLen = view.getUint16(ptr + 30, true);
    const commentLen = view.getUint16(ptr + 32, true);
    const localOffset = view.getUint32(ptr + 42, true);
    const name = decoder.decode(bytes.subarray(ptr + 46, ptr + 46 + nameLen));
    ptr += 46 + nameLen + extraLen + commentLen;
    if (name === 'xl/sharedStrings.xml' || name === 'xl/worksheets/sheet1.xml') {
      const lNameLen = view.getUint16(localOffset + 26, true);
      const lExtraLen = view.getUint16(localOffset + 28, true);
      const start = localOffset + 30 + lNameLen + lExtraLen;
      const slice = bytes.subarray(start, start + compSize);
      entries.set(name, method === 0 ? decoder.decode(slice) : await inflateRaw(slice));
    }
  }
  const sheetXml = entries.get('xl/worksheets/sheet1.xml');
  if (!sheetXml) throw new Error('未找到 Excel 第一个工作表');
  const parser = new DOMParser();
  const strings: string[] = [];
  const sstXml = entries.get('xl/sharedStrings.xml');
  if (sstXml) {
    const sstDoc = parser.parseFromString(sstXml, 'application/xml');
    Array.from(sstDoc.getElementsByTagName('si')).forEach(si => {
      strings.push(Array.from(si.getElementsByTagName('t')).map(t => t.textContent ?? '').join(''));
    });
  }
  const doc = parser.parseFromString(sheetXml, 'application/xml');
  const colIndex = (ref: string) => {
    const letters = ref.replace(/[0-9]/g, '');
    let idx = 0;
    for (let i = 0; i < letters.length; i += 1) idx = idx * 26 + (letters.charCodeAt(i) - 64);
    return Math.max(0, idx - 1);
  };
  const matrix: string[][] = [];
  Array.from(doc.getElementsByTagName('row')).forEach(r => {
    const cells: string[] = [];
    Array.from(r.getElementsByTagName('c')).forEach(c => {
      const idx = colIndex(c.getAttribute('r') ?? 'A1');
      const type = c.getAttribute('t');
      const v = c.getElementsByTagName('v')[0]?.textContent ?? '';
      const isText = c.getElementsByTagName('t')[0]?.textContent ?? '';
      const val = type === 's' ? (strings[Number(v)] ?? '') : type === 'inlineStr' ? isText : v;
      while (cells.length <= idx) cells.push('');
      cells[idx] = val.trim();
    });
    if (cells.some(x => x !== '')) matrix.push(cells);
  });
  return matrix;
}

function mapTableToAssessments(matrix: string[][]): AssessmentRow[] {
  if (matrix.length < 2) throw new Error('表格至少需包含表头和 1 行数据');
  const headers = matrix[0].map(h => HEADER_ALIASES[h.trim()] ?? '');
  if (!headers.includes('employee_no') || !headers.includes('basis')) {
    throw new Error('表格需包含「员工编号」和「核定依据」列（可选「人员类别」「绩效基数」「考核系数」「绩效金额」）');
  }
  return matrix.slice(1).map((cells, index) => {
    const rec: Record<string, string> = {};
    headers.forEach((key, idx) => { if (key && cells[idx]) rec[key] = cells[idx].trim(); });
    const rawKind = rec.kind ? KIND_ALIASES[rec.kind.toUpperCase()] ?? KIND_ALIASES[rec.kind] : 'STAFF';
    if (!rec.employee_no || !rawKind || !rec.basis) {
      throw new Error(`第 ${index + 2} 行缺少员工编号、有效人员类别或核定依据`);
    }
    return {
      employee_no: rec.employee_no,
      kind: rawKind,
      ...(rec.base_amount ? { base_amount: rec.base_amount } : {}),
      ...(rec.factor ? { factor: rec.factor } : {}),
      ...(rec.amount ? { amount: rec.amount } : {}),
      ...(rec.leverage ? { leverage: rec.leverage } : {}),
      ...(rec.base_score ? { base_score: rec.base_score } : {}),
      ...(rec.evidence_score ? { evidence_score: rec.evidence_score } : {}),
      ...(rec.no_project_commission && ['true', '1', '是', 'Y'].includes(rec.no_project_commission) ? { no_project_commission: true } : {}),
      basis: rec.basis,
    } as AssessmentRow;
  });
}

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
      const lower = file.name.toLowerCase();
      let rows: AssessmentRow[];
      if (lower.endsWith('.csv')) {
        rows = mapTableToAssessments(parseCsvRows(await file.text()));
      } else if (lower.endsWith('.xlsx')) {
        rows = mapTableToAssessments(await parseXlsxRows(await file.arrayBuffer()));
      } else {
        const parsed: unknown = JSON.parse(await file.text());
        if (!Array.isArray(parsed) || !parsed.length || parsed.length > 10000 || !parsed.every(row => row && typeof row === 'object' && typeof row.employee_no === 'string' && row.employee_no.trim() && ['MANAGER', 'STAFF', 'NOT_APPLICABLE', 'PROJECT_ONLY'].includes(row.kind) && typeof row.basis === 'string' && row.basis.trim())) {
          throw new Error('请按模板填写，每行都需提供员工编号、人员类别和核定依据');
        }
        rows = parsed as AssessmentRow[];
      }
      if (!rows.length || rows.length > 10000) throw new Error('导入行数需在 1 至 10,000 行之间');
      form.setFieldValue('assessments', [...(form.getFieldValue('assessments') || []), ...rows]);
      setTemplateError(`已填入 ${rows.length} 行，请展开职能绩效核对。保存试算时将按工号匹配并检查计算结果。`);
    } catch (e) { setTemplateError(e instanceof SyntaxError ? '文件无法读取，请核对 JSON/CSV/XLSX 模板格式' : e instanceof Error ? e.message : '模板无效'); }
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
    <Form.Item label="批量导入职能绩效（可选，支持 CSV / XLSX / JSON 模板）" extra={'支持表头「员工编号、人员类别、绩效基数、考核系数、绩效金额、核定依据」的 CSV/XLSX 表格，或 JSON 行数组。'}>
      <input aria-label="导入职能绩效模板" type="file" accept=".csv,.xlsx,.json,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/json" onChange={e => { void importAssessments(e.target.files?.[0]); e.target.value = ''; }} />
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
