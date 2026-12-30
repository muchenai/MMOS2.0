import { useCallback, useId } from 'react';
import { Alert, Button, Form, Select, Tag, Typography } from 'antd';
import { useResource } from '../projects/useResource';
import { ACCOUNT_STATUS_TEXT, accountOptionLabel, accountShortLabel, maskAccountNumber } from './accountLabels';
import { bankingApi, type BankAccount } from './api';

function AccountOption({ account }: { account: BankAccount }) {
  const status = ACCOUNT_STATUS_TEXT[account.status ?? ''];
  const detail = [account.name, account.company_name, maskAccountNumber(account.account_number)].filter(Boolean).join(' · ');
  return <div style={{ whiteSpace: 'normal', overflowWrap: 'anywhere', lineHeight: 1.5, paddingBlock: 2 }}>
    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><span>{account.bank_name || '未填写银行'}</span>{status && <Tag style={{ marginInlineEnd: 0 }}>{status}</Tag>}</div>
    {detail && <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12 }}>{detail}</Typography.Text>}
  </div>;
}

export function BankAccountSelect({ value, onChange, disabled, includeClosed = false, allowClear = false, excludeAccountId, placeholder, compact = false, 'aria-label': label = '银行账户' }: {
  value?: number; onChange?: (value?: number) => void; disabled?: boolean; includeClosed?: boolean; allowClear?: boolean; excludeAccountId?: number; placeholder?: string;
  /** Shows `银行 · 尾号` in a narrow selector; the dropdown still lists every account detail. */
  compact?: boolean;
  'aria-label'?: string;
}) {
  const id = useId();
  const state = useResource(useCallback(signal => bankingApi.accountOptions({ include_inactive: includeClosed }, signal), [includeClosed]), { refreshOnPermissionsChanged: true });
  const options = state.data?.items ?? [];
  const sourceCompany = excludeAccountId == null ? null : options.find(account => account.id === excludeAccountId)?.company_id;
  const accounts = options.filter(account => account.id !== excludeAccountId
    && (sourceCompany == null || sourceCompany === account.company_id)
    && (includeClosed || account.status === 'ACTIVE'));
  return <><Select id={id} aria-label={label} placeholder={placeholder} value={value} onChange={onChange} loading={state.loading} disabled={disabled || state.loading || !!state.error} allowClear={allowClear} showSearch optionFilterProp="label" style={{ width: '100%' }}
    // The popup is at least as wide as the selector but may grow, so holder names and numbers stay readable.
    popupMatchSelectWidth={false}
    styles={{ popup: { root: { maxWidth: 'min(480px, calc(100vw - 32px))' } } }}
    optionRender={option => <AccountOption account={option.data.account} />}
    labelRender={compact ? ({ value: selected, label: full }) => { const account = accounts.find(item => item.id === selected); return account ? accountShortLabel(account) : full; } : undefined}
    options={accounts.map(account => ({ value: account.id, label: accountOptionLabel(account), disabled: !includeClosed && account.status !== 'ACTIVE', account }))} />{state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}</>;
}

/** Requirement comes from the safe options endpoint, never inferred from balance access. */
export function BankAccountField({ disabled }: { disabled?: boolean; required?: boolean }) {
  const state = useResource(useCallback(signal => bankingApi.accountOptions({ include_inactive: false }, signal), []), { refreshOnPermissionsChanged: true });
  return <><Form.Item name="bank_account_id" label="银行账户" rules={[{ required: true, message: '请选择银行账户' }, { validator: async (_, value: number | undefined) => { if (state.loading) throw new Error('账户读取中'); if (state.error) throw new Error('请重试读取账户'); if (value != null && !state.data?.items.some(account => account.id === value && account.status === 'ACTIVE')) throw new Error('请选择有效账户'); } }]}><Select placeholder="请选择银行账户" disabled={disabled || state.loading || !!state.error} loading={state.loading} allowClear={false} showSearch optionFilterProp="label" options={(state.data?.items ?? []).filter(account => account.status === 'ACTIVE').map(account => ({ value: account.id, label: accountOptionLabel(account) }))} /></Form.Item>{state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}</>;
}
