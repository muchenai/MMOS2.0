// HiUI full-page-edit: official frame with requirement business slots.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, PageHeader, Space } from '@hi-ui/hiui';
import { F, GS } from '@hi-ui/schema-core';
import dayjs from 'dayjs';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { Form, ProEditPage, ProEditPageProvider, SubmitButton, CancelButton, proEditPageShellStyles, useProEditPageContext } from '../../components/hiui-design-runtime/pro-edit-page';
import { PageOwnedMountBoundary } from './page-owned-mount-support';
import { api, ApiError, options, type Schema } from '../../features/projects/api';
import { pickFields, requirementGroups, type Field } from '../../features/projects/fieldDefinitions';
import { recognizeRequirement } from '../../features/projects/recognizeRequirement';
import styles from './index.module.scss';

type Props = { navigate: (path: string) => void; canViewList: boolean; canViewCreatedRecord: boolean };
type Choice = { id: number; title: string };

function makeField(field: Field, serverErrors: Record<string, { value: unknown; message: string }>) {
  const item = F(field.label, field.name).Placeholder('');
  if (field.kind === 'long') item.Textarea({ rows: 3, maxLength: field.max, 'aria-label': field.label }).MWP({ span: 24 });
  else if (field.kind === 'select') item.Select({ role: 'combobox', 'aria-label': field.label, clearable: true, data: field.options?.map(o => ({ id: o.value, title: o.label })) });
  else if (field.kind === 'bool') item.Select({ role: 'combobox', 'aria-label': field.label, clearable: true, data: [{ id: 'yes', title: '是' }, { id: 'no', title: '否' }] });
  else if (field.kind === 'number') item.Text({ useRawInput: true, inputMode: 'numeric', 'aria-label': field.label });
  else if (field.kind === 'date' || field.kind === 'datetime') item.Date({ clearable: true, format: field.kind === 'date' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm', showTime: field.kind === 'datetime' });
  else item.Text({ useRawInput: true, maxLength: field.max, 'aria-label': field.label });
  if (field.required) item.Required(`请填写${field.label}`);
  item.Rules([
    ...(field.required ? [{ required: true, whitespace: true, message: `请填写${field.label}` }] : []),
    { validator: (_rule, value, callback) => {
      if (field.required && typeof value === 'string' && !value.trim()) { callback(new Error(`请填写${field.label}`)); return; }
      if (field.kind === 'number' && value !== undefined && value !== null && value !== '' && (!/^\d+$/.test(String(value)) || Number(value) < 1 || Number(value) > 2147483647)) {
        callback(new Error('请填写有效人数')); return;
      }
      const error = serverErrors[field.name];
      callback(error && error.value === value ? new Error(error.message) : undefined);
    } },
  ]);
  return item.val;
}

function CreateForm({ onBack, onSaved }: { onBack: () => void; onSaved: (row: Schema['RequirementOut']) => void }) {
  const { formRef, loading } = useProEditPageContext();
  const [columns, setColumns] = useState(() => window.innerWidth < 640 ? 1 : window.innerWidth < 1100 ? 2 : 3);
  useEffect(() => {
    const update = () => setColumns(window.innerWidth < 640 ? 1 : window.innerWidth < 1100 ? 2 : 3);
    window.addEventListener('resize', update);
    return () => window.removeEventListener('resize', update);
  }, []);
  const [customers, setCustomers] = useState<Choice[]>([]);
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');
  const [serverErrors, setServerErrors] = useState<Record<string, { value: unknown; message: string }>>({});
  useEffect(() => {
    if (!Object.keys(serverErrors).length) return;
    const frame = requestAnimationFrame(() => { void formRef.current?.validate().catch(() => undefined); });
    return () => cancelAnimationFrame(frame);
  }, [serverErrors, formRef]);
  const [recognizing, setRecognizing] = useState(false);
  const recognition = useRef(0);
  useEffect(() => () => { recognition.current += 1; }, []);
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      void options('customers', { search: query, offset: 0, limit: 100 }, controller.signal)
        .then(result => { if (!controller.signal.aborted) setCustomers(previous => {
          const selected = formRef.current?.getFieldsValue().customer_id;
          const retained = previous.filter(item => item.id === selected);
          return Array.from(new Map([...retained, ...result.items.map(item => ({ id: item.id, title: item.label }))].map(item => [item.id, item])).values());
        }); })
        .catch(cause => { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '客户加载失败'); });
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, formRef]);
  const recognize = async () => {
    const values = formRef.current?.getFieldsValue() ?? {};
    const source = String(values.source_text ?? '');
    if (!source.trim()) { setError('请填写原始需求'); return; }
    const attempt = ++recognition.current;
    const parsed = recognizeRequirement(source);
    const fields = Object.fromEntries(Object.entries(parsed.fields).filter(([key]) => values[key] == null || values[key] === ''));
    if (typeof fields.accepts_part_time === 'boolean') fields.accepts_part_time = fields.accepts_part_time ? 'yes' : 'no';
    formRef.current?.setFieldsValue(fields);
    setError(parsed.warnings?.join('；') ?? '');
    if (!parsed.customerName || values.customer_id) return;
    setRecognizing(true);
    try {
      const result = await options('customers', { search: parsed.customerName, offset: 0, limit: 100 }, new AbortController().signal);
      if (attempt !== recognition.current) return;
      const matches = result.items.filter(item => item.label.includes(' · ') && item.label.split(' · ').slice(1).join(' · ').trim().normalize('NFKC') === parsed.customerName?.trim().normalize('NFKC'));
      if (result.count <= 100 && matches.length === 1 && !formRef.current?.getFieldsValue().customer_id) {
        setCustomers(previous => Array.from(new Map([...previous, { id: matches[0].id, title: matches[0].label }].map(item => [item.id, item])).values()));
        formRef.current?.setFieldsValue({ customer_id: matches[0].id });
      } else setError('请手动选择客户');
    } catch (cause) { if (attempt === recognition.current) setError(cause instanceof Error ? cause.message : '客户加载失败'); }
    finally { if (attempt === recognition.current) setRecognizing(false); }
  };
  const groups = useMemo(() => [
    GS('原始需求').Simple().Fields([F('需求原文', 'source_text').Textarea({ rows: 4, maxLength: 20000, 'aria-label': '需求原文' }).MWP({ span: 24 }).val]).CardProps({ size: 'lg' }).val,
    ...requirementGroups.map((group, index) => GS(group.title).Simple().Fields([
      ...(index === 0 ? [F('客户', 'customer_id').Select({ role: 'combobox', 'aria-label': '客户', data: customers, searchable: true, onSearch: setQuery, clearable: true }).Required('请选择客户').val,
        F('需求 ID', 'requirement_code').Placeholder('').Text({ useRawInput: true, maxLength: 64, 'aria-label': '需求 ID' }).val] : []),
      ...group.fields.map(field => makeField(field, serverErrors)),
    ]).CardProps({ size: 'lg' }).val),
  ], [customers, serverErrors]);
  const handleError = (cause: unknown) => {
    setError(cause instanceof Error ? cause.message : '创建失败');
    if (cause instanceof ApiError) {
      const issues = cause.validationFields.map(issue => ({ name: issue.name, message: ['missing', 'string_too_short'].includes(issue.type) ? `请填写${requirementGroups.flatMap(group => group.fields).find(field => field.name === issue.name)?.label ?? issue.name}` : '格式或取值不符合要求' }));
      if (cause.message.includes('需求名称')) issues.push({ name: 'name', message: cause.message });
      if (cause.message.includes('截止时间')) issues.push({ name: 'expires_at', message: cause.message });
      const values = formRef.current?.getFieldsValue() ?? {};
      setServerErrors(Object.fromEntries(issues.map(issue => [issue.name, { value: values[issue.name], message: issue.message }])));
    }
  };
  return <div className={styles.editPageRoot}>
    <PageHeader className={styles.pageHeader} title="创建需求" onBack={onBack} extra={<Button onClick={() => void recognize()} loading={recognizing} disabled={loading.submitLoading}>识别填充</Button>} />
    <div className={styles.whiteBody}>
      <ProEditPage groups={groups} onCancel={onBack} beforeSubmit={data => { setError(''); return data; }} onSubmitSuccess={row => onSaved(row as Schema['RequirementOut'])} onSubmitError={handleError}>
        <div className={proEditPageShellStyles.formScrollBody}>
          {error && <Alert type="danger" title={error} />}
          <Form initialValues={{}} formProps={{ labelPlacement: 'top' }} borderedGroups={false} gridProps={{ columnCount: columns, gutter: 40 }} />
        </div>
        <div className={proEditPageShellStyles.inlineEditFooter}><Space><CancelButton disabled={loading.submitLoading}>取消</CancelButton><SubmitButton disabled={recognizing}>创建需求</SubmitButton></Space></div>
      </ProEditPage>
    </div>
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
    const body = { ...pickFields(requirementGroups.flatMap(group => group.fields), normalized), customer_id: Number(values.customer_id), source_text: String(values.source_text ?? ''), requirement_code: String(values.requirement_code ?? '').trim() || null, idempotency_key: key.current } as Schema['RequirementCreateInput'];
    inFlight.current = api.saveRequirement(body).catch(cause => {
      // Definitive validation failures permit a corrected request; transport failures retain the key.
      if (cause instanceof ApiError && [400, 409, 422].includes(cause.status)) key.current = createIdempotencyKey();
      throw cause;
    }).finally(() => { inFlight.current = null; });
    return inFlight.current;
  }, []);
  return <PageOwnedMountBoundary suppressSharedHeader={false}>
    {created ? <div><PageHeader title="创建成功" /><Space><Button onClick={onBack}>返回</Button><Button type="primary" onClick={() => { key.current = createIdempotencyKey(); setCreated(undefined); }}>继续创建</Button></Space></div> :
      <ProEditPageProvider submitRequest={submitRequest}><CreateForm onBack={onBack} onSaved={row => canViewCreatedRecord ? navigate(`/requirements/${row.id}`) : setCreated(row)} /></ProEditPageProvider>}
  </PageOwnedMountBoundary>;
}

export default RequirementCreatePage;
