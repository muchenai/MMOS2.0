import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Select, Space, Result } from 'antd';
import { ArrowLeftOutlined } from '@ant-design/icons';
import { DatePicker } from '@mmos/ui';
import dayjs from 'dayjs';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { api, ApiError, options, type Schema } from '../../features/projects/api';
import { pickFields, requirementGroups, safeLink, type Field } from '../../features/projects/fieldDefinitions';
import { recognizeRequirement } from '../../features/projects/recognizeRequirement';
import styles from './index.module.css';

type Props = { navigate: (path: string) => void; canViewList: boolean; canViewCreatedRecord: boolean };
type Choice = { id: number; title: string };
const allFields = requirementGroups.flatMap(group => group.fields);
const REQUIREMENT_CODE_PATTERN = /^[A-Za-z0-9][A-Za-z0-9-]*$/;
const REQUIREMENT_CODE_MESSAGE = '仅限字母、数字、连字符，以字母或数字开头';

function validHttpUrl(raw: string): boolean {
  if (!safeLink(raw) || /\s/.test(raw)) return false;
  try {
    const { hostname } = new URL(raw);
    return hostname === 'localhost' || hostname.includes('.') || hostname.startsWith('[');
  } catch {
    return false;
  }
}
const sections = [
  { title: '业务信息', fields: ['business_type', 'pricing_method', 'confidentiality_level', 'business_tags', 'languages', 'expires_at', 'domain_knowledge', 'tool_capabilities'] },
  { title: '人员需求', fields: ['headcount', 'personnel_level', 'expected_city', 'accepts_part_time', 'resource_start_date', 'resource_end_date', 'daily_hours', 'personnel_profile'] },
  { title: '文档与目标', fields: ['rule_document_url', 'target_efficiency', 'target_accuracy'] },
];

