import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Pagination, Select, Space, Table } from 'antd';
import { ApiError } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { syncApi, type SyncSchema } from './api';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';

export function AccountConfirmation({ batchId, version, onClose, onDenied }: { batchId: number; version: number; onClose: () => void; onDenied: (error: Error) => void }) {
  const [q, setQ] = useState('');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState<SyncSchema['DirectoryAccountPreviewOut']>();
  const [result, setResult] = useState<SyncSchema['DirectoryAccountConfirmOut']>();
  const nonce = useRef(createIdempotencyKey());
  const people = useResource(useCallback((signal: AbortSignal) => syncApi.items(batchId, signal, (page - 1) * 20, q, { entity_kind: 'PERSON' }), [batchId, page, q]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(onDenied);
  useEffect(() => {
    if (people.error instanceof ApiError && [401, 403, 404].includes(people.error.status)) onDenied(people.error);
  }, [people.error, onDenied]);
  const candidates = people.data?.items.filter(row => row.entity_kind === 'PERSON' && row.target_id && (row.status === 'SUCCEEDED' || row.classification === 'UNCHANGED')) ?? [];
  const conflict = !!mutation.error;
  return <>
    {mutation.error && <Alert type="error" showIcon title={`账号确认未完成：${mutation.error.message} 请重新核实并预览。`} />}
    {!people.data ? <ResourceState error={people.error} reload={people.reload} /> : <>
      <Select mode="multiple" showSearch filterOption={false} aria-label="选择开通账号人员" style={{ width: '100%', marginBlock: 16 }} placeholder="选择人员" disabled={mutation.pending} maxCount={100} onSearch={value => { setQ(value); setPage(1); }} value={selected} onChange={values => { setSelected(values); setPreview(undefined); setResult(undefined); nonce.current = createIdempotencyKey(); }} options={candidates.map(row => ({ value: row.target_id!, label: `${row.target_name ?? '人员'} · ${row.employee_no ?? row.target_id}` }))} />
      {people.data.total > 20 && <Pagination simple current={page} pageSize={20} total={people.data.total} onChange={setPage} showSizeChanger={false} />}
      <Space wrap><Button disabled={!selected.length} loading={mutation.pending} onClick={() => { setPreview(undefined); setResult(undefined); void mutation.run(() => syncApi.accountsPreview(batchId, { person_ids: selected }), setPreview); }}>预览账号</Button>
        {preview && !conflict && <Button type="primary" loading={mutation.pending} disabled={!preview.can_confirm} onClick={() => void mutation.run(() => syncApi.accountsConfirm(batchId, { person_ids: selected, expected_version: version, preview_digest: preview.preview_digest, idempotency_key: nonce.current }), value => { setResult(value); setPreview(undefined); })}>确认开通</Button>}<Button disabled={mutation.pending} onClick={onClose}>{result ? '完成' : '暂不开通'}</Button></Space>
      {preview && !conflict && <Table rowKey="person_id" dataSource={preview.items} pagination={false} columns={[{ title: '员工编号', dataIndex: 'employee_no' }, { title: '姓名', dataIndex: 'name' }, { title: '准备状态', dataIndex: 'status', render: (value: string) => ({ ELIGIBLE: '可开通', READY: '已开通', CONFLICT: '冲突，请人工核实' })[value as 'ELIGIBLE' | 'READY' | 'CONFLICT'] ?? value }]} />}
    </>}
    {result && <Alert type="success" showIcon title={`本次确认 ${result.ready} 人，新建账号 ${result.accounts_created} 个`} />}
  </>;
}
