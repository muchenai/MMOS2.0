import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Descriptions, Drawer, Form, Grid, Input, Modal, Pagination, Select, Space, Switch, Table, Tabs, Tag, Tooltip, Typography } from 'antd';
import { ledgerSlot } from '../../shared/finance/ledgerSlot';
import { ScrollListNotices, SlottedScrollList } from '../../shared/finance/scrollListSlots';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { updateFinanceQuery } from '../../shared/navigation/financeNavigation';
import { useClampPage, usePersistedState } from '../../shared/navigation/usePersistedState';
import { BalanceAction } from './BankBalanceAction';
import { BALANCE_HINTS } from './balanceHints';
import { CashRecords } from '../operations/CashRecords';
import { canReadField } from '../../shared/finance/fieldAccess';
import { formatCashDisplay } from '../operations/cashDisplay';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { bankingApi, type Bank, type BankAccount } from './api';
import { BankImportDetail, BankImportHistory } from './BankImports';
import './banking.css';

const accountStates: Record<string, string> = { ACTIVE: '启用', DISABLED: '停用', CLOSED: '已关闭' };
type BankingViewState = {
  tab: string;
  bankId: number | undefined;
  search: string;
  status: string | undefined;
  page: number;
};
const initialBankingState: BankingViewState = {
  tab: 'banks',
  bankId: undefined,
  search: '',
  status: undefined,
  page: 1,
};
function normalizeBankingState(raw: unknown, fallback: BankingViewState): BankingViewState {
  if (!raw || typeof raw !== 'object') return fallback;
  const obj = raw as Record<string, unknown>;
  return {
    tab: obj.tab === 'banks' || obj.tab === 'accounts' ? obj.tab : fallback.tab,
    bankId: typeof obj.bankId === 'number' && Number.isSafeInteger(obj.bankId) && obj.bankId > 0 ? obj.bankId : undefined,
    search: typeof obj.search === 'string' ? obj.search : fallback.search,
    status: typeof obj.status === 'string' && Object.hasOwn(accountStates, obj.status) ? obj.status : undefined,
    page: typeof obj.page === 'number' && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}
function bankAmount(account: BankAccount, key: 'current_balance' | 'opening_amount' | 'period_opening' | 'period_income' | 'period_expense' | 'period_closing'): string {
  if (!canReadField(account.field_access, key)) return '无权限';
  return account[key] == null ? account.readiness === 'OPENING_UNCONFIRMED' || !account.opening_date ? '期初未确认' : '—' : formatCashDisplay(account[key]);
}
export default function BankingPage({ capabilities }: { capabilities: Capabilities }) {
  const screens = Grid.useBreakpoint();
  const [flowsOpen, setFlowsOpen] = useState(false);
  const can = (action: string) => capabilities.operations?.[`annotation.${action}`] === true;
  const [view, setView, resetView] = usePersistedState<BankingViewState>('finance.banking', initialBankingState, {
    normalize: normalizeBankingState,
  });
  const { tab, bankId, search, status, page } = view;
  const accounts = useResource(useCallback(signal => bankingApi.accounts({ bank_id: bankId, search, status, offset: (page - 1) * 20, limit: 20 }, signal), [bankId, search, status, page]), { refreshOnPermissionsChanged: true });
  const clampPage = useCallback((nextPage: number) => setView(prev => ({ ...prev, page: nextPage })), [setView]);
  useClampPage(accounts.data?.count, page, 20, clampPage, tab === 'accounts');
  const banks = useResource(useCallback(signal => bankingApi.banks(signal), []), { refreshOnPermissionsChanged: true });
  const balances = useResource(useCallback(signal => bankingApi.balances({}, signal), []), { refreshOnPermissionsChanged: true });
  const [editor, setEditor] = useState<'bank' | 'account'>();
  const [selectedBank, setSelectedBank] = useState<Bank>();
  const [selectedAccount, setSelectedAccount] = useState<BankAccount>();
  const [action, setAction] = useState<'opening' | 'reconcile' | 'history'>();
  const [sourceBatchId, setSourceBatchId] = useState(() => {
    const id = Number(new URLSearchParams(window.location.search).get('batch'));
    return Number.isSafeInteger(id) && id > 0 ? id : undefined;
  });
  useEffect(() => {
    const clear = () => {
      resetView();
      setFlowsOpen(false);
      setEditor(undefined);
      setAction(undefined);
      setSourceBatchId(undefined);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, [resetView]);
  const reloadAccounts = () => { accounts.reload(); banks.reload(); balances.reload(); };
  const changed = () => { reloadAccounts(); window.dispatchEvent(new Event('cash-journal:changed')); };
  const rows = (accounts.data?.items ?? []).map(account => ({ ...account, ...balances.data?.items.find(row => row.id === account.id) }));
  const summaryAmount = (key: 'total_balance' | 'period_income' | 'period_expense') => {
    if (balances.loading) return '加载中';
    if (balances.error) return balances.error instanceof ApiError && balances.error.status === 403 ? '无权限' : balances.error instanceof ApiError && balances.error.status === 401 ? '请登录' : '加载失败';
    if (!balances.data) return '加载失败';
    if (!canReadField(balances.data.field_access, key)) return '无权限';
    return balances.data[key] == null ? '待完善' : formatCashDisplay(balances.data[key]);
  };

  // Import batches are reviewed per account (账户详情 → 导入记录), so the page has no batch tab.
  const tabs = [{ key: 'banks', label: '银行汇总' }, { key: 'accounts', label: '银行账户' }];
  const balanceSummary = <Space className="banking-status" size={16} wrap aria-label="银行余额汇总"><Typography.Text strong>全部银行余额：{summaryAmount('total_balance')} 元</Typography.Text>{(['period_income', 'period_expense'] as const).map(key => <Typography.Text key={key} type="secondary">{key === 'period_income' ? '收入' : '支出'}：{summaryAmount(key)}</Typography.Text>)}</Space>;
  const balanceError = balances.error && <Alert key="balances" type="error" title={balances.error instanceof ApiError && balances.error.status === 403 ? "无银行汇总查看权限" : balances.error instanceof ApiError && balances.error.status === 401 ? "登录已失效" : "银行汇总加载失败"} action={<Button onClick={balances.reload}>重试</Button>} />;
  const bankFlows = bankId != null && can('view_cash_journal');
  const hasAccountFilters = bankId != null || Boolean(search) || Boolean(status);
  const filters = <div role="search" aria-label="银行账户筛选" className="commercial-toolbar banking-toolbar">
    {tab === 'accounts' && <>
      {bankId != null && <Button onClick={() => setView(prev => ({ ...prev, bankId: undefined, page: 1 }))}>全部账户</Button>}
      <ControlledSearchInput aria-label="搜索账户" placeholder="账户名称、开户名称或账号" value={search} onSearch={value => setView(prev => ({ ...prev, search: value, page: 1 }))} />
      <Select aria-label="账户状态" value={status} allowClear placeholder="全部状态" style={{ width: 140 }} options={Object.entries(accountStates).map(([value, label]) => ({ value, label }))} onChange={value => setView(prev => ({ ...prev, status: value, page: 1 }))} />
      {hasAccountFilters && <Button onClick={() => setView(prev => ({ ...prev, bankId: undefined, search: '', status: undefined, page: 1 }))}>清除条件</Button>}
      {bankFlows && <Button onClick={() => setFlowsOpen(true)}>查看该银行流水</Button>}
      {can('manage_bank_accounts') && <Button type="primary" onClick={() => { setSelectedAccount(undefined); setEditor('account'); }}>新增账户</Button>}
    </>}
    {balanceSummary}
  </div>;
  const bankRows = balances.data?.banks ?? [];
  const banksById = new Map(banks.data?.items.map(bank => [bank.id, bank]));
  return <>
    <SlottedScrollList title="银行账户" showTitle={false} activeKey={tab} onTabChange={nextTab => setView(prev => ({ ...prev, tab: nextTab }))} tabs={tabs}
      actions={<Space>
        {can('manage_banks') && <Button onClick={() => { setSelectedBank(undefined); setEditor('bank'); }}>新增银行</Button>}
        <Button onClick={changed}>刷新</Button>
      </Space>}
      filters={filters}
      render={slots => <>
        <ScrollListNotices>{balanceError}{tab === 'accounts' && accounts.error && <Alert key="accounts" type="error" title={accounts.error.message} action={<Button onClick={accounts.reload}>重试</Button>} />}</ScrollListNotices>
        {tab === 'banks' && <>
          <Table<Schema['BankSummaryOut']> rowKey="id" dataSource={bankRows} loading={balances.loading} scroll={{ x: 1000 }} locale={{ emptyText: '暂无银行' }} pagination={false} columns={[
            { title: '银行名称', dataIndex: 'bank_name', render: (value, row) => <>
              <Button type="link" disabled={row.bank_id == null} onClick={() => setView(prev => ({ ...prev, bankId: row.bank_id!, page: 1, tab: 'accounts' }))}>{value ?? '无权限'}</Button>
              {banksById.get(row.id)?.is_active === false && <Tag>已停用</Tag>}
            </> },
            { title: '账户数', dataIndex: 'account_count', align: 'right', render: value => value ?? '无权限' },
            ...(['period_opening', 'period_income', 'period_expense', 'period_closing'] as const).map((key, index) => ({ title: ['期初', '收入', '支出', '期末余额'][index], align: 'right' as const, render: (_: unknown, row: Schema['BankSummaryOut']) => !canReadField(row.field_access, key) ? '无权限' : row[key] == null ? '待完善' : formatCashDisplay(row[key]) })),
            { title: '操作', width: 100, render: (_, row) => can('manage_banks') && <Button disabled={!banksById.has(row.id)} onClick={() => { setSelectedBank(banksById.get(row.id)); setEditor('bank'); }}>编辑</Button> },
          ]} />
          {balances.data && ledgerSlot(slots.pager, <span className="erp-scroll-list-total">共 {bankRows.length} 条</span>)}
        </>}
        {tab === 'accounts' && !accounts.error && <>
          <Table<BankAccount> rowKey="id" size="small" loading={accounts.loading} dataSource={rows} scroll={{ x: 1740 }} locale={{ emptyText: '暂无账户' }} pagination={false} columns={[
            { title: '银行', dataIndex: 'bank_name', width: 210 },
            { title: '账户名称', dataIndex: 'name', width: 160 },
            { title: '公司主体', dataIndex: 'company_name', width: 190, render: (value, row) => row.field_access?.holder_name?.read === 'full' ? value ?? '未绑定' : '无权限' },
            { title: '开户名称', dataIndex: 'holder_name', width: 220 },
            { title: '账号', dataIndex: 'account_number', width: 180, render: value => value ?? '无权限' },
            { title: '状态', dataIndex: 'status', width: 76, render: value => accountStates[value] ?? '无权限' },
            { title: '期初余额', align: 'right', width: 184, className: 'banking-balance', render: (_, row) => bankAmount(row, 'opening_amount') },
            { title: '账户余额', align: 'right', width: 184, className: 'banking-balance', render: (_, row) => bankAmount(row, 'current_balance') },
            { title: '操作', fixed: screens.md ? 'right' : undefined, width: 336, render: (_, row) => <Space wrap>{row.can_manage && <Button size="small" onClick={() => { setSelectedAccount(row); setEditor('account'); }}>编辑</Button>}{row.can_open && <Tooltip title={BALANCE_HINTS.opening}><Button size="small" onClick={() => { setSelectedAccount(row); setAction('opening'); }}>确认期初</Button></Tooltip>}{row.can_reconcile && <Tooltip title={BALANCE_HINTS.reconcile}><Button size="small" onClick={() => { setSelectedAccount(row); setAction('reconcile'); }}>余额核对</Button></Tooltip>}<Button size="small" onClick={() => { setSelectedAccount(row); setAction('history'); }}>账户详情</Button></Space> },
          ]} />
          {accounts.data && ledgerSlot(slots.pager, <>
            <Pagination size="small" current={page} pageSize={20} total={accounts.data.count} showSizeChanger={false} onChange={nextPage => setView(prev => ({ ...prev, page: nextPage }))} />
            <span className="erp-scroll-list-total">共 {accounts.data.count} 条</span>
          </>)}
        </>}
      </>} />
    {bankFlows && <Drawer open={flowsOpen} title={`银行流水 · ${balances.data?.banks.find(row => row.bank_id === bankId)?.bank_name ?? banks.data?.items.find(bank => bank.id === bankId)?.name ?? ''}`} size="large" onClose={() => setFlowsOpen(false)} destroyOnHidden>
      <CashRecords query={{ bank_id: bankId }} canManage={false} readOnly onChanged={changed} />
    </Drawer>}
    {editor === 'bank' && <BankEditor bank={selectedBank} onClose={() => setEditor(undefined)} onChanged={() => { setEditor(undefined); changed(); }} />}
    {editor === 'account' && <AccountEditor companies={accounts.data?.company_options ?? []} account={selectedAccount} banks={banks.data?.items ?? []} onClose={() => setEditor(undefined)} onChanged={() => { setEditor(undefined); changed(); }} />}
    {action && action !== 'history' && <BalanceAction kind={action} account={selectedAccount} onClose={() => setAction(undefined)} onChanged={() => { setAction(undefined); changed(); }} />}
    {action === 'history' && selectedAccount && <AccountHistory canJournal={can('view_cash_journal')} canImport={can('import_bank_statements')} account={selectedAccount} onChanged={reloadAccounts} onClose={() => setAction(undefined)} />}
    {can('import_bank_statements') && sourceBatchId != null && <BankImportDetail id={sourceBatchId} onClose={() => { setSourceBatchId(undefined); updateFinanceQuery({ batch: undefined }); }} onChanged={reloadAccounts} />}
  </>;
}
function BankEditor({ bank, onClose, onChanged }: { bank?: Bank; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<Schema['BankInput']>();
  const mutation = useMutation();
  return <Modal open title={bank ? '编辑银行' : '新增银行'} okText="保存" cancelText="取消" confirmLoading={mutation.pending} onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) onClose(); }}><Form form={form} layout="vertical" initialValues={bank ?? { is_active: true }} disabled={mutation.pending} onFinish={values => void mutation.run(() => bank ? bankingApi.patchBank(bank.id, { ...values, version: bank.version }) : bankingApi.createBank(values), onChanged)}><Form.Item label="银行名称" name="name" rules={[{ required: true, whitespace: true }]}><Input placeholder="请输入银行名称" maxLength={200} /></Form.Item><Form.Item name="is_active" label="启用" valuePropName="checked"><Switch /></Form.Item></Form>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>;
}
function AccountEditor({ account, banks, companies, onClose, onChanged }: { account?: BankAccount; banks: Bank[]; companies: Schema['BankCompanyOption'][]; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<Schema['BankAccountInput'] & { status?: 'ACTIVE' | 'DISABLED' | 'CLOSED' }>();
  const mutation = useMutation();
  return <Modal open title={account ? '编辑账户' : '新增账户'} width={680} okText="保存" cancelText="取消" confirmLoading={mutation.pending} onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) onClose(); }}><Form form={form} layout="vertical" initialValues={account ?? { currency: 'CNY', branch_name: '' }} disabled={mutation.pending} onFinish={values => void mutation.run(() => {
    const cleaned = {
      ...values,
      name: values.name.trim(),
      holder_name: values.holder_name.trim(),
      branch_name: values.branch_name?.trim() ?? '',
      account_number: values.account_number.trim(),
    };
    return account ? bankingApi.patchAccount(account.id, { ...cleaned, version: account.version }) : bankingApi.createAccount(cleaned);
  }, onChanged)}>
    {account?.company_id ? <Form.Item label="公司主体">{account.company_name}</Form.Item> : companies.length > 0 && <Form.Item name="company_id" label="公司主体" rules={[{ required: !account, message: '请选择公司主体' }]}><Select placeholder="请选择公司主体" allowClear showSearch optionFilterProp="label" options={companies.map(company => ({ value: company.id, label: company.name }))} /></Form.Item>}
    <Form.Item name="bank_id" label="银行机构" rules={[{ required: true }]}><Select placeholder="请选择银行机构" options={banks.filter(bank => bank.is_active || bank.id === account?.bank_id).map(bank => ({ value: bank.id, label: bank.name }))} /></Form.Item>
    <Form.Item name="name" label="账户名称" rules={[{ required: true, whitespace: true }]}><Input placeholder="请输入账户名称" maxLength={200} /></Form.Item><Form.Item name="holder_name" label="开户名称" rules={[{ required: true, whitespace: true }]}><Input placeholder="请输入开户名称" maxLength={200} /></Form.Item><Form.Item name="branch_name" label="开户支行"><Input placeholder="请输入开户支行" maxLength={300} /></Form.Item><Form.Item name="account_number" label="银行账号" validateFirst rules={[{ required: true, whitespace: true, message: '请填写银行账号' }, { validator: (_, value) => { const text = value == null ? '' : String(value).trim(); if (!text) return Promise.resolve(); return /^[0-9A-Za-z-]{4,64}$/.test(text) ? Promise.resolve() : Promise.reject(new Error('银行账号仅支持 4–64 位字母、数字或连字符')); } }]}><Input placeholder="请输入银行账号" maxLength={64} inputMode="text" /></Form.Item><Form.Item name="currency" label="币种"><Select options={[{ value: 'CNY', label: 'CNY' }]} disabled /></Form.Item>{account && <Form.Item name="status" label="账户状态"><Select options={Object.entries(accountStates).map(([value, label]) => ({ value, label }))} /></Form.Item>}
  </Form>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>;
}
function AccountHistory({ account, canImport, canJournal, onClose, onChanged }: { account: BankAccount; onChanged: () => void; canImport: boolean; canJournal: boolean; onClose: () => void }) {
  const openings = useResource(useCallback(signal => bankingApi.openingHistory(account.id, signal), [account.id]), { refreshOnPermissionsChanged: true });
  const reconciliations = useResource(useCallback(signal => bankingApi.reconciliations(account.id, signal), [account.id]), { refreshOnPermissionsChanged: true });
  return <Modal open title="账户详情" width={1000} onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}><Descriptions size="small" items={[{ key: 'name', label: '账户名称', children: account.name }, { key: 'bank', label: '银行', children: account.bank_name }, { key: 'company', label: '公司主体', children: account.field_access?.holder_name?.read === 'full' ? account.company_name ?? '未绑定' : '无权限' }, { key: 'number', label: '账号', children: account.account_number ?? '无权限' }, { key: 'branch', label: '开户支行', children: account.branch_name ?? '无权限' }]} /><Tabs items={[...(canJournal ? [{ key: 'cash', label: '账户流水', children: <CashRecords query={{ bank_account_id: account.id }} canManage={false} readOnly onChanged={() => undefined} /> }] : []), ...(canImport ? [{ key: 'imports', label: '导入记录', children: <BankImportHistory accountId={account.id} onChanged={onChanged} /> }] : []), { key: 'opening', label: '期初记录', children: openings.error ? <ResourceState error={openings.error} reload={openings.reload} /> : <Table rowKey="id" size="small" loading={openings.loading} dataSource={openings.data?.items ?? []} locale={{ emptyText: '暂无记录' }} columns={[{ title: '期初日期', dataIndex: 'opening_date' }, { title: '期初余额', dataIndex: 'opening_amount', render: formatCashDisplay }, { title: '原因', dataIndex: 'reason' }, { title: '依据', dataIndex: 'evidence_reference' }, { title: '记录时间', dataIndex: 'created_at', render: formatDateTime }]} /> }, { key: 'reconciliation', label: '核对记录', children: reconciliations.error ? <ResourceState error={reconciliations.error} reload={reconciliations.reload} /> : <Table rowKey="id" size="small" loading={reconciliations.loading} dataSource={reconciliations.data?.items ?? []} locale={{ emptyText: '暂无记录' }} columns={[{ title: '截止日期', dataIndex: 'as_of_date' }, { title: '银行余额', dataIndex: 'actual_balance', render: formatCashDisplay }, { title: '账面余额', dataIndex: 'system_balance', render: formatCashDisplay }, { title: '差额', dataIndex: 'difference', render: formatCashDisplay }, { title: '状态', dataIndex: 'is_stale', render: value => value ? '已失效' : '有效' }, { title: '依据', dataIndex: 'evidence_reference' }, { title: '原因', dataIndex: 'reason' }]} /> }]} /></Modal>;
}
