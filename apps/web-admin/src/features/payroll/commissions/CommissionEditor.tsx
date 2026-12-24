import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Col, Collapse, Form, Input, InputNumber, Row, Select, Space, Typography } from 'antd';
import type { FormInstance } from 'antd';
import type { components } from '@mmos/api-client';
import { erpApi } from '../../../shared/api/client';
import { result } from '../../projects/api';
import { COMMISSION_ROLE_LABELS as roles } from '../presentation';
import CostEvidenceImport from './CostEvidenceImport';

type Inputs = components['schemas']['CommissionInputs'];
type AssessmentRow = NonNullable<Inputs['assessments']>[number];
type PersonOption = { person_id: number; name: string; employee_no: string };
type FieldSpec = { key: string; label: string; kind?: 'id' | 'date' | 'flag'; optional?: boolean };

const apiAny = erpApi as unknown as {
  GET: (path: string, init?: Record<string, unknown>) => Promise<{ data?: unknown; error?: unknown; response: Response }>;
  POST: (path: string, init?: Record<string, unknown>) => Promise<{ data?: unknown; error?: unknown; response: Response }>;
};

const OTHER_GROUPS: { key: Exclude<keyof Inputs, 'cost_evidence_sha256' | 'splits' | 'assessments'>; label: string; fields: FieldSpec[] }[] = [
  {
    key: 'openings',
    label: 'PM 期初亏损余额（已有结转请勿重复填写）',
    fields: [
      { key: 'person_id', label: 'PM 人员编号', kind: 'id' },
      { key: 'balance', label: '期初待抵亏损' },
      { key: 'basis', label: '交接或清零依据' },
    ],
  },
  {
    key: 'teaching',
    label: '带教提成（财务填写，学员单独计算提成比例）',
    fields: [
      { key: 'manager_id', label: '带教经理编号', kind: 'id' },
      { key: 'learner_income', label: '学员不含税收入合计' },
      { key: 'learner_profit', label: '学员税后利润合计' },
      { key: 'amount', label: '财务核定带教提成' },
      { key: 'basis', label: '带教期、认证及备案依据' },
    ],
  },
  {
    key: 'awards',
    label: '带教成果补贴（每名学员一次 3,000 元）',
    fields: [
      { key: 'manager_id', label: '带教经理编号', kind: 'id' },
      { key: 'learner_id', label: '学员编号', kind: 'id' },
      { key: 'review_date', label: '期末评审日期', kind: 'date' },
      { key: 'passed_and_employed', label: '已核实评审通过且当时在职', kind: 'flag' },
      { key: 'basis', label: '结业评审及在职依据' },
    ],
  },
  {
    key: 'quality_exceptions',
    label: '亏损项目质检特批（限已审批 100 元）',
    fields: [
      { key: 'project_id', label: '项目编号', kind: 'id' },
      { key: 'person_id', label: '质检员编号', kind: 'id' },
      { key: 'approval_ref', label: '特批审批依据' },
    ],
  },
];

const ASSESSMENT_KIND_OPTIONS = [
  { value: 'MANAGER', label: '经理（按平均提成测算）' },
  { value: 'STAFF', label: '专员/主管（按基数和系数测算）' },
  { value: 'NOT_APPLICABLE', label: '不适用职能绩效（记 0 元）' },
  { value: 'PROJECT_ONLY', label: '仅核对项目提成（不报职能绩效）' },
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
  basis: 'basis', '核定依据（必填）': 'basis', 核定依据: 'basis', 依据: 'basis', 备注: 'basis',
  leverage: 'leverage', 经理岗位系数: 'leverage',
  base_score: 'base_score', 经理基础达标分: 'base_score',
  evidence_score: 'evidence_score', 经理价值举证分: 'evidence_score',
  no_project_commission: 'no_project_commission', 无项目提成: 'no_project_commission',
  '本月无项目提成及保底（是/否）': 'no_project_commission',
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

function mapTableToAssessments(matrix: string[][]): AssessmentRow[] {
  if (matrix.length < 2) throw new Error('表格至少需包含表头和 1 行数据');
  const headers = matrix[0].map(h => HEADER_ALIASES[h.trim()] ?? '');
  if (!headers.includes('employee_no') || !headers.includes('basis')) {
    throw new Error('表格需包含「员工编号」和「核定依据」列，请先下载标准 Excel 模板');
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
      ...(rec.no_project_commission && ['true', '1', '是', 'Y', 'yes'].includes(rec.no_project_commission) ? { no_project_commission: true } : {}),
      basis: rec.basis,
    } as AssessmentRow;
  });
}

