import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Descriptions, Form, Grid, Input, Modal, Select, Space, Switch, Table, Tabs, Typography } from 'antd';
import { PageHeader } from '@mmos/ui';
import { BalanceAction } from './BankBalanceAction';
import { CashRecords } from '../operations/CashRecords';
import { CashBalancePanel } from '../operations/CashBalancePanel';
import { canReadField } from '../../shared/finance/fieldAccess';
import { formatCashDisplay } from '../operations/cashDisplay';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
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
  const [tab, setTab] = useState('banks');
  const [bankId, setBankId] = useState<number>();
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState<string>();
  const [page, setPage] = useState(1);
  const accounts = useResource(useCallback(signal => bankingApi.accounts({ bank_id: bankId, search, status, offset: (page - 1) * 20, limit: 20 }, signal), [bankId, search, status, page]), { refreshOnPermissionsChanged: true });
  const banks = useResource(useCallback(signal => bankingApi.banks(signal), []), { refreshOnPermissionsChanged: true });
  const balances = useResource(useCallback(signal => bankingApi.balances({}, signal), []), { refreshOnPermissionsChanged: true });
  const [editor, setEditor] = useState<'bank' | 'account'>();
  const [selectedBank, setSelectedBank] = useState<Bank>();
  const [selectedAccount, setSelectedAccount] = useState<BankAccount>();
  const [action, setAction] = useState<'opening' | 'reconcile' | 'history'>();
  const [importing, setImporting] = useState(false);
  const [sourceBatchId, setSourceBatchId] = useState(() => {
    const id = Number(new URLSearchParams(window.location.search).get('batch'));
    return Number.isSafeInteger(id) && id > 0 ? id : undefined;
  });
  useEffect(() => { const clear = () => { setTab('banks'); setBankId(undefined); setEditor(undefined); setAction(undefined); setImporting(false); setSourceBatchId(undefined); }; window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); }, []);
  const changed = () => { accounts.reload(); banks.reload(); balances.reload(); window.dispatchEvent(new Event('cash-journal:changed')); };
  const rows = (accounts.data?.items ?? []).map(account => ({ ...account, ...balances.data?.items.find(row => row.id === account.id) }));
  const summaryAmount = (key: 'total_balance' | 'period_income' | 'period_expense') => {
    if (balances.loading) return '加载中';
    if (balances.error) return balances.error instanceof ApiError && balances.error.status === 403 ? '无权限' : balances.error instanceof ApiError && balances.error.status === 401 ? '请登录' : '加载失败';
    if (!balances.data) return '加载失败';
    if (!canReadField(balances.data.field_access, key)) return '无权限';
    return balances.data[key] == null ? '待完善' : formatCashDisplay(balances.data[key]);
  };

  return <section className="banking-page" aria-label="银行管理"><PageHeader title="银行管理" actions={<Space>{can('import_bank_statements') && <Button onClick={() => setImporting(true)}>导入流水</Button>}<Button onClick={changed}>刷新</Button></Space>} />
    <Space className="banking-status" wrap><Typography.Text strong>全部银行余额：{summaryAmount('total_balance')} CNY</Typography.Text>{(['period_income', 'period_expense'] as const).map(key => <Typography.Text key={key}>{key === 'period_income' ? '对外收入' : '对外支出'}：{summaryAmount(key)}</Typography.Text>)}</Space>
    {balances.error && <Alert type="error" title={balances.error instanceof ApiError && balances.error.status === 403 ? "无银行汇总查看权限" : balances.error instanceof ApiError && balances.error.status === 401 ? "登录已失效" : "银行汇总加载失败"} action={<Button onClick={balances.reload}>重试</Button>} />}
    <Tabs activeKey={tab} onChange={setTab} items={[
      { key: 'banks', label: '银行汇总', children: <>{can('manage_banks') && <Button className="banking-toolbar" type="primary" onClick={() => { setSelectedBank(undefined); setEditor('bank'); }}>新增银行</Button>}<Table<Schema['BankSummaryOut']> rowKey="id" dataSource={balances.data?.banks ?? []} loading={balances.loading} scroll={{ x: 1000 }} locale={{ emptyText: '暂无银行' }} columns={[
        { title: '银行名称', dataIndex: 'bank_name', render: (value, row) => <Button type="link" disabled={row.bank_id == null} onClick={() => { setBankId(row.bank_id!); setPage(1); setTab('accounts'); }}>{value ?? '无权限'}</Button> },
        { title: '账户数', dataIndex: 'account_count', render: value => value ?? '无权限' },
        ...(['period_opening', 'period_income', 'period_expense', 'period_closing'] as const).map((key, index) => ({ title: ['期初', '收入', '支出', '期末余额'][index], render: (_: unknown, row: Schema['BankSummaryOut']) => !canReadField(row.field_access, key) ? '无权限' : row[key] == null ? '待完善' : formatCashDisplay(row[key]) })),
        { title: '操作', render: (_, row) => can('manage_banks') && <Button disabled={!banks.data?.items.some(bank => bank.id === row.id)} onClick={() => { setSelectedBank(banks.data?.items.find(bank => bank.id === row.id)); setEditor('bank'); }}>编辑</Button> },
      ]} /></> },
      { key: 'accounts', label: '银行账户', children: <><Space wrap className="banking-toolbar">{bankId != null && <Button onClick={() => setBankId(undefined)}>全部账户</Button>}<Input.Search aria-label="搜索账户" allowClear onSearch={value => { setSearch(value); setPage(1); }} /><Select aria-label="账户状态" value={status} allowClear placeholder="全部状态" style={{ width: 140 }} options={Object.entries(accountStates).map(([value, label]) => ({ value, label }))} onChange={value => { setStatus(value); setPage(1); }} />{can('manage_bank_accounts') && <Button type="primary" onClick={() => { setSelectedAccount(undefined); setEditor('account'); }}>新增账户</Button>}</Space>
        {accounts.error ? <Alert type="error" title={accounts.error.message} action={<Button onClick={accounts.reload}>重试</Button>} /> : <Table<BankAccount> rowKey="id" size="small" loading={accounts.loading} dataSource={rows} scroll={{ x: 1400 }} locale={{ emptyText: '暂无账户' }} pagination={{ current: page, pageSize: 20, total: accounts.data?.count, showSizeChanger: false, onChange: setPage }} columns={[
          { title: '银行', dataIndex: 'bank_name' }, { title: '账户名称', dataIndex: 'name' }, { title: '开户名称', dataIndex: 'holder_name' }, { title: '账号', dataIndex: 'account_number', render: value => value ?? '无权限' }, { title: '状态', dataIndex: 'status', render: value => accountStates[value] ?? '无权限' },
          { title: '期初金额', render: (_, row) => bankAmount(row, 'opening_amount') }, { title: '账户余额', render: (_, row) => bankAmount(row, 'current_balance') },
          { title: '操作', fixed: screens.md ? 'right' : undefined, width: 360, render: (_, row) => <Space wrap>{row.can_manage && <Button size="small" onClick={() => { setSelectedAccount(row); setEditor('account'); }}>编辑</Button>}{row.can_open && <Button size="small" onClick={() => { setSelectedAccount(row); setAction('opening'); }}>确认期初</Button>}{row.can_reconcile && <Button size="small" onClick={() => { setSelectedAccount(row); setAction('reconcile'); }}>余额核对</Button>}<Button size="small" onClick={() => { setSelectedAccount(row); setAction('history'); }}>账户详情</Button></Space> },
        ]} />}{bankId != null && can('view_cash_journal') && <><Typography.Title level={5}>银行流水</Typography.Title><CashRecords query={{ bank_id: bankId }} canManage={false} onChanged={changed} /></>}</> },
      { key: 'imports', label: '导入批次', children: <BankImportHistory /> },
      { key: 'transfers', label: '内部转账', children: <BankTransfers canManage={can('manage_bank_transfers')} onChanged={changed} /> },
      { key: 'history', label: '旧总账', children: <CashBalancePanel enabled={capabilities.operations?.['annotation.view_cash_balance'] === true} /> },
      { key: 'legacy', label: '历史归属', children: <LegacyBankAttribution canManage={can('match_bank_statements')} onChanged={changed} /> },
    ].filter(item => (({ imports: can('import_bank_statements'), transfers: can('manage_bank_transfers'), legacy: can('view_cash_journal'), history: can('view_cash_balance') } as Record<string, boolean>)[item.key] ?? true))} />
    {editor === 'bank' && <BankEditor bank={selectedBank} onClose={() => setEditor(undefined)} onChanged={() => { setEditor(undefined); changed(); }} />}
    {editor === 'account' && <AccountEditor account={selectedAccount} banks={banks.data?.items ?? []} onClose={() => setEditor(undefined)} onChanged={() => { setEditor(undefined); changed(); }} />}
    {action && action !== 'history' && <BalanceAction kind={action} account={selectedAccount} onClose={() => setAction(undefined)} onChanged={() => { setAction(undefined); changed(); }} />}
    {action === 'history' && selectedAccount && <AccountHistory canJournal={can('view_cash_journal')} canImport={can('import_bank_statements')} account={selectedAccount} onClose={() => setAction(undefined)} />}
    {importing && <BankImportWizard onClose={() => setImporting(false)} onChanged={changed} />}
    {can('import_bank_statements') && sourceBatchId != null && <BankImportDetail id={sourceBatchId} onClose={() => setSourceBatchId(undefined)} onChanged={changed} />}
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
function AccountHistory({ account, canImport, canJournal, onClose }: { account: BankAccount; canImport: boolean; canJournal: boolean; onClose: () => void }) {
  const openings = useResource(useCallback(signal => bankingApi.openingHistory(account.id, signal), [account.id]), { refreshOnPermissionsChanged: true });
  const reconciliations = useResource(useCallback(signal => bankingApi.reconciliations(account.id, signal), [account.id]), { refreshOnPermissionsChanged: true });
  return <Modal open title="账户详情" width={1000} onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}><Descriptions size="small" items={[{ key: 'name', label: '账户名称', children: account.name }, { key: 'bank', label: '银行', children: account.bank_name }, { key: 'number', label: '账号', children: account.account_number ?? '无权限' }, { key: 'branch', label: '开户支行', children: account.branch_name ?? '无权限' }]} /><Tabs items={[...(canJournal ? [{ key: 'cash', label: '账户流水', children: <CashRecords query={{ bank_account_id: account.id }} canManage={false} onChanged={() => undefined} /> }] : []), ...(canImport ? [{ key: 'imports', label: '导入记录', children: <BankImportHistory accountId={account.id} /> }] : []), { key: 'opening', label: '期初记录', children: openings.error ? <ResourceState error={openings.error} reload={openings.reload} /> : <Table rowKey="id" size="small" loading={openings.loading} dataSource={openings.data?.items ?? []} locale={{ emptyText: '暂无记录' }} columns={[{ title: '版本', dataIndex: 'version' }, { title: '期初日期', dataIndex: 'opening_date' }, { title: '期初金额', dataIndex: 'opening_amount', render: formatCashDisplay }, { title: '原因', dataIndex: 'reason' }, { title: '依据', dataIndex: 'evidence_reference' }, { title: '记录时间', dataIndex: 'created_at' }]} /> }, { key: 'reconciliation', label: '核对记录', children: reconciliations.error ? <ResourceState error={reconciliations.error} reload={reconciliations.reload} /> : <Table rowKey="id" size="small" loading={reconciliations.loading} dataSource={reconciliations.data?.items ?? []} locale={{ emptyText: '暂无记录' }} columns={[{ title: '截止日期', dataIndex: 'as_of_date' }, { title: '银行余额', dataIndex: 'actual_balance', render: formatCashDisplay }, { title: '账面余额', dataIndex: 'system_balance', render: formatCashDisplay }, { title: '差额', dataIndex: 'difference', render: formatCashDisplay }, { title: '状态', dataIndex: 'is_stale', render: value => value ? '已失效' : '有效' }, { title: '依据', dataIndex: 'evidence_reference' }, { title: '原因', dataIndex: 'reason' }]} /> }]} /></Modal>;
}
