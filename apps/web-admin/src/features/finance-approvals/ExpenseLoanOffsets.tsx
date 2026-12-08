import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Input, Modal, Space, Table, Typography } from 'antd';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ApiError } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { cashCents, cashInputCents, cashMoney } from '../operations/cashMoney';
import { expenseLoanOffsetApi } from './offsetApi';

type Summary = Awaited<ReturnType<typeof expenseLoanOffsetApi.detail>>;

function OffsetForm({ summary, close, changed, deny }: { summary: Summary; close: () => void; changed: () => void; deny: (error: Error) => void }) {
  const [page, setPage] = useState(1);
  const candidates = useResource(useCallback((signal: AbortSignal) => expenseLoanOffsetApi.candidates(summary.expense_id, (page - 1) * 20, signal), [summary.expense_id, page]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (candidates.error instanceof ApiError && [401, 403, 404].includes(candidates.error.status)) deny(candidates.error);
  }, [candidates.error, deny]);
  const [values, setValues] = useState<Record<string, { amount: string; cap: string }>>({});
  const attempts = useRef(new Map<string, string>());
  const requestKey = (payload: unknown) => {
    const fingerprint = JSON.stringify(payload);
    const key = attempts.current.get(fingerprint) ?? createIdempotencyKey();
    attempts.current.set(fingerprint, key);
    return key;
  };
  const mutation = useMutation(deny);
  const parsedEntries = Object.entries(values).flatMap(([loan_allocation_id, value]) => {
    const trimmed = value.amount.trim();
    if (!trimmed) return [];
    const amountCents = cashInputCents(trimmed);
    if (amountCents === 0n) return [];
    return [{ loan_allocation_id, amountCents, capCents: cashCents(value.cap) ?? 0n }];
  });
  const hasInvalidInput = parsedEntries.some(item => item.amountCents === null);
  const selected = parsedEntries.filter((item): item is { loan_allocation_id: string; amountCents: bigint; capCents: bigint } => item.amountCents !== null && item.amountCents > 0n);
  const exceedsRowCap = selected.some(item => item.amountCents > item.capCents);
  const total = selected.reduce((sum, item) => sum + item.amountCents, 0n);
  const available = cashCents(summary.unsettled_amount ?? '') ?? 0n;
  const overflow = total > available ? total - available : 0n;
  const exceedsTotal = overflow > 0n;
  const valid = summary.unsettled_amount !== null && !hasInvalidInput && selected.length > 0 && !exceedsRowCap && !exceedsTotal;
  const validationMessage = hasInvalidInput
    ? '金额须为正数，不支持前导零，最多 12 位整数和 2 位小数'
    : exceedsRowCap
      ? '单笔借款抵扣金额不能超过其未结清金额'
      : exceedsTotal
        ? `本次抵扣合计已超出待结算金额 ${cashMoney(overflow)} 元，请调减抵扣金额`
        : '金额须为正数且不超额度（两位小数）';
  return <Modal open title="抵扣借款" width={900} onCancel={() => { if (!mutation.pending) close(); }} footer={<Space><Button disabled={mutation.pending} onClick={close}>取消</Button><Button type="primary" loading={mutation.pending} disabled={!valid || !candidates.data} onClick={() => {
    const lines = selected.map(item => ({ loan_allocation_id: item.loan_allocation_id, amount: cashMoney(item.amountCents) }));
    void mutation.run(() => expenseLoanOffsetApi.create(summary.expense_id, { idempotency_key: requestKey(lines), lines }), changed);
  }}>确认抵扣</Button></Space>}>
    <Descriptions items={[
      { key: 'remaining', label: '待结算', children: `${summary.unsettled_amount ?? "—"} 元` },
      { key: 'total', label: '本次抵扣', children: `${cashMoney(total)} 元` },
      { key: 'after', label: '剩余应付', children: exceedsTotal ? <Typography.Text type="danger">0.00 元（已超出 {cashMoney(overflow)} 元）</Typography.Text> : `${cashMoney(available - total)} 元` },
    ]} />
    {!candidates.data ? <ResourceState error={candidates.error} reload={candidates.reload} /> : <Table rowKey="loan_allocation_id" dataSource={candidates.data.items} scroll={{ x: 780 }} locale={{ emptyText: '暂无可抵借款' }} pagination={{ current: page, total: candidates.data.total, pageSize: 20, showSizeChanger: false, onChange: setPage }} columns={[
      { title: '借款', dataIndex: 'label' }, { title: '已放款', dataIndex: 'disbursed_amount' }, { title: '已还款', dataIndex: 'repaid_amount' }, { title: '已抵扣', dataIndex: 'offset_amount' }, { title: '未结清', dataIndex: 'outstanding_amount' },
      { title: '本次抵扣', render: (_, row) => <Input aria-label={`${row.label}抵扣金额`} inputMode="decimal" value={values[row.loan_allocation_id]?.amount ?? ''} disabled={mutation.pending} onChange={event => setValues(current => ({ ...current, [row.loan_allocation_id]: { amount: event.target.value, cap: row.outstanding_amount } }))} /> },
    ]} />}
    {(hasInvalidInput || selected.length > 0) && !valid && <Alert type="error" title={validationMessage} />}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
  </Modal>;
}

