import { withFinanceReturnTo } from '../../shared/navigation/financeNavigation';
import { attachmentLabel } from './presentation';
import { useCallback, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Space, Table } from 'antd';
import type { Capabilities } from '../projects/api';
import { useResource, useMutation } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { settlementApi, type SettlementLine } from './api';
import { canLinkPeople, canRevealIdentity } from './access';
import { ProtectedValue } from './ProtectedValue';
export function PartTimeSettlementPeople({ recordId, capabilities, navigate, savedQuery, onQueryChange, onChanged }: {
  savedQuery?: { search: string; status: string | undefined; offset: number };
  onQueryChange?: (query: { search: string; status: string | undefined; offset: number }) => void;
  onChanged?: () => void;
  recordId?: number;
  capabilities: Capabilities;
  navigate: (path: string) => void
}) {
  const [localQuery, setLocalQuery] = useState({ search: '', status: undefined as string | undefined, offset: 0 });
  const { search, status, offset } = savedQuery ?? localQuery;
  const setQuery = onQueryChange ?? setLocalQuery;
  const [draft, setDraft] = useState(search);
  const [selected, setSelected] = useState<SettlementLine>();
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.lines({ record_id: recordId, search, association_status: status, offset, limit: 20 }, signal), [recordId, search, status, offset]), { refreshOnPermissionsChanged: true });
  return <Space orientation='vertical' style={{ width: '100%' }}>
    <Space>
      <Input.Search aria-label='搜索人员' enterButton='搜索' value={draft} onChange={event => setDraft(event.target.value)} onSearch={value => {
        setQuery({ search: value.trim(), status, offset: 0 });
      }} />
      <Select aria-label='关联状态' placeholder='关联状态' allowClear value={status} onChange={value => {
        setQuery({ search, status: value, offset: 0 });
      }} options={[{ value: 'MATCHED', label: '已关联' },
      { value: 'PENDING', label: '待关联' }]} />
    </Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table rowKey='id' dataSource={state.data.items} locale={{ emptyText: '暂无明细' }} scroll={{ x: 900 }} pagination={{ current: Math.floor(offset / 20) + 1, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: page => setQuery({ search, status, offset: (page - 1) * 20 }) }} columns={[
      { title: '姓名', dataIndex: 'name' },
      { title: '项目名称', dataIndex: 'project_name' },
      { title: '项目编号', dataIndex: 'project_code' },
      { title: '审批单号', dataIndex: 'serial_number' },
      { title: '人员编号', dataIndex: 'subject_code', render: value => value ?? '待关联' },
      {
        title: '证件号码', render: (_, row) => <Space>
          <span>{row.identity_mask}</span>{canRevealIdentity(capabilities) && <ProtectedValue key={`${row.id}:${row.version}`} load={async () => (await settlementApi.identity(row.id)).identity_number} />}</Space>
      },
      { title: '结算金额', dataIndex: 'amount', render: value => value ?? '未知' },
      { title: '关联状态', dataIndex: 'association_status', render: value => value === 'MATCHED' ? '已关联' : '待关联' },
      { title: '备注', render: (_, row) => row.remark_available && canRevealIdentity(capabilities) ? <ProtectedValue key={`${row.id}:${row.version}:remark`} label='查看备注' load={async () => (await settlementApi.remark(row.id)).remark} /> : '—' },
      { title: '附件', render: (_, row) => attachmentLabel(row.attachment_ordinal, row.attachment_name, row.attachment_occurrence) },
      { title: '工作表', dataIndex: 'sheet_name' },
      { title: '来源行号', dataIndex: 'row_number' },
      { title: '操作', render: (_, row) => <Space>{recordId === undefined && <Button type='link' onClick={() => navigate(withFinanceReturnTo(`/finance/part-time-settlements/${row.record_id}`))}>来源</Button>}{canLinkPeople(capabilities) && row.can_link && row.association_status !== 'MATCHED' && <Button onClick={() => setSelected(row)}>关联</Button>}</Space> },
    ]} />}
    {selected && state.data && <PersonLink key={selected.id} line={selected} close={() => setSelected(undefined)} deny={state.deny} changed={() => {
      setSelected(undefined);
      state.reload();
      onChanged?.();
    }} />}
  </Space>;
}
function PersonLink({ line, close, changed, deny }: {
  line: SettlementLine;
  close: () => void;
  changed: () => void;
  deny: (error: Error) => void
}) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.candidates(line.id, signal), [line.id]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(deny);
  const submitKey = useRef(createIdempotencyKey());
  const [form] = Form.useForm<{
    subject: number | 'new';
    confirmation: string
  }>();
  return <Modal open title='人员关联' onCancel={close} footer={null} destroyOnHidden>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Form form={form} layout='vertical' onValuesChange={() => {
      submitKey.current = createIdempotencyKey();
    }} onFinish={values => void mutation.run(() => settlementApi.link(line.id, { subject_id: values.subject === 'new' ? null : values.subject, confirmed: true, confirmation_result: values.confirmation, version: line.version, idempotency_key: submitKey.current }), changed)}>
      <Form.Item name='subject' label='关联人员' rules={[{ required: true }]}>
        <Select options={[...state.data.map(item => ({ value: item.id, label: `${item.subject_code} ${item.name}` })), { value: 'new', label: '新建人员' }]} />
      </Form.Item>
      <Form.Item name='confirmation' label='确认结果' rules={[{ required: true, whitespace: true }]}>
        <Input.TextArea maxLength={1000} />
      </Form.Item>
      {mutation.error && <Alert type='error' title={mutation.error.message} />}<Button type='primary' htmlType='submit' loading={mutation.pending}>提交</Button>
    </Form>}
  </Modal>;
}