function fieldControl(field: Field) {
  if (field.kind === 'long') return <Input.TextArea rows={3} maxLength={field.max} placeholder={field.placeholder} />;
  if (field.kind === 'select') return <Select allowClear options={field.options} placeholder={field.placeholder ?? `请选择${field.label}`} />;
  if (field.kind === 'bool') return <Select allowClear options={[{ value: 'yes', label: '是' }, { value: 'no', label: '否' }]} placeholder={`请选择是否${field.label}`} />;
  if (field.kind === 'date' || field.kind === 'datetime') return <DatePicker showTime={field.kind === 'datetime'} format={field.kind === 'date' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm'} placeholder={field.kind === 'datetime' ? '选择日期和小时' : '请选择日期'} />;
  return <Input maxLength={field.max} inputMode={field.kind === 'number' ? 'numeric' : undefined} placeholder={field.placeholder} />;
}

function CreateForm({ onBack, onSaved, submitRequest }: {
  onBack: () => void; onSaved: (row: Schema['RequirementOut']) => void;
  submitRequest: (values: Record<string, unknown>) => Promise<Schema['RequirementOut']>;
}) {
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const [customers, setCustomers] = useState<Choice[]>([]);
  const [query, setQuery] = useState('');
  const [customerRefresh, setCustomerRefresh] = useState(0);
  const [error, setError] = useState('');
  const [errorScrollSeq, setErrorScrollSeq] = useState(0);
  const [recognizing, setRecognizing] = useState(false);
  const recognition = useRef(0);
  const errorRef = useRef<HTMLDivElement>(null);
  useEffect(() => () => { recognition.current += 1; }, []);
  useEffect(() => {
    if (!errorScrollSeq || !error) return;
    errorRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
  }, [errorScrollSeq, error]);
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      void options('customers', { search: query, offset: 0, limit: 100 }, controller.signal)
        .then(result => { if (!controller.signal.aborted) setCustomers(previous => {
          const selected = form.getFieldsValue().customer_id;
          const retained = previous.filter(item => item.id === selected);
          return Array.from(new Map([...retained, ...result.items.map(item => ({ id: item.id, title: item.label }))].map(item => [item.id, item])).values());
        }); })
        .catch(cause => { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '客户加载失败'); });
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, form, customerRefresh]);
  const recognize = async () => {
    const values = form.getFieldsValue() ?? {};
    const source = String(values.source_text ?? '');
    if (!source.trim()) { setError('请填写原始需求'); return; }
    const attempt = ++recognition.current;
    const parsed = recognizeRequirement(source);
    const fields: Record<string, unknown> = Object.fromEntries(Object.entries(parsed.fields).filter(([key]) => values[key] == null || values[key] === ''));
    if (typeof fields.accepts_part_time === 'boolean') fields.accepts_part_time = fields.accepts_part_time ? 'yes' : 'no';
    for (const field of allFields) {
      if ((field.kind === 'date' || field.kind === 'datetime') && fields[field.name]) fields[field.name] = dayjs(String(fields[field.name]));
    }
    form.setFieldsValue(fields);
    setError(parsed.warnings?.join('；') ?? '');
    if (!parsed.customerName || values.customer_id) return;
    setRecognizing(true);
    try {
      const result = await options('customers', { search: parsed.customerName, offset: 0, limit: 100 }, new AbortController().signal);
      if (attempt !== recognition.current) return;
      const matches = result.items.filter(item => item.label.includes(' · ') && item.label.split(' · ').slice(1).join(' · ').trim().normalize('NFKC') === parsed.customerName?.trim().normalize('NFKC'));
      if (result.count <= 100 && matches.length === 1 && !form.getFieldsValue().customer_id) {
        setCustomers(previous => Array.from(new Map([...previous, { id: matches[0].id, title: matches[0].label }].map(item => [item.id, item])).values()));
        form.setFieldsValue({ customer_id: matches[0].id });
      } else setError('请手动选择客户');
    } catch (cause) { if (attempt === recognition.current) setError(cause instanceof Error ? cause.message : '客户加载失败'); }
    finally { if (attempt === recognition.current) setRecognizing(false); }
  };

  const submit = async (values: Record<string, unknown>) => {
    setError('');
    setSaving(true);
    try { onSaved(await submitRequest(values)); }
    catch (cause) {
      setError(cause instanceof Error ? cause.message : '创建失败');
      let mappedToField = false;
      if (cause instanceof ApiError) {
        if (cause.status === 422 && cause.message === '客户已停用，请重新选择') {
          recognition.current += 1;
          form.setFieldValue('customer_id', undefined);
          setCustomers([]);
          setQuery('');
          setCustomerRefresh(value => value + 1);
        }
        const issues = cause.validationFields.map(issue => ({
          name: issue.name,
          errors: [['missing', 'string_too_short'].includes(issue.type)
            ? `请填写${allFields.find(field => field.name === issue.name)?.label ?? issue.name}`
            : issue.name === 'requirement_code' && issue.type === 'string_pattern_mismatch'
              ? REQUIREMENT_CODE_MESSAGE
              : '格式或取值不符合要求'],
        }));
        if (cause.message.includes('需求名称')) issues.push({ name: 'name', errors: [cause.message] });
        if (cause.message.includes('需求 ID')) issues.push({ name: 'requirement_code', errors: [cause.message] });
        if (cause.message.includes('截止时间')) issues.push({ name: 'expires_at', errors: [cause.message] });
        if (cause.message.includes('文档链接')) issues.push({ name: 'rule_document_url', errors: [cause.message] });
        if (cause.message.includes('结束日期')) issues.push({ name: 'resource_end_date', errors: [cause.message] });
        if (cause.message.includes('客户')) issues.push({ name: 'customer_id', errors: [cause.message] });
        if (issues.length) {
          form.setFields(issues);
          const firstField = issues[0].name;
          mappedToField =
            firstField === 'requirement_code'
            || firstField === 'customer_id'
            || allFields.some(field => field.name === firstField);
          if (mappedToField) {
            try {
              form.scrollToField(firstField, { block: 'center' });
            } catch {
              mappedToField = false;
            }
          }
        }
      }
      if (!mappedToField) {
        setErrorScrollSeq(seq => seq + 1);
      }
    } finally { setSaving(false); }
  };
  const renderField = (name: string) => {
    const field = allFields.find(item => item.name === name)!;
    const full = ['daily_hours', 'personnel_profile', 'rule_document_url'].includes(name);
    const wide = ['domain_knowledge', 'tool_capabilities', 'target_efficiency', 'target_accuracy'].includes(name);
    return <div key={name} data-field-key={name} className={full ? styles.full : wide ? styles.wide : undefined}>
      <Form.Item
        name={name}
        label={field.label}
        dependencies={name === 'resource_end_date' ? ['resource_start_date'] : undefined}
        rules={[
          ...(field.required ? [{ required: true, whitespace: true, message: `请填写${field.label}` }] : []),
          ...(field.kind === 'number' ? [{ validator: (_: unknown, value: unknown) =>
            value == null || value === '' || (/^\d+$/.test(String(value)) && Number(value) >= 1 && Number(value) <= 2147483647)
              ? Promise.resolve() : Promise.reject(new Error('请填写有效人数')) }] : []),
          ...(field.kind === 'url' ? [{ validator: (_: unknown, value: unknown) => {
            const text = String(value ?? '').trim();
            return !text || validHttpUrl(text)
              ? Promise.resolve()
              : Promise.reject(new Error('文档链接须为有效 HTTP(S) 地址'));
          } }] : []),
          ...(name === 'resource_end_date' ? [{ validator: (_: unknown, value: unknown) => {
            const start = form.getFieldValue('resource_start_date');
            if (!start || !value) return Promise.resolve();
            return dayjs(value as string).format('YYYY-MM-DD') < dayjs(start as string).format('YYYY-MM-DD')
              ? Promise.reject(new Error('结束日期不能早于开始日期'))
              : Promise.resolve();
          } }] : []),
        ]}
      >
        {fieldControl(field)}
      </Form.Item>
    </div>;
  };
  return <div className={styles.page}>
    <header className={styles.header}><Button type="text" icon={<ArrowLeftOutlined />} aria-label="返回" onClick={onBack} /><h1>创建需求</h1></header>
    {error && <div ref={errorRef} className={styles.error}><Alert type="error" showIcon title={error} /></div>}
    <Form form={form} name="requirement-create" layout="vertical" onFinish={values => void submit(values)} disabled={saving} requiredMark scrollToFirstError={{ block: 'center' }}>
      <div className={styles.layout}>
        <aside className={styles.source}>
          <h2>原文识别</h2>
          <Form.Item name="source_text" label="需求原文"><Input.TextArea rows={12} maxLength={20000} placeholder="粘贴需求原文，点击下方「识别填充」可自动解析字段" /></Form.Item>
          <Button block onClick={() => void recognize()} loading={recognizing} disabled={saving}>识别填充</Button>
        </aside>
        <div className={styles.formPanel}>
          <section className={styles.section}><h2>客户与需求</h2><div className={styles.grid}>
            <div data-field-key="requirement_code">
              <Form.Item
                name="requirement_code"
                label="需求 ID"
                rules={[
                  {
                    validator: (_: unknown, value: unknown) => {
                      const text = String(value ?? '').trim();
                      if (!text) return Promise.resolve();
                      if (text.length > 64) return Promise.reject(new Error('需求 ID 最多 64 个字符'));
                      return REQUIREMENT_CODE_PATTERN.test(text)
                        ? Promise.resolve()
                        : Promise.reject(new Error(REQUIREMENT_CODE_MESSAGE));
                    },
                  },
                ]}
              >
                <Input maxLength={64} placeholder="例如 REQ-2026-001" />
              </Form.Item>
            </div>
            <div data-field-key="customer_id"><Form.Item name="customer_id" label="客户" rules={[{ required: true, message: '请选择客户' }]}>
              <Select showSearch={{ filterOption: false, onSearch: setQuery }} allowClear placeholder="请选择客户" options={customers.map(item => ({ value: item.id, label: item.title }))} />
            </Form.Item></div>
            {renderField('name')}
          </div></section>
          {sections.map(section => <section className={styles.section} key={section.title}><h2>{section.title}</h2>
            <div className={styles.grid}>{section.fields.map(renderField)}</div>
          </section>)}
          <footer className={styles.footer}><Space><Button onClick={onBack} disabled={saving}>取消</Button><Button type="primary" htmlType="submit" aria-label="创建需求" aria-busy={saving} loading={saving} disabled={recognizing}>创建需求</Button></Space></footer>
        </div>
      </div>
    </Form>
  </div>;
}