function fieldInput(spec: FieldSpec) {
  if (spec.kind === 'id') return <InputNumber min={1} precision={0} style={{ width: '100%' }} />;
  if (spec.kind === 'flag') return <Checkbox />;
  return <Input type={spec.kind === 'date' ? 'date' : 'text'} maxLength={240} />;
}

function sanitizeAssessment(row: Partial<AssessmentRow>): AssessmentRow {
  const kind = row.kind ?? 'STAFF';
  const base: Record<string, unknown> = {
    kind,
    basis: (row.basis ?? '').trim(),
  };
  if (row.employee_no && row.employee_no.trim()) {
    base.employee_no = row.employee_no.trim();
  } else if (row.person_id != null) {
    base.person_id = row.person_id;
  }
  if (row.no_project_commission) {
    base.no_project_commission = true;
  }
  if (kind === 'MANAGER') {
    if (row.leverage) base.leverage = String(row.leverage).trim();
    if (row.base_score) base.base_score = String(row.base_score).trim();
    if (row.evidence_score) base.evidence_score = String(row.evidence_score).trim();
  } else if (kind === 'STAFF') {
    if (row.base_amount) base.base_amount = String(row.base_amount).trim();
    if (row.factor) base.factor = String(row.factor).trim();
    if (row.amount) base.amount = String(row.amount).trim();
  }
  return base as unknown as AssessmentRow;
}

