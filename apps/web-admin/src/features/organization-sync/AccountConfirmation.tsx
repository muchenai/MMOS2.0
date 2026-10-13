import { useCallback, useRef, useState } from 'react';
import { Alert, Button, Select, Space, Table } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { syncApi, type SyncSchema } from './api';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';

export function AccountConfirmation({ batchId, version, enabled, onDenied }: { batchId: number; version: number; enabled: boolean; onDenied: (error: Error) => void }) {
  const [q, setQ] = useState('');
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState<SyncSchema['DirectoryAccountPreviewOut']>();
  const [result, setResult] = useState<SyncSchema['DirectoryAccountConfirmOut']>();
  const nonce = useRef(createIdempotencyKey());
  const people = useResource(useCallback((signal: AbortSignal) => syncApi.items(batchId, signal, 0, q), [batchId, q]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(onDenied);
  const candidates = people.data?.items.filter(row => row.entity_kind === 'PERSON' && row.target_id && (row.status === 'SUCCEEDED' || row.classification === 'UNCHANGED')) ?? [];
  const conflict = !!mutation.error;
  return <>
    <Alert type="info" showIcon title="账号开通与人员导入独立；停用账号和身份冲突不会自动处理。" description={enabled ? '只选择本批明确人员，先预览再确认。' : '独立账号开通开关未开放，仅可查看。'} />
    {mutation.error && <Alert type="error" showIcon title={`账号确认未完成：${mutation.error.message} 请重新核实并预览。`} />}
    {!people.data ? <ResourceState error={people.error} reload={people.reload} /> : <>
      <Select mode="multiple" showSearch filterOption={false} aria-label="选择开通账号人员" style={{ width: '100%', marginBlock: 16 }} placeholder="搜索并选择已导入或已明确映射的人员" disabled={!enabled || mutation.pending} maxCount={100} onSearch={setQ} value={selected} onChange={values => { setSelected(values); setPreview(undefined); setResult(undefined); nonce.current = createIdempotencyKey(); }} options={candidates.map(row => ({ value: row.target_id!, label: `${row.target_name ?? '人员'} · ${row.employee_no ?? row.target_id}` }))} />
      <Space wrap><Button disabled={!enabled || !selected.length} loading={mutation.pending} onClick={() => { setPreview(undefined); void mutation.run(() => syncApi.accountsPreview(batchId, { person_ids: selected }), setPreview); }}>预览账号开通</Button>
        {preview && !conflict && <Button type="primary" loading={mutation.pending} disabled={!preview.can_confirm} onClick={() => void mutation.run(() => syncApi.accountsConfirm(batchId, { person_ids: selected, expected_version: version, preview_digest: preview.preview_digest, idempotency_key: nonce.current }), value => { setResult(value); setPreview(undefined); })}>确认账号开通</Button>}</Space>
      {preview && !conflict && <Table rowKey="person_id" dataSource={preview.items} pagination={false} columns={[{ title: '员工编号', dataIndex: 'employee_no' }, { title: '姓名', dataIndex: 'name' }, { title: '准备状态', dataIndex: 'status', render: (value: string) => ({ ELIGIBLE: '可开通', READY: '已开通', CONFLICT: '冲突，请人工核实' })[value as 'ELIGIBLE' | 'READY' | 'CONFLICT'] ?? value }]} />}
    </>}
    {result && <Alert type="success" showIcon title={`确认记录 #${result.confirmation_id}：新建账号 ${result.accounts_created} 个、绑定身份 ${result.identities_bound} 个、关联人员 ${result.people_linked} 人；本次确认 ${result.ready} 人。`} />}
  </>;
}