export function RequirementCreatePage({ navigate, canViewList, canViewCreatedRecord }: Props) {
  const key = useRef(createIdempotencyKey());
  const inFlight = useRef<Promise<Schema['RequirementOut']> | null>(null);
  const [created, setCreated] = useState<Schema['RequirementOut']>();
  const onBack = () => navigate(canViewList ? '/requirements' : '/');
  const submitRequest = useCallback((values: Record<string, unknown>) => {
    if (inFlight.current) return inFlight.current;
    const normalized = { ...values };
    for (const group of requirementGroups) for (const field of group.fields) {
      if ((field.kind === 'date' || field.kind === 'datetime') && values[field.name]) normalized[field.name] = field.kind === 'date' ? dayjs(values[field.name] as string).format('YYYY-MM-DD') : dayjs(values[field.name] as string).toISOString();
    }
    normalized.headcount = values.headcount == null || values.headcount === '' ? null : Number(values.headcount);
    normalized.accepts_part_time = values.accepts_part_time === 'yes' || values.accepts_part_time === true ? true : values.accepts_part_time === 'no' || values.accepts_part_time === false ? false : null;
    if (typeof normalized.rule_document_url === 'string') normalized.rule_document_url = normalized.rule_document_url.trim();
    const body = { ...pickFields(requirementGroups.flatMap(group => group.fields), normalized), customer_id: Number(values.customer_id), source_text: String(values.source_text ?? ''), requirement_code: String(values.requirement_code ?? '').trim() || null, idempotency_key: key.current } as Schema['RequirementCreateInput'];
    inFlight.current = api.saveRequirement(body).catch(cause => {
      // Definitive validation failures permit a corrected request; transport failures retain the key.
      if (cause instanceof ApiError && [400, 409, 422].includes(cause.status)) key.current = createIdempotencyKey();
      throw cause;
    }).finally(() => { inFlight.current = null; });
    return inFlight.current;
  }, []);
  return created ? <Result status="success" title="创建成功" extra={<Space><Button aria-label="返回" onClick={onBack}>返回</Button><Button type="primary" onClick={() => { key.current = createIdempotencyKey(); setCreated(undefined); }}>继续创建</Button></Space>} /> :
    <CreateForm submitRequest={submitRequest} onBack={onBack} onSaved={row => canViewCreatedRecord ? navigate(`/requirements/${row.id}`) : setCreated(row)} />;
}

export default RequirementCreatePage;