function AssessmentRowCard({
  index,
  fieldName,
  form,
  personOptions,
  personLoading,
  onSearchPerson,
  onRemove,
}: {
  index: number;
  fieldName: number;
  form: FormInstance<Inputs>;
  personOptions: PersonOption[];
  personLoading: boolean;
  onSearchPerson: (keyword: string) => void;
  onRemove: () => void;
}) {
  const kind = Form.useWatch(['assessments', fieldName, 'kind'], form) as AssessmentRow['kind'] | undefined;
  const currentEmpNo = Form.useWatch(['assessments', fieldName, 'employee_no'], form) as string | undefined;

  const selectOptions = useMemo(() => {
    const base = personOptions.map(p => ({
      value: p.employee_no,
      label: `${p.name}（${p.employee_no}）`,
    }));
    if (currentEmpNo && !base.some(opt => opt.value === currentEmpNo)) {
      return [{ value: currentEmpNo, label: currentEmpNo }, ...base];
    }
    return base;
  }, [personOptions, currentEmpNo]);

  function handleKindChange(nextKind: AssessmentRow['kind']) {
    const clear: Record<string, null> = {};
    if (nextKind !== 'MANAGER') {
      clear.leverage = null;
      clear.base_score = null;
      clear.evidence_score = null;
    }
    if (nextKind !== 'STAFF') {
      clear.base_amount = null;
      clear.factor = null;
      clear.amount = null;
    }
    const list = [...((form.getFieldValue('assessments') as Partial<AssessmentRow>[]) || [])];
    list[fieldName] = { ...(list[fieldName] || {}), ...clear, kind: nextKind };
    form.setFieldValue('assessments', list);
  }

  return (
    <Card
      size="small"
      title={`第 ${index + 1} 条职能绩效`}
      extra={
        <Button type="link" danger size="small" style={{ paddingInline: 0 }} onClick={onRemove}>
          移除此行
        </Button>
      }
      style={{ marginBottom: 12, background: '#fafcff' }}
    >
      <Form.Item name={[fieldName, 'person_id']} hidden>
        <Input />
      </Form.Item>
      <Row gutter={12}>
        <Col xs={24} md={12}>
          <Form.Item
            label="员工（姓名 / 工号）"
            name={[fieldName, 'employee_no']}
            rules={[{ required: true, message: '请选择员工' }]}
          >
            <Select
              showSearch
              allowClear
              filterOption={false}
              loading={personLoading}
              placeholder="输入姓名或员工编号搜索"
              notFoundContent={personLoading ? '加载中...' : '未找到匹配员工'}
              options={selectOptions}
              onSearch={onSearchPerson}
              onChange={val => {
                const list = [...((form.getFieldValue('assessments') as Partial<AssessmentRow>[]) || [])];
                list[fieldName] = { ...(list[fieldName] || {}), employee_no: val ?? undefined, person_id: undefined };
                form.setFieldValue('assessments', list);
              }}
            />
          </Form.Item>
        </Col>
        <Col xs={24} md={12}>
          <Form.Item
            label="人员类别"
            name={[fieldName, 'kind']}
            rules={[{ required: true, message: '请选择人员类别' }]}
          >
            <Select
              placeholder="请选择人员类别"
              options={ASSESSMENT_KIND_OPTIONS}
              onChange={handleKindChange}
            />
          </Form.Item>
        </Col>
      </Row>

      {kind === 'MANAGER' && (
        <Row gutter={12}>
          <Col xs={24} sm={8}>
            <Form.Item
              label="经理岗位系数"
              name={[fieldName, 'leverage']}
              rules={[{ required: true, message: '请填写经理岗位系数' }]}
            >
              <Input placeholder="例如 1.0" maxLength={24} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item
              label="经理基础达标分"
              name={[fieldName, 'base_score']}
              rules={[{ required: true, message: '请填写经理基础达标分' }]}
            >
              <Input placeholder="例如 80" maxLength={24} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item
              label="经理价值举证分"
              name={[fieldName, 'evidence_score']}
              rules={[{ required: true, message: '请填写经理价值举证分' }]}
            >
              <Input placeholder="例如 15" maxLength={24} />
            </Form.Item>
          </Col>
        </Row>
      )}

      {kind === 'STAFF' && (
        <Row gutter={12}>
          <Col xs={24} sm={8}>
            <Form.Item
              label="绩效基数"
              name={[fieldName, 'base_amount']}
              rules={[{ required: true, message: '请填写绩效基数' }]}
            >
              <Input placeholder="例如 1000.00" maxLength={24} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item
              label="考核系数"
              name={[fieldName, 'factor']}
              rules={[{ required: true, message: '请填写考核系数' }]}
            >
              <Input placeholder="例如 0.8" maxLength={24} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item
              label="绩效金额"
              name={[fieldName, 'amount']}
              rules={[{ required: true, message: '请填写绩效金额（须等于基数 × 系数）' }]}
            >
              <Input placeholder="须等于基数 × 系数" maxLength={24} />
            </Form.Item>
          </Col>
        </Row>
      )}

      {(kind === 'NOT_APPLICABLE' || kind === 'PROJECT_ONLY') && (
        <Typography.Paragraph type="secondary" style={{ marginTop: -4, marginBottom: 12 }}>
          {kind === 'NOT_APPLICABLE'
            ? '不适用职能绩效时，系统将把本月职能绩效记为 0.00 元，无需填写数值项。'
            : '仅核对项目提成时，本次不上报职能绩效数值项，仅用于核实项目提成或保底。'}
        </Typography.Paragraph>
      )}

      <Row gutter={12} align="middle">
        <Col xs={24} md={14}>
          <Form.Item
            label="核定依据"
            name={[fieldName, 'basis']}
            rules={[{ required: true, message: '请填写方案、考核或不适用依据' }]}
          >
            <Input placeholder="例如：2026年11月职能考核结果表 / 飞书审批单号" maxLength={240} />
          </Form.Item>
        </Col>
        <Col xs={24} md={10}>
          <Form.Item
            name={[fieldName, 'no_project_commission']}
            valuePropName="checked"
            style={{ marginBottom: 4, marginTop: 6 }}
            extra="仅用于声明该员工本月无项目提成及 Offer 保底（项目提成记 0.00 元），与是否上报职能绩效互不影响。"
          >
            <Checkbox>确认本月无项目提成及保底</Checkbox>
          </Form.Item>
        </Col>
      </Row>
    </Card>
  );
}

