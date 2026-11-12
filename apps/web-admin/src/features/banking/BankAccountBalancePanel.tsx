import { useCallback } from 'react';
import { Alert, Button, Table, Tag, Typography } from 'antd';
import { canReadField } from '../../shared/finance/fieldAccess';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { formatCashDisplay } from '../operations/cashDisplay';
import { useCashResource } from '../operations/useCashResource';
import { bankingApi, type BankAccount } from './api';

export function BankAccountBalancePanel({ dateFrom, dateTo, canDrill = false, navigate }: { dateFrom?: string; dateTo?: string; canDrill?: boolean; navigate: (path: string) => void }) {
  const state = useCashResource(useCallback(signal => bankingApi.balances({ date_from: dateFrom, date_to: dateTo }, signal), [dateFrom, dateTo]), `${dateFrom ?? ''}:${dateTo ?? ''}`);
  const data = state.data;
  if (!data && !state.error) return null;
  if (data && !data.account_mode_active) return null;
  const amount = (row: BankAccount, key: 'period_opening' | 'period_income' | 'period_expense' | 'period_closing' | 'actual_balance' | 'difference') => canReadField(row.field_access, key) ? row[key] == null ? row.readiness === 'OPENING_UNCONFIRMED' ? '期初未确认' : '待核对' : formatCashDisplay(row[key]) : '无权限';
  return <section aria-label="银行账户余额" className="erp-table-region banking-account-balances"><Typography.Title level={5}>银行账户余额</Typography.Title>{state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}<Table<BankAccount> size="small" rowKey="id" dataSource={data?.items ?? []} loading={state.loading} locale={{ emptyText: '暂无账户' }} pagination={false} scroll={{ x: 1400 }} columns={[
    { title: '银行', dataIndex: 'bank_name' }, { title: '账户名称', dataIndex: 'name', render: (value: string | null, row) => canDrill ? <Button type="link" onClick={() => { const query = new URLSearchParams({ bank_account_id: String(row.id), ...(dateFrom ? { from: dateFrom } : {}), ...(dateTo ? { to: dateTo } : {}) }); navigate(`/workbench/cash?${query}`); }}>{value ?? '无权限'}</Button> : value ?? '无权限' },
    { title: '期初余额', render: (_, row) => amount(row, 'period_opening') }, { title: '本期流入', render: (_, row) => amount(row, 'period_income') }, { title: '本期流出', render: (_, row) => amount(row, 'period_expense') }, { title: '账户余额', render: (_, row) => amount(row, 'period_closing') }, { title: '核对截止', dataIndex: 'as_of_date', render: (value, row) => canReadField(row.field_access, 'as_of_date') ? value ?? '未核对' : '无权限' }, { title: '银行余额', render: (_, row) => amount(row, 'actual_balance') }, { title: '核对差额', render: (_, row) => amount(row, 'difference') },
    { title: '核对时间', dataIndex: 'latest_reconciled_at', render: (value: string | null, row) => <>{canReadField(row.field_access, 'as_of_date') ? value ? formatDateTime(value) : '未核对' : '无权限'}{row.is_stale && <Tag color="orange">已失效</Tag>}</> },
  ]} /></section>;
}
