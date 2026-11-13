import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Pagination, Select, Space, Table, Typography } from 'antd';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import type { Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { cashApi, type CashEntry } from '../operations/cashApi';
import { formatCashDisplay } from '../operations/cashDisplay';
import { bankingApi } from './api';
import { BankAccountSelect } from './BankAccountField';

export function BankTransfers({ canManage, onChanged }: { canManage: boolean; onChanged: () => void }) {
  return <BankTransfersView key={canManage ? 'manage' : 'read'} canManage={canManage} onChanged={onChanged} />;
}

function BankTransfersView({ canManage, onChanged }: { canManage: boolean; onChanged: () => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback(signal => bankingApi.transfers({ offset: (page - 1) * 20, limit: 20 }, signal), [page]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const [selected, setSelected] = useState<Schema['BankTransferCandidate']>();
  const [cancelling, setCancelling] = useState<Schema['BankTransferOut']>();
  const [marking, setMarking] = useState<Schema['BankTransferEntry']>();
  const [targetAccountId, setTargetAccountId] = useState<number>();
  const [cancellingIntent, setCancellingIntent] = useState<Schema['BankTransferIntentOut']>();
  const [reason, setReason] = useState('');
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  useEffect(() => {
    const clear = () => {
      setSelected(undefined);
      setCancelling(undefined);
      setMarking(undefined);
      setCancellingIntent(undefined);
      setTargetAccountId(undefined);
      setReason('');
      attempt.current = undefined;
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const key = (content: string) => { if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() }; return attempt.current.key; };
  const changed = () => { state.reload(); setSelected(undefined); setCancelling(undefined); setMarking(undefined); setCancellingIntent(undefined); onChanged(); };
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>{state.error && <ResourceState error={state.error} reload={state.reload} />}<Typography.Title level={5}>账户流水</Typography.Title>
    <Table<Schema['BankTransferEntry']> rowKey="entry_id" size="small" dataSource={state.data.entries ?? []} pagination={false} scroll={{ x: 750 }} locale={{ emptyText: '暂无流水' }} columns={[
      { title: '流水', dataIndex: 'entry_id' }, { title: '银行账户', dataIndex: 'account_label' }, { title: '日期', dataIndex: 'business_date' }, { title: '方向', dataIndex: 'direction', render: value => value === 'EXPENSE' ? '转出' : '转入' }, { title: '金额', dataIndex: 'amount', render: formatCashDisplay },
      { title: '操作', render: (_, row) => canManage && <Button onClick={() => { setTargetAccountId(undefined); setMarking(row); }}>标记在途</Button> },
    ]} />
    <Typography.Title level={5}>在途转账</Typography.Title>
    <Table<Schema['BankTransferIntentOut']> rowKey="id" size="small" dataSource={state.data.intents ?? []} pagination={false} scroll={{ x: 900 }} locale={{ emptyText: '暂无在途' }} columns={[
      { title: '流水', dataIndex: 'entry_id' }, { title: '银行账户', dataIndex: 'account_label' }, { title: '目标账户', dataIndex: 'target_account_label' }, { title: '日期', dataIndex: 'business_date' }, { title: '方向', dataIndex: 'direction', render: value => value === 'EXPENSE' ? '转出' : '转入' }, { title: '金额', dataIndex: 'amount', render: formatCashDisplay },
      { title: '状态', render: () => '在途' }, { title: '操作', render: (_, row) => canManage && row.status === 'ACTIVE' && <Button danger onClick={() => { setReason(''); setCancellingIntent(row); }}>撤销在途</Button> },
    ]} />
    <Typography.Title level={5}>待配对</Typography.Title><Table<Schema['BankTransferCandidate']> rowKey={row => `${row.outgoing_entry_id}:${row.incoming_entry_id}`} size="small" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} locale={{ emptyText: '暂无候选' }} columns={[{ title: '转出账户', dataIndex: 'outgoing_account_label' }, { title: '转出日期', dataIndex: 'outgoing_date' }, { title: '转入账户', dataIndex: 'incoming_account_label' }, { title: '转入日期', dataIndex: 'incoming_date' }, { title: '金额', dataIndex: 'amount', render: formatCashDisplay }, { title: '转出流水', dataIndex: 'outgoing_entry_id' }, { title: '转入流水', dataIndex: 'incoming_entry_id' }, { title: '操作', render: (_, row) => canManage && <Button onClick={() => setSelected(row)}>确认配对</Button> }]} />
    <Pagination current={page} pageSize={20} total={Math.max(state.data.count, state.data.entries_count ?? 0, state.data.intents_count ?? 0)} showSizeChanger={false} onChange={setPage} />
    <Typography.Title level={5}>配对记录</Typography.Title><Table<Schema['BankTransferOut']> rowKey="id" size="small" dataSource={state.data.transfers} locale={{ emptyText: '暂无记录' }} columns={[{ title: '编号', dataIndex: 'id' }, { title: '转出流水', dataIndex: 'outgoing_entry_id' }, { title: '转入流水', dataIndex: 'incoming_entry_id' }, { title: '状态', dataIndex: 'status', render: value => value === 'ACTIVE' ? '已配对' : '已撤销' }, { title: '操作', render: (_, row) => canManage && row.status === 'ACTIVE' && <Button danger onClick={() => { setReason(''); setCancelling(row); }}>撤销配对</Button> }]} />
    {selected && <Modal open title="确认配对" okText="确认" cancelText="取消" confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) setSelected(undefined); }} onOk={() => void mutation.run(() => bankingApi.transfer({ outgoing_entry_id: selected.outgoing_entry_id, incoming_entry_id: selected.incoming_entry_id, outgoing_version: selected.outgoing_version, incoming_version: selected.incoming_version, idempotency_key: key(JSON.stringify(selected)) }), changed)}><Typography.Text>#{selected.outgoing_entry_id} → #{selected.incoming_entry_id}</Typography.Text>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>}
    {cancelling && <Modal open title="撤销配对" okText="撤销" cancelText="取消" okButtonProps={{ disabled: !reason.trim(), danger: true }} confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) setCancelling(undefined); }} onOk={() => void mutation.run(() => bankingApi.cancelTransfer(cancelling.id, { version: cancelling.version, reason: reason.trim(), idempotency_key: key(`${cancelling.id}:${cancelling.version}:${reason.trim()}`) }), changed)}><Input.TextArea aria-label="撤销原因" value={reason} maxLength={1000} onChange={event => setReason(event.target.value)} />{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>}
    {marking && <Modal open title="标记在途" okText="确认" cancelText="取消" okButtonProps={{ disabled: targetAccountId == null }} confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) setMarking(undefined); }} onOk={() => void mutation.run(() => bankingApi.createTransferIntent({ entry_id: marking.entry_id, entry_version: marking.entry_version, target_account_id: targetAccountId!, idempotency_key: key(`intent:${marking.entry_id}:${marking.entry_version}:${targetAccountId}`) }), changed)}>
      <Typography.Paragraph>#{marking.entry_id} · {marking.account_label} · {formatCashDisplay(marking.amount)}</Typography.Paragraph>
      <Form layout="vertical"><Form.Item label="目标账户" required><BankAccountSelect aria-label="目标账户" value={targetAccountId} onChange={setTargetAccountId} excludeAccountId={marking.account_id} disabled={mutation.pending} /></Form.Item></Form>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
    </Modal>}
    {cancellingIntent && <Modal open title="撤销在途" okText="撤销" cancelText="取消" okButtonProps={{ disabled: !reason.trim(), danger: true }} confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) setCancellingIntent(undefined); }} onOk={() => void mutation.run(() => bankingApi.cancelTransferIntent(cancellingIntent.id, { version: cancellingIntent.version, reason: reason.trim(), idempotency_key: key(`cancel-intent:${cancellingIntent.id}:${cancellingIntent.version}:${reason.trim()}`) }), changed)}>
      <Input.TextArea aria-label="撤销原因" value={reason} maxLength={1000} onChange={event => setReason(event.target.value)} />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
    </Modal>}
  </>;
}
export function LegacyBankAttribution({ canManage, onChanged }: { canManage: boolean; onChanged: () => void }) {
  const [channel, setChannel] = useState<"UNASSIGNED" | "CASH" | "PLATFORM">("UNASSIGNED");
  const [classifying, setClassifying] = useState<CashEntry>();
  const [page, setPage] = useState(1);
  const state = useResource(useCallback(signal => cashApi.entries({ offset: (page - 1) * 20, limit: 20, unassigned: true, legacy_funds_kind: channel }, signal), [page, channel]), { refreshOnPermissionsChanged: true });
  const [entry, setEntry] = useState<CashEntry>();
  return <><Select aria-label="历史渠道" value={channel} onChange={value => { setChannel(value); setPage(1); }} options={[{ value: "UNASSIGNED", label: "待归属" }, { value: "CASH", label: "现金" }, { value: "PLATFORM", label: "支付平台" }]} />{state.error ? <ResourceState error={state.error} reload={state.reload} /> : <Table<CashEntry> rowKey="id" size="small" loading={state.loading} dataSource={state.data?.items ?? []} locale={{ emptyText: '暂无流水' }} pagination={{ current: page, pageSize: 20, total: state.data?.total, showSizeChanger: false, onChange: setPage }} columns={[{ title: '流水', dataIndex: 'id' }, { title: '日期', dataIndex: 'business_date' }, { title: '摘要', dataIndex: 'summary' }, { title: '收入', dataIndex: 'income', render: formatCashDisplay }, { title: '支出', dataIndex: 'expense', render: formatCashDisplay }, { title: '银行账户', dataIndex: 'account_label', render: value => value ?? '未归属' }, { title: '操作', render: (_, row) => canManage && !row.bank_account_id && !row.is_opening && <Space>{channel === "UNASSIGNED" && <Button onClick={() => setEntry(row)}>归属账户</Button>}<Button onClick={() => setClassifying(row)}>核对渠道</Button></Space> }]} />}{entry && <BankAttributionDialog entry={entry} onClose={() => setEntry(undefined)} onChanged={() => { setEntry(undefined); state.reload(); onChanged(); }} />}{classifying && <LegacyChannelDialog entry={classifying} onClose={() => setClassifying(undefined)} onChanged={() => { setClassifying(undefined); state.reload(); onChanged(); }} />}</>;
}
export function BankAttributionDialog({ entry, onClose, onChanged }: { entry: CashEntry; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<{ account_id: number; reason: string }>();
  const mutation = useMutation();
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  return <Modal open title="归属账户" okText="确认" cancelText="取消" confirmLoading={mutation.pending} onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) onClose(); }}><Form form={form} layout="vertical" disabled={mutation.pending} onFinish={values => void mutation.run(() => { const content = JSON.stringify(values); if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() }; return bankingApi.attribute(entry.id, { ...values, version: entry.version, idempotency_key: attempt.current.key }); }, onChanged)}><Form.Item name="account_id" label="银行账户" rules={[{ required: true }]}><BankAccountSelect disabled={mutation.pending} /></Form.Item><Form.Item name="reason" label="归属原因" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} rows={2} /></Form.Item></Form>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>;
}

function LegacyChannelDialog({ entry, onClose, onChanged }: { entry: CashEntry; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<Schema['LegacyCashChannelInput']>();
  const mutation = useMutation();
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  return <Modal open title="核对渠道" okText="确认" cancelText="取消" confirmLoading={mutation.pending} onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) onClose(); }}><Form form={form} layout="vertical" initialValues={{ kind: entry.legacy_funds_kind ?? 'UNASSIGNED' }} disabled={mutation.pending} onFinish={values => void mutation.run(() => { const content = JSON.stringify(values); if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() }; return bankingApi.classifyLegacy(entry.id, { ...values, version: entry.version, idempotency_key: attempt.current.key }); }, onChanged)}><Form.Item name="kind" label="资金渠道" rules={[{ required: true }]}><Select options={[{ value: 'UNASSIGNED', label: '待归属' }, { value: 'CASH', label: '现金' }, { value: 'PLATFORM', label: '支付平台' }]} /></Form.Item><Form.Item name="reason" label="核对依据" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} /></Form.Item></Form>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>;
}