export default function CommissionEditor({
  initial,
  month,
  lines,
  busy,
  completion,
  submit,
}: {
  initial: Inputs;
  month: string;
  lines: components['schemas']['CommissionBatchOut']['lines'];
  busy: boolean;
  completion: boolean;
  submit: (value: Inputs) => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);
  const [downloadingTpl, setDownloadingTpl] = useState(false);
  const [parsingFile, setParsingFile] = useState(false);
  const [form] = Form.useForm<Inputs>();
  const [templateFeedback, setTemplateFeedback] = useState<{ type: 'success' | 'error' | 'warning'; message: string } | null>(null);
  const [personOptions, setPersonOptions] = useState<PersonOption[]>([]);
  const [personLoading, setPersonLoading] = useState(false);
  const [activePanels, setActivePanels] = useState<string[]>(() => (completion ? ['assessments'] : []));

  const loadPersonOptions = useCallback(async (keyword = '') => {
    setPersonLoading(true);
    try {
      const res = (await result(
        apiAny.GET('/api/v1/payroll/commissions/person-options', {
          params: { query: keyword ? { keyword } : {} },
          cache: 'no-store',
        }),
      )) as { items?: PersonOption[] } | null;
      setPersonOptions(Array.isArray(res?.items) ? res.items : []);
    } catch {
      // Keep existing options if search fails transiently
    } finally {
      setPersonLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    void result(
      apiAny.GET('/api/v1/payroll/commissions/person-options', {
        params: { query: {} },
        cache: 'no-store',
      }),
    )
      .then(res => {
        const items = (res as { items?: PersonOption[] } | null)?.items;
        if (!cancelled && Array.isArray(items)) setPersonOptions(items);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  async function downloadAssessmentTemplate() {
    if (downloadingTpl || parsingFile) return;
    setDownloadingTpl(true);
    setTemplateFeedback(null);
    try {
      const blob = (await result(
        apiAny.GET('/api/v1/payroll/commissions/{month}/assessments/template', {
          params: { path: { month } },
          parseAs: 'blob',
          cache: 'no-store',
        }),
      )) as Blob;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${month}-职能绩效导入模板.xlsx`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setTemplateFeedback({ type: 'error', message: e instanceof Error ? e.message : '模板下载失败，请稍后重试' });
    } finally {
      setDownloadingTpl(false);
    }
  }

  async function importAssessments(file: File | undefined) {
    if (!file) return;
    setParsingFile(true);
    setTemplateFeedback(null);
    try {
      if (file.size <= 0 || file.size > 1_048_576) {
        throw new Error('上传文件需非空且不超过 1MB');
      }
      const lower = file.name.toLowerCase();
      let rows: AssessmentRow[];
      if (lower.endsWith('.xlsx')) {
        const res = (await result(
          apiAny.POST('/api/v1/payroll/commissions/{month}/assessments/parse', {
            params: { path: { month } },
            body: { file: file.name },
            bodySerializer: () => {
              const fd = new FormData();
              fd.append('file', file, file.name);
              return fd;
            },
          }),
        )) as { rows?: AssessmentRow[] };
        rows = Array.isArray(res?.rows) ? res.rows : [];
      } else if (lower.endsWith('.csv')) {
        rows = mapTableToAssessments(parseCsvRows(await file.text()));
      } else if (lower.endsWith('.json')) {
        const parsed: unknown = JSON.parse(await file.text());
        if (
          !Array.isArray(parsed) ||
          !parsed.length ||
          parsed.length > 10000 ||
          !parsed.every(
            row =>
              row &&
              typeof row === 'object' &&
              typeof (row as AssessmentRow).employee_no === 'string' &&
              (row as AssessmentRow).employee_no?.trim() &&
              ['MANAGER', 'STAFF', 'NOT_APPLICABLE', 'PROJECT_ONLY'].includes((row as AssessmentRow).kind) &&
              typeof (row as AssessmentRow).basis === 'string' &&
              (row as AssessmentRow).basis.trim(),
          )
        ) {
          throw new Error('模板缺少必填项，每行须提供员工编号、人员类别和核定依据');
        }
        rows = parsed as AssessmentRow[];
      } else {
        throw new Error('仅支持标准 Excel（.xlsx）或 CSV 模板文件');
      }
      if (!rows.length || rows.length > 10000) throw new Error('导入行数需在 1 至 10,000 行之间');
      form.setFieldValue('assessments', [...(form.getFieldValue('assessments') || []), ...rows]);
      setActivePanels(prev => (prev.includes('assessments') ? prev : [...prev, 'assessments']));
      setTemplateFeedback({
        type: 'success',
        message: `已填入 ${rows.length} 行，请在下方核对明细后点击「${completion ? '保存补充试算' : '保存并开始试算'}」。`,
      });
    } catch (e) {
      setTemplateFeedback({
        type: 'error',
        message: e instanceof SyntaxError ? '文件内容无法读取，请下载标准 Excel 模板填写后重新上传' : e instanceof Error ? e.message : '模板校验未通过，请核对后重试',
      });
    } finally {
      setParsingFile(false);
    }
  }

  function handleFinish(raw: Inputs) {
    const cleanedAssessments = (raw.assessments || []).map(row => sanitizeAssessment(row));
    const payload: Inputs = completion
      ? { assessments: cleanedAssessments }
      : {
          ...raw,
          ...(cleanedAssessments.length || raw.assessments ? { assessments: cleanedAssessments } : {}),
        };
    submit(payload);
  }

  const manualAssessmentsBlock = (
    <Form.List name="assessments">
      {(items, { add, remove }) => (
        <>
          {items.map((item, idx) => (
            <AssessmentRowCard
              key={item.key}
              index={idx}
              fieldName={item.name}
              form={form}
              personOptions={personOptions}
              personLoading={personLoading}
              onSearchPerson={kw => void loadPersonOptions(kw)}
              onRemove={() => remove(item.name)}
            />
          ))}
          <Button type="dashed" block onClick={() => add({ no_project_commission: false })}>
            + 新增一条职能绩效记录
          </Button>
        </>
      )}
    </Form.List>
  );

  const otherCollapseItems = OTHER_GROUPS.map(group => ({
    key: group.key,
    label: group.label,
    forceRender: true,
    children: (
      <Form.List name={group.key}>
        {(items, { add, remove }) => (
          <>
            {items.map(item => (
              <Row key={item.key} gutter={12} align="bottom" style={{ marginBottom: 8 }}>
                {group.fields.map(spec => (
                  <Col key={spec.key} xs={24} sm={12} md={6}>
                    <Form.Item
                      label={spec.label}
                      name={[item.name, spec.key]}
                      valuePropName={spec.kind === 'flag' ? 'checked' : 'value'}
                      normalize={spec.optional && spec.kind !== 'flag' ? (v: string | null) => v || null : undefined}
                      rules={spec.optional ? [] : [{ required: true, message: '请填写此项' }]}
                      style={{ marginBottom: 8 }}
                    >
                      {fieldInput(spec)}
                    </Form.Item>
                  </Col>
                ))}
                <Col>
                  <Form.Item style={{ marginBottom: 8 }}>
                    <Button type="text" danger onClick={() => remove(item.name)}>
                      移除此行
                    </Button>
                  </Form.Item>
                </Col>
              </Row>
            ))}
            <Button onClick={() => add()}>添加一行</Button>
          </>
        )}
      </Form.List>
    ),
  }));

  return (
    <Form form={form} layout="vertical" initialValues={initial} disabled={busy} onFinish={handleFinish}>
      <Typography.Paragraph type="secondary">
        {completion
          ? '只补充尚未核对的项目提成或职能绩效。可通过上方 Excel 模板批量导入，或在下方逐行手工录入；选「仅核对项目提成（不报职能绩效）」时不填绩效数值。'
          : '可先留空试算，查看开票数据和待补项目；如需补录成本或绩效，按下方步骤导入或录入即可。调整后会保留历史试算版本。'}
      </Typography.Paragraph>

      {!completion && (
        <>
          <CostEvidenceImport
            month={month}
            lines={lines}
            onReady={sha => form.setFieldValue('cost_evidence_sha256', sha)}
            onBusy={setImporting}
          />
          <Form.Item name="cost_evidence_sha256" hidden>
            <Input />
          </Form.Item>
        </>
      )}

      <Card size="small" title={completion ? '方式一：批量导入职能绩效模板（Excel / CSV）' : '步骤二：批量导入职能绩效（可选）'} style={{ marginBottom: 16 }}>
        <Space orientation="vertical" size={10} style={{ width: '100%' }}>
          <Typography.Text type="secondary">
            请下载标准 Excel 模板，按「员工编号、人员类别、对应考核指标、核定依据」填写后上传；导入内容会自动填入下方列表，便于逐行复核。
          </Typography.Text>
          <input
            ref={picker}
            hidden
            style={{ display: 'none' }}
            aria-label="导入职能绩效模板"
            type="file"
            accept=".xlsx,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,text/csv"
            onChange={e => {
              void importAssessments(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
          <Space wrap>
            <Button loading={downloadingTpl} disabled={parsingFile || busy} onClick={() => void downloadAssessmentTemplate()}>
              下载职能绩效模板（Excel）
            </Button>
            <Button loading={parsingFile} disabled={downloadingTpl || busy} onClick={() => picker.current?.click()}>
              选择模板文件（Excel / CSV）
            </Button>
          </Space>
          {templateFeedback && <Alert showIcon type={templateFeedback.type} title={templateFeedback.message} />}
        </Space>
      </Card>

      {completion ? (
        <Card size="small" title="方式二：逐行手工录入 / 核对职能绩效明细" style={{ marginBottom: 16 }}>
          {manualAssessmentsBlock}
        </Card>
      ) : (
        <Collapse
          activeKey={activePanels}
          onChange={keys => setActivePanels(Array.isArray(keys) ? keys.map(String) : [String(keys)])}
          items={[
            {
              key: 'assessments',
              label: '逐行手工录入 / 核对职能绩效明细',
              forceRender: true,
              children: manualAssessmentsBlock,
            },
            {
              key: 'splits',
              label: '共同负责比例（同一项目、同一角色合计 100%）',
              forceRender: true,
              children: (
                <Form.List name="splits">
                  {(items, { add, remove }) => (
                    <>
                      {items.map(item => (
                        <Card
                          key={item.key}
                          size="small"
                          style={{ marginBottom: 10 }}
                          extra={
                            <Button type="link" danger size="small" onClick={() => remove(item.name)}>
                              移除此组
                            </Button>
                          }
                        >
                          <Row gutter={12}>
                            <Col xs={24} sm={8}>
                              <Form.Item label="项目编号" name={[item.name, 'project_id']} rules={[{ required: true, message: '请填写项目编号' }]}>
                                <InputNumber min={1} precision={0} style={{ width: '100%' }} />
                              </Form.Item>
                            </Col>
                            <Col xs={24} sm={6}>
                              <Form.Item label="角色" name={[item.name, 'role']} rules={[{ required: true, message: '请选择角色' }]}>
                                <Select options={['PM', 'PA', 'QA', 'QC'].map(role => ({ value: role, label: roles[role] }))} />
                              </Form.Item>
                            </Col>
                            <Col xs={24} sm={10}>
                              <Form.Item label="调整理由与依据" name={[item.name, 'basis']} rules={[{ required: true, message: '请填写调整理由' }]}>
                                <Input maxLength={240} />
                              </Form.Item>
                            </Col>
                          </Row>
                          <Form.List name={[item.name, 'shares']}>
                            {(shares, op) => (
                              <>
                                {shares.map(share => (
                                  <Row key={share.key} gutter={12} align="bottom">
                                    <Col xs={12} sm={10}>
                                      <Form.Item label="人员编号" name={[share.name, 'person_id']} rules={[{ required: true, message: '请填写人员编号' }]}>
                                        <InputNumber min={1} precision={0} style={{ width: '100%' }} />
                                      </Form.Item>
                                    </Col>
                                    <Col xs={8} sm={8}>
                                      <Form.Item label="占比 %" name={[share.name, 'percent']} rules={[{ required: true, message: '请填写占比' }]}>
                                        <Input placeholder="例如 50" />
                                      </Form.Item>
                                    </Col>
                                    <Col>
                                      <Form.Item>
                                        <Button type="text" danger onClick={() => op.remove(share.name)}>
                                          移除
                                        </Button>
                                      </Form.Item>
                                    </Col>
                                  </Row>
                                ))}
                                <Button size="small" onClick={() => op.add()}>
                                  添加分配人员
                                </Button>
                              </>
                            )}
                          </Form.List>
                        </Card>
                      ))}
                      <Button onClick={() => add({ shares: [{}] })}>添加共同负责组</Button>
                    </>
                  )}
                </Form.List>
              ),
            },
            ...otherCollapseItems,
          ]}
        />
      )}

      <Form.Item style={{ marginTop: 16 }}>
        <Button type="primary" htmlType="submit" disabled={importing || parsingFile} loading={busy}>
          {completion ? '保存补充试算' : '保存并开始试算'}
        </Button>
      </Form.Item>
    </Form>
  );
}
