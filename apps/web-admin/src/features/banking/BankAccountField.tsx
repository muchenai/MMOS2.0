import { useCallback, useId } from 'react';
import { Alert, Button, Form, Select } from 'antd';
import { useResource } from '../projects/useResource';
import { bankingApi } from './api';

export function BankAccountSelect({ value, onChange, disabled, includeClosed = false, allowClear = false, excludeAccountId, 'aria-label': label = '银行账户' }: { value?: number; onChange?: (value?: number) => void; disabled?: boolean; includeClosed?: boolean; allowClear?: boolean; excludeAccountId?: number; 'aria-label'?: string }) {
  const id = useId();
  const state = useResource(useCallback(signal => bankingApi.accountOptions({ include_inactive: includeClosed }, signal), [includeClosed]), { refreshOnPermissionsChanged: true });
  return <><Select id={id} aria-label={label} value={value} onChange={onChange} loading={state.loading} disabled={disabled || state.loading || !!state.error} allowClear={allowClear} showSearch optionFilterProp="label" style={{ minWidth: 220, width: '100%' }} options={(state.data?.items ?? []).filter(account => account.id !== excludeAccountId && (includeClosed || account.status === 'ACTIVE')).map(account => ({ value: account.id, label: `${account.bank_name ?? ''} · ${account.name ?? ''}${account.account_number ? ` · ${account.account_number}` : ''}${account.status === 'CLOSED' ? '（已关闭）' : account.status === 'DISABLED' ? '（停用）' : ''}`, disabled: !includeClosed && account.status !== 'ACTIVE' }))} />{state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}</>;
}

/** Requirement comes from the safe options endpoint, never inferred from balance access. */
export function BankAccountField({ disabled, required = false }: { disabled?: boolean; required?: boolean }) {
  const state = useResource(useCallback(signal => bankingApi.accountOptions({ include_inactive: false }, signal), []), { refreshOnPermissionsChanged: true });
  return <><Form.Item name="bank_account_id" label="银行账户" rules={[{ required: required || state.data?.account_mode_active === true, message: '请选择银行账户' }, { validator: async (_, value: number | undefined) => { if (state.loading) throw new Error('账户读取中'); if (state.error) throw new Error('请重试读取账户'); if (value != null && !state.data?.items.some(account => account.id === value && account.status === 'ACTIVE')) throw new Error('请选择有效账户'); } }]}><Select disabled={disabled || state.loading || !!state.error} loading={state.loading} allowClear={!required && !state.data?.account_mode_active} showSearch optionFilterProp="label" options={(state.data?.items ?? []).filter(account => account.status === 'ACTIVE').map(account => ({ value: account.id, label: `${account.bank_name ?? ''} · ${account.name ?? ''}${account.account_number ? ` · ${account.account_number}` : ''}` }))} /></Form.Item>{state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重试</Button>} />}</>;
}
