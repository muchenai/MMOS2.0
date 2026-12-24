import { BalanceAction } from './BankBalanceAction';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Descriptions, Form, Grid, Input, Modal, Select, Space, Steps, Table, Tag, Tooltip, Typography } from 'antd';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { FileUploadButton } from '../../shared/components/FileUploadButton';
import { formatDate } from '../../shared/presentation/dateTime';
import { canReadField } from '../../shared/finance/fieldAccess';
import { formatCashDisplay } from '../operations/cashDisplay';
import { CashDetail } from '../operations/CashRecords';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { BankAccountSelect } from './BankAccountField';
import { BALANCE_HINTS } from './balanceHints';
import { bankingApi, type BankBatch } from './api';
import './banking.css';

type Decision = Schema['BankImportConfirm']['decisions'][number];
type ImportRow = BankBatch['rows'][number];
const states: Record<string, string> = { PREVIEW: '待入账', CONFIRMED: '已入账', CANCELLED: '已撤销', READY: '可入账', ERROR: '错误', CONFLICT: '冲突', DUPLICATE: '重复', SUSPECT: '疑似重复', POSTED: '已入账', MATCHED: '已匹配', SKIPPED: '已跳过' };
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const previewState = (batch: BankBatch) => batch.status === 'PREVIEW';
export function BankImportWizard({ onClose, onConfirmed, canViewBankAccounts }: { onClose: () => void; onConfirmed: () => void; canViewBankAccounts: boolean }) {
  const [inputStep, setInputStep] = useState<0 | 1>(0);
  const [accountId, setAccountId] = useState<number>();
  const [file, setFile] = useState<File>();
  const [fileError, setFileError] = useState('');
  const [batch, setBatch] = useState<BankBatch>();
  const step = batch ? (previewState(batch) ? 2 : 3) : inputStep;
  const mutation = useMutation();
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const resetUpload = () => { setFile(undefined); setFileError(''); attempt.current = undefined; mutation.reset(); };
  useEffect(() => { const close = () => onClose(); window.addEventListener(PERMISSIONS_CHANGED_EVENT, close); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close); }, [onClose]);
  return <Modal open title="导入流水" width={1200} footer={null} onCancel={() => { if (!mutation.pending) onClose(); }} mask={{ closable: false }} styles={{ body: { maxHeight: '76vh', overflowY: 'auto' } }}>
    <Steps className="banking-import-steps" current={step} items={['选择账户', '上传文件', '预览流水', '完成入账'].map(title => ({ title }))} />
    {step >= 2 && canViewBankAccounts && <Typography.Paragraph type="secondary">本次导入可在“银行账户 → 账户详情 → 导入记录”中查看和继续处理。</Typography.Paragraph>}
    {step === 0 && <><Form layout="vertical"><Form.Item label="银行账户" required><BankAccountSelect value={accountId} onChange={value => { setAccountId(value); resetUpload(); }} /></Form.Item></Form><Button type="primary" disabled={!accountId} onClick={() => setInputStep(1)}>下一步</Button></>}
    {step === 1 && <><Form layout="vertical"><Form.Item label="流水文件" required><FileUploadButton
      ariaLabel="流水文件"
      accept=".xlsx"
      disabled={mutation.pending}
      fileName={file?.name}
      placeholder="支持 .xlsx 格式，大小不超过 10MB"
      onClear={resetUpload}
      onFileChange={(picked, event) => {
        mutation.reset();
        attempt.current = undefined;
        if (!picked) { setFile(undefined); setFileError(''); return; }
        if (!picked.name.toLowerCase().endsWith('.xlsx')) { setFile(undefined); setFileError('仅支持上传 .xlsx 格式的银行流水文件'); event.target.value = ''; return; }
        if (picked.size <= 0) { setFile(undefined); setFileError('上传文件为空，请重新选择有效的 .xlsx 文件'); event.target.value = ''; return; }
        if (picked.size > MAX_UPLOAD_BYTES) { setFile(undefined); setFileError('文件大小不能超过 10MB'); event.target.value = ''; return; }
        setFile(picked);
        setFileError('');
      }}
    /></Form.Item></Form>{(fileError || mutation.error) && <Alert type="error" showIcon title={fileError || mutation.error?.message} style={{ marginBottom: 12 }} />}<Space><Button disabled={mutation.pending} onClick={() => { resetUpload(); setInputStep(0); }}>上一步</Button><Button type="primary" disabled={!file || !accountId || Boolean(fileError)} loading={mutation.pending} onClick={() => void mutation.run(async () => {
      if (!file || !accountId) throw new Error('请选择账户和文件');
      const content = `${accountId}:${file.name}:${file.size}:${file.lastModified}`;
      if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
      return bankingApi.preview({ file, account_id: accountId, idempotency_key: attempt.current.key });
    }, setBatch)}>预览</Button></Space></>}
    {step === 2 && batch && <BankBatchReview key={`${batch.id}:${batch.version}`} batch={batch} onChanged={result => {
      if (result.status === 'CANCELLED') {
        resetUpload();
        setBatch(undefined);
        return;
      }
      setBatch(result);
      if (result.status === 'CONFIRMED') onConfirmed();
    }} />}
    {step === 3 && batch && <><Alert type={batch.status === 'CONFIRMED' ? 'success' : 'info'} title={states[batch.status] ?? batch.status} /><BatchFacts batch={batch} /><Space><Button type="primary" onClick={onClose}>完成</Button></Space></>}
  </Modal>;
}
function BatchFacts({ batch }: { batch: BankBatch }) {
  return <><Descriptions className="banking-import-facts" size="small" items={[{ key: 'file', label: '原文件', children: batch.original_name ?? '无权限' }, { key: 'bank', label: '银行', children: batch.bank_name ?? '无权限' }, { key: 'format', label: '格式', children: batch.format }, { key: 'count', label: '来源条数', children: batch.source_count }, { key: 'income', label: '收入', children: canReadField(batch.field_access, 'income') ? formatCashDisplay(batch.income) : '无权限' }, { key: 'expense', label: '支出', children: canReadField(batch.field_access, 'expense') ? formatCashDisplay(batch.expense) : '无权限' }]} />{(batch.warnings ?? []).map((warning, index) => <Alert key={index} type="warning" title={warning} showIcon style={{ marginBottom: 8 }} />)}</>;
}
function needsReason(row: ImportRow, decision?: Decision): boolean { return decision?.action === 'SKIP' || decision?.action === 'POST' && row.status === 'SUSPECT'; }
const hasDifference = (row: ImportRow) => row.system_balance != null && row.balance_difference != null && row.balance_difference !== '0.00';

