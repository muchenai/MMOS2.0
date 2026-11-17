import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Space, Table, Tag } from 'antd';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { bankingApi } from '../banking/api';
import { BankAccountSelect } from '../banking/BankAccountField';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import type { Schema } from '../projects/api';
import type { CashActionProps } from './CashEntryActions';
import { formatCashDisplay } from './cashDisplay';

export function CashTransferAction(props: CashActionProps) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const clear = () => setOpen(false);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  if (!props.entry.can_manage_transfer) return null;
  return <>
    <Button onClick={() => setOpen(true)}>{props.entry.transfer_status ? '查看转账' : '关联转账'}</Button>
    {open && <TransferDialog key={`${props.entry.id}:${props.entry.version}`} {...props} onClose={() => setOpen(false)} />}
  </>;
}

function TransferDialog({ entry, onChanged, onDenied, onClose }: CashActionProps & { onClose: () => void }) {
  const [page, setPage] = useState(1);
  const [target, setTarget] = useState<number>();
  const [marking, setMarking] = useState(false);
  const [reason, setReason] = useState('');
  const state = useResource(useCallback(signal => bankingApi.transfers({ entry_id: entry.id, offset: (page - 1) * 20, limit: 20 }, signal), [entry.id, page]));
  const mutation = useMutation(error => { state.deny(error); onDenied(error); });
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const key = (content: unknown) => {
    const serialized = JSON.stringify(content);
    if (attempt.current?.content !== serialized) attempt.current = { content: serialized, key: createIdempotencyKey() };
    return attempt.current.key;
  };
  const saved = () => { onClose(); onChanged(); };
  const pair = state.data?.transfers?.find(row => row.outgoing_entry_id === entry.id || row.incoming_entry_id === entry.id);
  const intent = state.data?.intents?.find(row => row.entry_id === entry.id);
  const associate = (row: Schema['BankTransferCandidate']) => {
    const body = { outgoing_entry_id: row.outgoing_entry_id, incoming_entry_id: row.incoming_entry_id, outgoing_version: row.outgoing_version, incoming_version: row.incoming_version };
    void mutation.run(() => bankingApi.transfer({ ...body, idempotency_key: key(body) }), saved);
  };
  return <Modal open title="内部转账" width={800} onCancel={() => { if (!mutation.pending) onClose(); }} footer={<Button disabled={mutation.pending} onClick={onClose}>关闭</Button>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" style={{ width: '100%' }}>
      {pair ? <>
        <Tag>已关联</Tag>
        <span>#{pair.outgoing_entry_id} → #{pair.incoming_entry_id}</span>
      </> : <>
        {intent && <Space><Tag>待配对</Tag><span>{intent.target_account_label}</span></Space>}
        <Table<Schema['BankTransferCandidate']> rowKey={row => `${row.outgoing_entry_id}:${row.incoming_entry_id}`} size="small" dataSource={state.data.items} scroll={{ x: 600 }} locale={{ emptyText: '暂无可关联流水' }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage, disabled: mutation.pending }} columns={[
          { title: '流水', render: (_, row) => `#${entry.id === row.outgoing_entry_id ? row.incoming_entry_id : row.outgoing_entry_id}` },
          { title: '银行账户', render: (_, row) => entry.id === row.outgoing_entry_id ? row.incoming_account_label : row.outgoing_account_label },
          { title: '日期', render: (_, row) => entry.id === row.outgoing_entry_id ? row.incoming_date : row.outgoing_date },
          { title: '金额', dataIndex: 'amount', render: formatCashDisplay },
          { title: '操作', render: (_, row) => <Button loading={mutation.pending} onClick={() => associate(row)}>关联</Button> },
        ]} />
        {!intent && !marking && <Button onClick={() => setMarking(true)}>标记转账</Button>}
        {!intent && marking && <Form layout="vertical">
          <Form.Item label="对方账户" required><BankAccountSelect aria-label="对方账户" value={target} onChange={setTarget} excludeAccountId={entry.bank_account_id ?? undefined} disabled={mutation.pending} /></Form.Item>
          <Button loading={mutation.pending} disabled={!target} onClick={() => {
            const body = { entry_id: entry.id, entry_version: entry.version, target_account_id: target! };
            void mutation.run(() => bankingApi.createTransferIntent({ ...body, idempotency_key: key(body) }), saved);
          }}>确认标记</Button>
        </Form>}
      </>}
      {(pair || intent) && <>
        <label htmlFor="transfer-cancel-reason">撤销原因</label>
        <Input.TextArea id="transfer-cancel-reason" value={reason} maxLength={1000} disabled={mutation.pending} onChange={event => setReason(event.target.value)} />
        <Button danger loading={mutation.pending} disabled={!reason.trim()} onClick={() => {
          const record = pair ?? intent!;
          const body = { version: record.version, reason: reason.trim(), idempotency_key: key({ pair: pair?.id, intent: intent?.id, version: record.version, reason: reason.trim() }) };
          void mutation.run(async () => {
            if (pair) await bankingApi.cancelTransfer(pair.id, body);
            else await bankingApi.cancelTransferIntent(intent!.id, body);
          }, saved);
        }}>{pair ? '撤销关联' : '撤销标记'}</Button>
      </>}
    </Space>}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
  </Modal>;
}