function ReverseForm({ expenseId, offsetId, close, changed, deny }: { expenseId: number; offsetId: number; close: () => void; changed: () => void; deny: (error: Error) => void }) {
  const [reason, setReason] = useState('');
  const attempts = useRef(new Map<string, string>());
  const requestKey = (payload: unknown) => {
    const fingerprint = JSON.stringify(payload);
    const key = attempts.current.get(fingerprint) ?? createIdempotencyKey();
    attempts.current.set(fingerprint, key);
    return key;
  };
  const mutation = useMutation(deny);
  return <Modal open title="撤销抵扣" onCancel={() => { if (!mutation.pending) close(); }} footer={<Space><Button disabled={mutation.pending} onClick={close}>取消</Button><Button danger type="primary" disabled={!reason.trim()} loading={mutation.pending} onClick={() => { void mutation.run(() => expenseLoanOffsetApi.reverse(expenseId, offsetId, { idempotency_key: requestKey(reason.trim()), reason: reason.trim() }), changed); }}>确认撤销</Button></Space>}>
    <Input.TextArea aria-label="撤销原因" value={reason} maxLength={500} disabled={mutation.pending} onChange={event => setReason(event.target.value)} />
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
  </Modal>;
}

export function ExpenseLoanOffsets({ expenseId, onChanged, deny }: { expenseId: number; onChanged: () => void; deny: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => expenseLoanOffsetApi.detail(expenseId, signal), [expenseId]), { refreshOnPermissionsChanged: true });
  const [creating, setCreating] = useState(false);
  const [reversing, setReversing] = useState<number>();
  const denied = (error: Error) => { setCreating(false); setReversing(undefined); state.deny(error); deny(error); };
  const changed = () => { setCreating(false); setReversing(undefined); state.reload(); onChanged(); };
  const summary = state.data;
  return <section aria-label="借款抵扣"><Typography.Title level={4}>借款抵扣</Typography.Title>
    {!summary ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" style={{ width: '100%' }}>
      <Descriptions items={[{ key: 'paid', label: '实际付款', children: `${summary.paid_amount} ${summary.currency}` }, { key: 'offset', label: '已抵扣', children: `${summary.offset_amount} ${summary.currency}` }, { key: 'remaining', label: '待结算', children: `${summary.unsettled_amount ?? "—"} ${summary.currency}` }]} />
      {summary.can_create && <Button onClick={() => setCreating(true)}>抵扣借款</Button>}
      {summary.blocked_reason && <Alert type="warning" title={summary.blocked_reason} />}
      <Table rowKey="id" dataSource={summary.items} pagination={false} scroll={{ x: 700 }} locale={{ emptyText: '暂无抵扣记录' }} columns={[
        { title: '借款', dataIndex: 'loan_approval_id' }, { title: '抵扣金额', dataIndex: 'amount' }, { title: '抵扣时间', dataIndex: 'created_at', render: formatDateTime },
        { title: '状态', render: (_, row) => row.reversed_at ? '已撤销' : '有效' }, { title: '撤销时间', dataIndex: 'reversed_at', render: formatDateTime }, { title: '撤销原因', dataIndex: 'reversal_reason' },
        { title: '操作', render: (_, row) => summary.can_reverse && !row.reversed_at ? <Button onClick={() => setReversing(row.id)}>撤销</Button> : '—' },
      ]} />
      {creating && summary.can_create && <OffsetForm summary={summary} close={() => setCreating(false)} changed={changed} deny={denied} />}
      {reversing && summary.can_reverse && <ReverseForm expenseId={expenseId} offsetId={reversing} close={() => setReversing(undefined)} changed={changed} deny={denied} />}
    </Space>}
  </section>;
}