export function BankBatchReview({ batch: source, onChanged, showCancellation = false, onDenied }: {
  batch: BankBatch; onChanged: (batch: BankBatch) => void; showCancellation?: boolean; onDenied?: (error: Error) => void;
}) {
  const screens = Grid.useBreakpoint();
  const [decisions, setDecisions] = useState<Record<number, Decision>>({});
  const [review, setReview] = useState<{ source: BankBatch; result: BankBatch }>();
  const [acknowledged, setAcknowledged] = useState<BankBatch>();
  const batch = review?.source === source ? review.result : source;
  const differences = batch.rows.filter(row => hasDifference(row) && decisions[row.id]?.action !== 'SKIP');
  const requiresCheck = differences.length > 0 && acknowledged !== batch;
  const resetReview = () => { setReview(undefined); setAcknowledged(undefined); };
  const [entryId, setEntryId] = useState<number>();
  const [cancel, setCancel] = useState(false);
  const [reason, setReason] = useState('');
  const mutation = useMutation(onDenied);
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const [opening, setOpening] = useState(false);
  const account = useResource(useCallback(signal => opening ? bankingApi.account(batch.account_id, signal) : Promise.resolve(null), [opening, batch.account_id]));
  const [modal, modalContext] = Modal.useModal();
  const [oneClickTried, setOneClickTried] = useState(false);
  const preview = previewState(batch) && batch.capabilities.can_confirm;
  const canCancel = batch.capabilities.can_cancel && batch.status !== 'CANCELLED'
    && (showCancellation || (previewState(batch) && !batch.capabilities.can_confirm));
  const blocked = (row: ImportRow) => ['ERROR', 'CONFLICT', 'DUPLICATE'].includes(row.status);
  const decided = (row: ImportRow, decision?: Decision) => !!decision && (!blocked(row) || decision.action === 'SKIP') && (decision.action !== 'MATCH' || decision.entry_id != null && row.candidate_entry_ids.includes(decision.entry_id)) && (!needsReason(row, decision) || !!decision.reason?.trim());
  const complete = (map: Record<number, Decision>) => batch.rows.length > 0 && batch.rows.every(row => decided(row, map[row.id]));
  const valid = complete(decisions);
  const remaining = batch.rows.filter(row => !decided(row, decisions[row.id]));
  const update = (row: ImportRow, change: Partial<Decision>) => setDecisions(current => ({ ...current, [row.id]: { ...current[row.id], row_id: row.id, ...change } }));
  const submit = (map: Record<number, Decision>, reviewOnly = false) => mutation.run(async () => {
    if (!complete(map)) throw new Error('请逐行确认处理方式');
    if (!reviewOnly && requiresCheck) throw new Error('请核对余额差异');
    const selected = batch.rows.map(row => {
      const decision = map[row.id];
      return {
        row_id: row.id, action: decision.action,
        ...(decision.action === 'MATCH' ? { entry_id: decision.entry_id } : {}),
        ...(!reviewOnly && acknowledged === batch && decision.action !== 'SKIP' && hasDifference(row) ? { confirmed_system_balance: row.system_balance } : {}),
        reason: needsReason(row, decision) ? decision.reason?.trim() ?? '' : '',
      };
    });
    if (reviewOnly) return bankingApi.confirm(batch.id, { version: batch.version, decisions: selected, review_only: true, idempotency_key: createIdempotencyKey() });
    const content = JSON.stringify({ version: batch.version, decisions: selected });
    if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
    return bankingApi.confirm(batch.id, { version: batch.version, decisions: selected, idempotency_key: attempt.current.key });
  }, result => {
    if (reviewOnly) {
      setAcknowledged(undefined);
      setReview({ source, result });
    } else onChanged(result);
  });
  // One click posts every ready row and skips exact duplicates, keeping manual choices.
  // Suspect, error and conflict rows still need a person, so it submits only when none are left.
  const oneClick = () => {
    const next: Record<number, Decision> = { ...decisions, ...Object.fromEntries(batch.rows.filter(row => !decisions[row.id] && (row.status === 'READY' || row.status === 'DUPLICATE')).map(row => [row.id, row.status === 'READY' ? { row_id: row.id, action: 'POST' as const, reason: '' } : { row_id: row.id, action: 'SKIP' as const, reason: '重复流水' }])) };
    setDecisions(next);
    setOneClickTried(true);
    if (!complete(next)) return;
    const count = (action: Decision['action']) => batch.rows.filter(row => next[row.id].action === action).length;
    modal.confirm({ title: '一键入账', content: `将入账 ${count('POST')} 条、匹配已有 ${count('MATCH')} 条、跳过 ${count('SKIP')} 条，确认后写入日记账。`, okText: '确认入账', cancelText: '取消', onOk: () => submit(next) });
  };
  return <>{modalContext}
    {canCancel && <Button danger disabled={mutation.pending} onClick={() => { mutation.reset(); setReason(''); setCancel(true); }}>撤销批次</Button>}
    {cancel && <Modal open title="撤销批次" okText="撤销" cancelText="取消" okButtonProps={{ disabled: !reason.trim(), danger: true }} confirmLoading={mutation.pending}
      onCancel={() => { if (!mutation.pending) { mutation.reset(); setCancel(false); } }}
      onOk={() => void mutation.run(async () => {
        const content = JSON.stringify({ version: batch.version, reason: reason.trim() });
        if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
        return bankingApi.cancelBatch(batch.id, { version: batch.version, reason: reason.trim(), idempotency_key: attempt.current.key });
      }, result => { setCancel(false); onChanged(result); })}>
      <Input.TextArea aria-label="撤销原因" rows={3} maxLength={1000} value={reason} onChange={event => setReason(event.target.value)} />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
    </Modal>}
    <BatchFacts batch={batch} />{preview && batch.opening_confirmed === false && <Alert type="warning" title="期初未确认" action={batch.can_open && <Tooltip title={BALANCE_HINTS.opening}><Button onClick={() => setOpening(true)}>确认期初</Button></Tooltip>} />}{opening && account.data && <BalanceAction kind="opening" account={account.data} onClose={() => setOpening(false)} onChanged={() => { setOpening(false); void bankingApi.batch(batch.id).then(onChanged); }} />}{opening && account.error && <ResourceState error={account.error} reload={account.reload} />}{preview && <Space style={{ marginBottom: 12 }}>{batch.capabilities.can_post && <Button type="primary" disabled={mutation.pending || batch.opening_confirmed === false || batch.rows.length === 0 || requiresCheck} onClick={oneClick}>一键入账</Button>}<Button disabled={mutation.pending} onClick={() => setDecisions(current => ({ ...current, ...Object.fromEntries(batch.rows.filter(row => row.status === 'DUPLICATE' && !current[row.id]).map(row => [row.id, { row_id: row.id, action: 'SKIP' as const, reason: '重复流水' }])) }))}>跳过重复</Button></Space>}{preview && oneClickTried && remaining.length > 0 && <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={`还有 ${remaining.length} 行需逐行处理：第 ${remaining.map(row => row.row_number).join('、')} 行`} description="疑似重复、错误或冲突的行需要人工核对；其余行已按一键入账预选，处理完后点“确认入账”。" />}<Table<ImportRow> sticky className="banking-import-rows" rowKey="id" size="small" dataSource={batch.rows} scroll={{ x: 1900 }} pagination={{ pageSize: 20, showSizeChanger: false }} locale={{ emptyText: '暂无流水' }} columns={[
    { title: '行号', dataIndex: 'row_number', width: 60 }, { title: '交易时间', dataIndex: 'transaction_at', width: 170, render: (value, row) => row.has_time === false ? formatDate(value) : value }, { title: '对方名称', dataIndex: 'counterparty_name' }, { title: '对方账号', dataIndex: 'counterparty_account' }, { title: '摘要', dataIndex: 'summary', width: 180 }, { title: '收入', dataIndex: 'income', render: formatCashDisplay }, { title: '支出', dataIndex: 'expense', render: formatCashDisplay }, { title: '银行余额', dataIndex: 'bank_balance', render: formatCashDisplay }, { title: '系统余额', dataIndex: 'system_balance', render: formatCashDisplay }, { title: '余额差异', dataIndex: 'balance_difference', render: (value, row) => value == null ? (canReadField(batch.field_access, 'balance_difference') ? '未核对' : '—') : hasDifference(row) ? <Tag color="warning">{formatCashDisplay(value)}</Tag> : formatCashDisplay(value) }, { title: '银行凭证', dataIndex: 'bank_reference' }, { title: '状态', dataIndex: 'status', render: value => <Tag>{states[value] ?? value}</Tag> }, { title: '校验结果', dataIndex: 'message' },
    ...(preview ? [{ title: '处理', fixed: screens.md ? 'right' as const : undefined, width: 340, render: (_: unknown, row: ImportRow) => { const decision = decisions[row.id]; return <Space orientation="vertical" style={{ width: '100%' }}><Select aria-label={`第${row.row_number}行处理`} value={decision?.action} disabled={mutation.pending} style={{ width: '100%' }} onChange={(action: Decision['action']) => { resetReview(); setDecisions(current => ({ ...current, [row.id]: { row_id: row.id, action, reason: '' } })); }} options={[
      ...(!blocked(row) && batch.capabilities.can_post ? [{ value: 'POST', label: '入账' }] : []),
      ...(!blocked(row) && batch.capabilities.can_match && row.candidate_entry_ids.length ? [{ value: 'MATCH', label: '匹配已有' }] : []),
      { value: 'SKIP', label: '跳过' },
    ]} />{decision?.action === 'MATCH' && <Space><Select aria-label={`第${row.row_number}行匹配`} value={decision.entry_id} disabled={mutation.pending} onChange={entry_id => { resetReview(); update(row, { entry_id }); }} options={row.candidate_entry_ids.map(id => ({ value: id, label: `#${id}` }))} /><Button disabled={!decision.entry_id} onClick={() => setEntryId(decision.entry_id ?? undefined)}>查看流水</Button></Space>}{needsReason(row, decision) && <Input aria-label={`第${row.row_number}行原因`} value={decision?.reason ?? ''} maxLength={1000} disabled={mutation.pending} onChange={event => update(row, { reason: event.target.value })} />}</Space>; } }] : [{ title: '日记账', render: (_: unknown, row: ImportRow) => row.entry_id ? <Button type="link" onClick={() => setEntryId(row.entry_id ?? undefined)}>#{row.entry_id}</Button> : '—' }]),
  ]} />
    {mutation.error && !cancel && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 12 }} />}
    {preview && <Space wrap>
      <Button disabled={!valid || mutation.pending || batch.opening_confirmed === false} onClick={() => void submit(decisions, true)}>核对余额</Button>
      {differences.length > 0 && <Checkbox disabled={mutation.pending} checked={acknowledged === batch} onChange={event => setAcknowledged(event.target.checked ? batch : undefined)}>已核对余额差异</Checkbox>}
      <Button type="primary" disabled={!valid || requiresCheck || batch.opening_confirmed === false} loading={mutation.pending} onClick={() => void submit(decisions)}>确认入账</Button>
    </Space>}
    {entryId != null && <CashDetail entryId={entryId} canManage={false} readOnly currentBatchId={batch.id} onClose={() => setEntryId(undefined)} onChanged={() => undefined} />}
  </>;
}
/** One account's import batches, shown under 账户详情 → 导入记录. */
export function BankImportHistory({ accountId, onChanged }: { accountId: number; onChanged: () => void }) {
  const [page, setPage] = useState(1);
  const [id, setId] = useState<number>();
  const state = useResource(useCallback(signal => bankingApi.batches({ account_id: accountId, offset: (page - 1) * 20, limit: 20 }, signal), [page, accountId]), { refreshOnPermissionsChanged: true });
  return <>{state.error ? <ResourceState error={state.error} reload={state.reload} /> : <Table<BankBatch> rowKey="id" dataSource={state.data?.items ?? []} loading={state.loading} locale={{ emptyText: '暂无导入记录' }} pagination={{ current: page, pageSize: 20, total: state.data?.count, onChange: setPage, showSizeChanger: false }} columns={[{ title: '批次', dataIndex: 'id' }, { title: '原文件', dataIndex: 'original_name' }, { title: '来源条数', dataIndex: 'source_count', align: 'right' }, { title: '状态', dataIndex: 'status', render: value => states[value] ?? value }, { title: '操作', width: 90, render: (_, row) => <Button onClick={() => setId(row.id)}>查看</Button> }]} />}
    {id != null && <BankImportDetail id={id} onClose={() => setId(undefined)} onChanged={() => { state.reload(); onChanged(); }} />}</>;
}
export function BankImportDetail({ id, onClose, onChanged }: { id: number; onClose: () => void; onChanged: () => void }) {
  const state = useResource(useCallback(signal => bankingApi.batch(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const changed = () => { state.reload(); onChanged(); window.dispatchEvent(new Event('cash-journal:changed')); };
  const batch = state.data;
  return <Modal open title={`导入批次 #${id}`} width={1240} footer={<Button disabled={mutation.pending} onClick={onClose}>关闭</Button>} onCancel={() => { if (!mutation.pending) onClose(); }} styles={{ body: { maxHeight: '76vh', overflowY: 'auto' } }}>
    {batch ? <><Space>{batch.capabilities.can_download && <Button loading={mutation.pending} onClick={() => void mutation.run(() => bankingApi.source(id), blob => { const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = batch.original_name || 'statement.xlsx'; link.click(); URL.revokeObjectURL(url); })}>下载原件</Button>}</Space><BankBatchReview key={`${batch.id}:${batch.version}`} batch={batch} onChanged={changed} showCancellation onDenied={state.deny} /></> : <ResourceState error={state.error} reload={state.reload} />}{mutation.error && <Alert type="error" title={mutation.error.message} />}
  </Modal>;
}
