import { useCallback, useState } from 'react';
import { Alert, Button, Checkbox, DatePicker, Descriptions, Form, Input, Modal, Select, Space, Table, Tag } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { formatDateTime } from '../../shared/presentation/dateTime';

type Receipt = Schema['HistoricalAssignmentReceipt'];
type InputValues = Schema['HistoricalAssignmentInput'];
type FormValues = InputValues & { no_previous_assignment?: boolean };
type Snapshot = Schema['HistoricalAssignmentSnapshot'];
type ReferenceKind = keyof Snapshot;
const fields: { key: ReferenceKind; label: string }[] = [
  { key: 'department', label: '部门' }, { key: 'position', label: '岗位' },
  { key: 'work_location', label: '工作地点' }, { key: 'manager', label: '直属经理' },
];

function ResourceSelect({ personId, kind, label, value, onChange, onName, initial, disabled }: {
  personId: number; kind: ReferenceKind; label: string; value?: number | null; onChange?: (value: number | null) => void;
  onName: (name: string) => void; initial?: { id?: number | null; name?: string }; disabled: boolean;
}) {
  const [search, setSearch] = useState('');
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    '/api/v1/hr/people/{person_id}/historical-assignment-options', {
      params: { path: { person_id: personId }, query: { kind, search } }, signal,
    })), [personId, kind, search]), { refreshOnPermissionsChanged: true });
  const options = [...(state.data ?? [])];
  if (initial?.id && !options.some(row => row.id === initial.id)) {
    options.push({ id: initial.id, name: initial.name || '原关联' });
  }
  return <>
    <Select value={value} disabled={disabled} allowClear showSearch filterOption={false} onSearch={setSearch}
      placeholder={`请选择或搜索${label}`}
      loading={state.loading} options={options.map(row => ({ value: row.id, label: row.name }))}
      onChange={(next: number | undefined) => {
        onChange?.(next ?? null);
        if (next) onName(options.find(row => row.id === next)?.name ?? '');
      }} />
    {state.error && <Alert type="error" title="任职选项读取失败" action={<Button onClick={state.reload}>重试</Button>} />}
  </>;
}

function HistoryEditor({ personId, version, receipt, close, saved, denied }: {
  personId: number; version: number; receipt?: Receipt; close: () => void;
  saved: () => void; denied: (error: Error) => void;
}) {
  const [form] = Form.useForm<FormValues>();
  const noPreviousAssignment = Form.useWatch('no_previous_assignment', form);
  const mutation = useMutation(denied);
  const [preview, setPreview] = useState<InputValues>();
  const [showSaveError, setShowSaveError] = useState(false);

  const savePreview = () => {
    if (!preview) return;
    setShowSaveError(true);
    void mutation.run(() => result(erpApi.POST('/api/v1/hr/people/{person_id}/historical-assignments', {
      params: { path: { person_id: personId } }, body: preview,
    })), saved);
  };

  const snapshotItems = (phase: 'before' | 'after', snapshot: Snapshot | null | undefined) => fields.map(field => ({
    key: `${phase}-${field.key}`,
    label: `${phase === 'before' ? '变动前' : '变动后'}${field.label}`,
    children: snapshot === null ? '当时未任职' : snapshot?.[field.key]?.name || '待核对',
  }));

  return <Modal
    open
    centered
    width={760}
    title={receipt ? '核对历史任职补录' : '补录历史任职'}
    styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto', paddingRight: 8 } }}
    onCancel={() => { if (!mutation.pending) close(); }}
    footer={preview ? (
      <Space>
        <Button disabled={mutation.pending} onClick={() => { setPreview(undefined); setShowSaveError(false); }}>返回修改</Button>
        <Button disabled={mutation.pending} onClick={close}>取消</Button>
        <Button type="primary" loading={mutation.pending} onClick={savePreview}>确认保存补录</Button>
      </Space>
    ) : (
      <Space>
        <Button disabled={mutation.pending} onClick={close}>取消</Button>
        <Button type="primary" loading={mutation.pending} onClick={() => form.submit()}>预览补录内容</Button>
      </Space>
    )}
  >
    {preview ? <>
      <Alert type="info" showIcon style={{ marginBottom: 16 }} title="请核对本次补录内容"
        description="确认后才会保存。保存时系统还会检查日期、重复来源和任职冲突；缺项或冲突会按规则进入待核对。" />
      <Descriptions size="small" bordered column={2} items={[
        { key: 'source', label: '历史审批或来源编号', children: preview.source_reference },
        { key: 'evidence', label: '可核实材料依据', children: preview.evidence_reference || '未填写' },
        { key: 'from', label: '任职开始日期', children: preview.effective_from || '未填写' },
        { key: 'to', label: '任职结束日期', children: preview.effective_to || '未填写' },
        ...snapshotItems('before', preview.before),
        ...snapshotItems('after', preview.after),
        { key: 'reason', label: '补录或更正原因', children: preview.reason, span: 2 },
      ]} />
      {showSaveError && mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginTop: 16 }} />}
    </> : <Form form={form} layout="vertical" initialValues={{ ...receipt, no_previous_assignment: receipt?.before === null }} onFinish={formValues => {
      const { no_previous_assignment, ...values } = formValues;
      setShowSaveError(false);
      setPreview({
        ...values, effective_from: values.effective_from || null, effective_to: values.effective_to || null,
        before: no_previous_assignment ? null : values.before,
        expected_assignment_version: version, expected_record_version: receipt?.record_version ?? null,
      });
    }}>
      <Form.Item label="历史审批或来源编号" name="source_reference" rules={[{ required: true, whitespace: true }]}>
        <Input maxLength={500} placeholder="请输入历史审批单号或来源编号" disabled={!!receipt || mutation.pending} />
      </Form.Item>
      <Form.Item label="可核实材料依据" name="evidence_reference">
        <Input.TextArea maxLength={2000} placeholder="请填写可核实的材料依据（如历史合同、邮件或审批截图说明）" disabled={mutation.pending} />
      </Form.Item>
      <Space align="start" wrap>
        <Form.Item label="任职开始日期" name="effective_from"
          getValueProps={(value: string | null | undefined) => ({ value: value ? dayjs(value) : null })}
          getValueFromEvent={(value: Dayjs | null) => value?.format('YYYY-MM-DD') ?? null}>
          <DatePicker format="YYYY-MM-DD" placeholder="请选择任职开始日期" style={{ width: 200 }} disabled={mutation.pending} />
        </Form.Item>
        <Form.Item label="任职结束日期" name="effective_to"
          getValueProps={(value: string | null | undefined) => ({ value: value ? dayjs(value) : null })}
          getValueFromEvent={(value: Dayjs | null) => value?.format('YYYY-MM-DD') ?? null}>
          <DatePicker format="YYYY-MM-DD" placeholder="请选择任职结束日期" style={{ width: 200 }} disabled={mutation.pending} />
        </Form.Item>
      </Space>
      <Form.Item name="no_previous_assignment" valuePropName="checked">
        <Checkbox disabled={mutation.pending}>已核实此次为首次任职，变动前无任职信息</Checkbox>
      </Form.Item>
      {(['before', 'after'] as const).map(phase => <fieldset key={phase} disabled={mutation.pending}>
        <legend>{phase === 'before' ? '变动前任职' : '变动后任职'}</legend>
        {phase === 'before' && noPreviousAssignment ? <span>当时未任职</span> : fields.map(field => <Space key={field.key} align="start" wrap style={{ display: 'flex' }}>
          <Form.Item label={field.label} name={[phase, field.key, 'id']} style={{ width: 260 }}>
            <ResourceSelect personId={personId} kind={field.key} label={field.label} initial={receipt?.[phase]?.[field.key]} disabled={mutation.pending}
              onName={name => form.setFieldValue([phase, field.key, 'name'], name)} />
          </Form.Item>
          <Form.Item label={`当时${field.label}名称`} name={[phase, field.key, 'name']} style={{ width: 260 }}>
            <Input maxLength={128} placeholder={`请填写当时${field.label}名称（选填）`} />
          </Form.Item>
        </Space>)}
      </fieldset>)}
      <Form.Item label="补录或更正原因" name="reason" rules={[{ required: true, whitespace: true }]}>
        <Input.TextArea maxLength={1000} placeholder="请说明本次历史任职补录或更正的原因" disabled={mutation.pending} />
      </Form.Item>
    </Form>}
  </Modal>;
}

