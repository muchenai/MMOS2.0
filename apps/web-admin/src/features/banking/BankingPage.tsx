import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Form, Grid, Input, Modal, Select, Space, Switch, Table, Tabs, Tag, Typography } from 'antd';
import { DateInput, PageHeader } from '@mmos/ui';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { canReadField } from '../../shared/finance/fieldAccess';
import { formatCashDisplay } from '../operations/cashDisplay';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import type { Capabilities, Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { bankingApi, type Bank, type BankAccount } from './api';
import { BankImportDetail, BankImportHistory, BankImportWizard } from './BankImports';
import { BankTransfers, LegacyBankAttribution } from './BankTransfers';
import './banking.css';

const accountStates: Record<string, string> = { ACTIVE: '启用', DISABLED: '停用', CLOSED: '已关闭' };
function bankAmount(account: BankAccount, key: 'current_balance' | 'opening_amount' | 'period_opening' | 'period_income' | 'period_expense' | 'period_closing'): string {
  if (!canReadField(account.field_access, key)) return '无权限';
  return account[key] == null ? account.readiness === 'OPENING_UNCONFIRMED' || !account.opening_date ? '期初未确认' : '待核对' : formatCashDisplay(account[key]);
}
export default function BankingPage({ capabilities }: { capabilities: Capabilities }) {
  const screens = Grid.useBreakpoint();
  const can = (action: string) => capabilities.operations?.[`annotation.${action}`] === true;
  const [tab, setTab] = useState('accounts');
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState<string>();
  const [page, setPage] = useState(1);
  const accounts = useResource(useCallback(signal => bankingApi.accounts({ search, status, offset: (page - 1) * 20, limit: 20 }, signal), [search, status, page]), { refreshOnPermissionsChanged: true });
  const banks = useResource(useCallback(signal => bankingApi.banks(signal), []), { refreshOnPermissionsChanged: true });
  const balances = useResource(useCallback(signal => bankingApi.balances({}, signal), []), { refreshOnPermissionsChanged: true });
  const [editor, setEditor] = useState<'bank' | 'account'>();
  const [selectedBank, setSelectedBank] = useState<Bank>();
  const [selectedAccount, setSelectedAccount] = useState<BankAccount>();
  const [action, setAction] = useState<'opening' | 'reconcile' | 'history' | 'activate'>();
  const [importing, setImporting] = useState(false);
  const [sourceBatchId, setSourceBatchId] = useState(() => {
    const id = Number(new URLSearchParams(window.location.search).get('batch'));
    return Number.isSafeInteger(id) && id > 0 ? id : undefined;
  });
  useEffect(() => { const clear = () => { setEditor(undefined); setAction(undefined); setImporting(false); setSourceBatchId(undefined); }; window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); }, []);
  const changed = () => { accounts.reload(); banks.reload(); balances.reload(); window.dispatchEvent(new Event('cash-journal:changed')); };
  const rows = (accounts.data?.items ?? []).map(account => ({ ...account, ...balances.data?.items.find(row => row.id === account.id) }));
  const mode = accounts.data?.account_mode_active ?? balances.data?.account_mode_active;
  return <section className="banking-page" aria-label="银行管理"><PageHeader title="银行管理" actions={<Space>{can('import_bank_statements') && <Button onClick={() => setImporting(true)}>导入流水</Button>}{balances.data?.can_activate && !mode && <Button type="primary" onClick={() => setAction('activate')}>启用账户</Button>}<Button onClick={changed}>刷新</Button></Space>} />
    <Space className="banking-status" wrap><Tag color={mode ? 'blue' : undefined}>{mode === undefined ? '读取中' : mode ? '账户模式' : '总账模式'}</Tag>{mode && balances.data?.opening_date && <Typography.Text>启用日期：{balances.data.opening_date}</Typography.Text>}{mode && balances.data?.total_balance != null && canReadField(balances.data.field_access, 'total_balance') && <Typography.Text strong>公司总余额：{formatCashDisplay(balances.data.total_balance)} CNY</Typography.Text>}</Space>
    <Tabs activeKey={tab} onChange={setTab} items={[
      { key: 'accounts', label: '银行账户', children: <><Space wrap className="banking-toolbar"><Input.Search aria-label="搜索账户" allowClear onSearch={value => { setSearch(value); setPage(1); }} /><Select aria-label="账户状态" value={status} allowClear placeholder="全部状态" style={{ width: 140 }} options={Object.entries(accountStates).map(([value, label]) => ({ value, label }))} onChange={value => { setStatus(value); setPage(1); }} />{can('manage_bank_accounts') && <Button type="primary" onClick={() => { setSelectedAccount(undefined); setEditor('account'); }}>新增账户</Button>}</Space>
        {accounts.error ? <Alert type="error" title={accounts.error.message} action={<Button onClick={accounts.reload}>重试</Button>} /> : <Table<BankAccount> rowKey="id" size="small" loading={accounts.loading} dataSource={rows} scroll={{ x: 1400 }} locale={{ emptyText: '暂无账户' }} pagination={{ current: page, pageSize: 20, total: accounts.data?.count, showSizeChanger: false, onChange: setPage }} columns={[
          { title: '银行', dataIndex: 'bank_name' }, { title: '账户名称', dataIndex: 'name' }, { title: '开户名称', dataIndex: 'holder_name' }, { title: '账号', dataIndex: 'account_number', render: value => value ?? '无权限' }, { title: '状态', dataIndex: 'status', render: value => accountStates[value] ?? '无权限' },
          { title: '期初金额', render: (_, row) => bankAmount(row, 'opening_amount') }, { title: '账户余额', render: (_, row) => bankAmount(row, 'current_balance') },
          { title: '操作', fixed: screens.md ? 'right' : undefined, width: 360, render: (_, row) => <Space wrap>{row.can_manage && <Button size="small" onClick={() => { setSelectedAccount(row); setEditor('account'); }}>编辑</Button>}{row.can_open && <Button size="small" onClick={() => { setSelectedAccount(row); setAction('opening'); }}>确认期初</Button>}{row.can_reconcile && <Button size="small" onClick={() => { setSelectedAccount(row); setAction('reconcile'); }}>余额核对</Button>}<Button size="small" onClick={() => { setSelectedAccount(row); setAction('history'); }}>查看记录</Button></Space> },
        ]} />}</> },
      { key: 'banks', label: '银行机构', children: <>{can('manage_banks') && <Button className="banking-toolbar" type="primary" onClick={() => { setSelectedBank(undefined); setEditor('bank'); }}>新增银行</Button>}{banks.error ? <ResourceState error={banks.error} reload={banks.reload} /> : <Table<Bank> rowKey="id" dataSource={banks.data?.items ?? []} loading={banks.loading} locale={{ emptyText: '暂无银行' }} columns={[{ title: '银行名称', dataIndex: 'name' }, { title: '状态', dataIndex: 'is_active', render: value => value == null ? '无权限' : value ? '启用' : '停用' }, { title: '操作', render: (_, row) => can('manage_banks') && <Button onClick={() => { setSelectedBank(row); setEditor('bank'); }}>编辑</Button> }]} />}</> },
      { key: 'imports', label: '导入批次', children: <BankImportHistory /> },
      { key: 'transfers', label: '内部转账', children: <BankTransfers canManage={can('manage_bank_transfers')} onChanged={changed} /> },
      { key: 'legacy', label: '历史归属', children: <LegacyBankAttribution canManage={can('match_bank_statements')} onChanged={changed} /> },
    ]} />
    {editor === 'bank' && <BankEditor bank={selectedBank} onClose={() => setEditor(undefined)} onChanged={() => { setEditor(undefined); changed(); }} />}
    {editor === 'account' && <AccountEditor account={selectedAccount} banks={banks.data?.items ?? []} onClose={() => setEditor(undefined)} onChanged={() => { setEditor(undefined); changed(); }} />}
    {action && action !== 'history' && <BalanceAction kind={action} account={selectedAccount} version={balances.data?.version ?? 0} onClose={() => setAction(undefined)} onChanged={() => { setAction(undefined); changed(); }} />}
    {action === 'history' && selectedAccount && <AccountHistory account={selectedAccount} onClose={() => setAction(undefined)} />}
    {importing && <BankImportWizard onClose={() => setImporting(false)} onChanged={changed} />}
    {sourceBatchId != null && <BankImportDetail id={sourceBatchId} onClose={() => setSourceBatchId(undefined)} onChanged={changed} />}
  </section>;
}
function BankEditor({ bank, onClose, onChanged }: { bank?: Bank; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<Schema['BankInput']>();
  const mutation = useMutation();
  return <Modal open title={bank ? '编辑银行' : '新增银行'} okText="保存" cancelText="取消" confirmLoading={mutation.pending} onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) onClose(); }}><Form form={form} layout="vertical" initialValues={bank ?? { is_active: true }} disabled={mutation.pending} onFinish={values => void mutation.run(() => bank ? bankingApi.patchBank(bank.id, { ...values, version: bank.version }) : bankingApi.createBank(values), onChanged)}><Form.Item label="银行名称" name="name" rules={[{ required: true, whitespace: true }]}><Input maxLength={200} /></Form.Item><Form.Item name="is_active" label="启用" valuePropName="checked"><Switch /></Form.Item></Form>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>;
}
function AccountEditor({ account, banks, onClose, onChanged }: { account?: BankAccount; banks: Bank[]; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<Schema['BankAccountInput'] & { status?: 'ACTIVE' | 'DISABLED' | 'CLOSED' }>();
  const mutation = useMutation();
  return <Modal open title={account ? '编辑账户' : '新增账户'} width={680} okText="保存" cancelText="取消" confirmLoading={mutation.pending} onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) onClose(); }}><Form form={form} layout="vertical" initialValues={account ?? { currency: 'CNY', branch_name: '' }} disabled={mutation.pending} onFinish={values => void mutation.run(() => account ? bankingApi.patchAccount(account.id, { ...values, version: account.version }) : bankingApi.createAccount(values), onChanged)}>
    <Form.Item name="bank_id" label="银行机构" rules={[{ required: true }]}><Select options={banks.filter(bank => bank.is_active || bank.id === account?.bank_id).map(bank => ({ value: bank.id, label: bank.name }))} /></Form.Item>
    <Form.Item name="name" label="账户名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={200} /></Form.Item><Form.Item name="holder_name" label="开户名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={200} /></Form.Item><Form.Item name="branch_name" label="开户支行"><Input maxLength={300} /></Form.Item><Form.Item name="account_number" label="银行账号" rules={[{ required: true, whitespace: true }]}><Input maxLength={100} inputMode="text" /></Form.Item><Form.Item name="currency" label="币种"><Select options={[{ value: 'CNY', label: 'CNY' }]} disabled /></Form.Item>{account && <Form.Item name="status" label="账户状态"><Select options={Object.entries(accountStates).map(([value, label]) => ({ value, label }))} /></Form.Item>}
  </Form>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>;
}
function BalanceAction({ kind, account, version, onClose, onChanged }: { kind: 'opening' | 'reconcile' | 'activate'; account?: BankAccount; version: number; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<{ opening_date: string; opening_amount: string; as_of_date: string; actual_balance: string; reason: string; evidence_reference: string }>();
  const mutation = useMutation();
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const title = kind === 'opening' ? '确认期初' : kind === 'activate' ? '启用账户模式' : '余额核对';
  return <Modal open title={title} okText="确认" cancelText="取消" confirmLoading={mutation.pending} onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) onClose(); }}><Form form={form} layout="vertical" disabled={mutation.pending} initialValues={kind === 'opening' ? { opening_date: account?.opening_date, opening_amount: account?.opening_amount } : {}} onFinish={values => void mutation.run(async () => {
    const draft = { ...values, version: kind === 'activate' ? version : account!.version };
    const content = JSON.stringify(draft); if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
    const body = { ...draft, idempotency_key: attempt.current.key };
    return kind === 'activate' ? bankingApi.activate(body) : kind === 'opening' ? bankingApi.opening(account!.id, body) : bankingApi.reconcile(account!.id, body);
  }, onChanged)}>
    <Form.Item name={kind === 'reconcile' ? 'as_of_date' : 'opening_date'} label={kind === 'activate' ? '启用日期' : kind === 'opening' ? '期初日期' : '截止日期'} rules={[{ required: true }]}><DateInput /></Form.Item>
    {kind !== 'activate' && <Form.Item name={kind === 'opening' ? 'opening_amount' : 'actual_balance'} label={kind === 'opening' ? '期初金额' : '银行余额'} rules={[{ required: true }, { pattern: /^-?\d{1,16}(?:\.\d{1,2})?$/, message: '请输入金额，最多两位小数' }]}><Input inputMode="decimal" /></Form.Item>}
    <Form.Item name="evidence_reference" label={kind === 'activate' ? '启用依据' : '凭证依据'} rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} rows={2} /></Form.Item><Form.Item name="reason" label="处理原因" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} rows={2} /></Form.Item>
  </Form>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>;
}
function AccountHistory({ account, onClose }: { account: BankAccount; onClose: () => void }) {
  const openings = useResource(useCallback(signal => bankingApi.openingHistory(account.id, signal), [account.id]), { refreshOnPermissionsChanged: true });
  const reconciliations = useResource(useCallback(signal => bankingApi.reconciliations(account.id, signal), [account.id]), { refreshOnPermissionsChanged: true });
  return <Modal open title="账户记录" width={1000} onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}><Descriptions size="small" items={[{ key: 'name', label: '账户名称', children: account.name }, { key: 'bank', label: '银行', children: account.bank_name }, { key: 'number', label: '账号', children: account.account_number ?? '无权限' }, { key: 'branch', label: '开户支行', children: account.branch_name ?? '无权限' }]} /><Tabs items={[{ key: 'opening', label: '期初记录', children: openings.error ? <ResourceState error={openings.error} reload={openings.reload} /> : <Table rowKey="id" size="small" loading={openings.loading} dataSource={openings.data?.items ?? []} locale={{ emptyText: '暂无记录' }} columns={[{ title: '版本', dataIndex: 'version' }, { title: '期初日期', dataIndex: 'opening_date' }, { title: '期初金额', dataIndex: 'opening_amount', render: formatCashDisplay }, { title: '原因', dataIndex: 'reason' }, { title: '依据', dataIndex: 'evidence_reference' }, { title: '记录时间', dataIndex: 'created_at' }]} /> }, { key: 'reconciliation', label: '核对记录', children: reconciliations.error ? <ResourceState error={reconciliations.error} reload={reconciliations.reload} /> : <Table rowKey="id" size="small" loading={reconciliations.loading} dataSource={reconciliations.data?.items ?? []} locale={{ emptyText: '暂无记录' }} columns={[{ title: '截止日期', dataIndex: 'as_of_date' }, { title: '银行余额', dataIndex: 'actual_balance', render: formatCashDisplay }, { title: '账面余额', dataIndex: 'system_balance', render: formatCashDisplay }, { title: '差额', dataIndex: 'difference', render: formatCashDisplay }, { title: '状态', dataIndex: 'is_stale', render: value => value ? '已失效' : '有效' }, { title: '依据', dataIndex: 'evidence_reference' }, { title: '原因', dataIndex: 'reason' }]} /> }]} /></Modal>;
}