export function HistoricalAssignments({ personId, canImport, onSaved }: {
  personId: number; canImport: boolean; onSaved: () => void;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    '/api/v1/hr/people/{person_id}/historical-assignments', {
      params: { path: { person_id: personId } }, signal,
    })), [personId]), { refreshOnPermissionsChanged: true });
  const [editing, setEditing] = useState<{ receipt?: Receipt; assignmentVersion: number }>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const assignmentVersion = state.data.assignment_version;
  return <Space orientation="vertical" style={{ width: '100%', marginTop: 20 }}>
    {canImport && <Button onClick={() => setEditing({ assignmentVersion })}>补录历史任职</Button>}
    <Table rowKey="id" dataSource={state.data.items} pagination={{ pageSize: 10, hideOnSinglePage: true }}
      scroll={{ x: 1000 }} expandable={{ expandedRowRender: row => <Descriptions column={2} items={[
        { key: 'material', label: '材料依据', children: row.evidence_reference || '待补齐' },
        { key: 'reason', label: '补录原因', children: row.reason },
        ...(['before', 'after'] as const).flatMap(phase => fields.map(field => ({
          key: `${phase}-${field.key}`, label: `${phase === 'before' ? '变动前' : '变动后'}${field.label}`,
          children: row[phase] === null ? '当时未任职' : row[phase]?.[field.key]?.name || '待核对',
        }))),
      ]} /> }} columns={[
        { title: '历史来源', dataIndex: 'source_reference' },
        { title: '开始日期', dataIndex: 'effective_from', render: value => value || '待核对' },
        { title: '结束日期', dataIndex: 'effective_to', render: value => value || '待核对' },
        { title: '核对结果', render: (_, row) => <Tag color={row.status === 'APPLIED' ? 'green' : 'orange'}>{row.status === 'APPLIED' ? '已补录' : '待核对'}</Tag> },
        { title: '缺项或冲突', render: (_, row) => row.review_issues.join('、') || '—' },
        { title: '记录时间', dataIndex: 'updated_at', render: formatDateTime },
        ...(canImport ? [{ title: '操作', render: (_: unknown, row: Receipt) => <Button type="link" onClick={() => setEditing({ receipt: row, assignmentVersion })}>核对更正</Button> }] : []),
      ]} />
    {editing && canImport && <HistoryEditor personId={personId} version={editing.assignmentVersion}
      receipt={editing.receipt} close={() => setEditing(undefined)} denied={state.deny}
      saved={() => { setEditing(undefined); state.reload(); onSaved(); }} />}
  </Space>;
}
