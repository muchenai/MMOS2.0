import { useRef } from 'react';
import { Alert, Form, Input, Modal } from 'antd';
import { BALANCE_HINTS } from './balanceHints';
import { DateInput } from '@mmos/ui';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { useMutation } from '../projects/useResource';
import { bankingApi, type BankAccount } from './api';
export function BalanceAction({ kind, account, onClose, onChanged }: { kind: 'opening' | 'reconcile'; account?: BankAccount; onClose: () => void; onChanged: () => void }) {
  const [form] = Form.useForm<{ opening_date: string; opening_amount: string; as_of_date: string; actual_balance: string; reason: string; evidence_reference: string }>();
  const mutation = useMutation();
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const title = kind === 'opening' ? '确认期初' : '余额核对';
  return <Modal open title={title} okText="确认" cancelText="取消" confirmLoading={mutation.pending} onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) onClose(); }}><Form form={form} layout="vertical" disabled={mutation.pending} initialValues={kind === 'opening' ? { opening_date: account?.opening_date, opening_amount: account?.opening_amount } : {}} onFinish={values => void mutation.run(async () => {
    const trimmed = {
      ...values,
      ...(typeof values.opening_amount === 'string' ? { opening_amount: values.opening_amount.trim() } : {}),
      ...(typeof values.actual_balance === 'string' ? { actual_balance: values.actual_balance.trim() } : {}),
    };
    const draft = { ...trimmed, version: account!.version };
    const content = JSON.stringify(draft); if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
    const body = { ...draft, idempotency_key: attempt.current.key };
    return kind === 'opening' ? bankingApi.opening(account!.id, body) : bankingApi.reconcile(account!.id, body);
  }, onChanged)}>
    <Alert type="info" showIcon title={BALANCE_HINTS[kind]} style={{ marginBottom: 16 }} />
    <Form.Item name={kind === 'reconcile' ? 'as_of_date' : 'opening_date'} label={kind === 'opening' ? '期初日期' : '截止日期'} rules={[{ required: true }]}><DateInput /></Form.Item>
    <Form.Item
      name={kind === 'opening' ? 'opening_amount' : 'actual_balance'}
      label={kind === 'opening' ? '期初余额' : '银行余额'}
      validateFirst
      rules={[
        { required: true, message: `请填写${kind === 'opening' ? '期初余额' : '银行余额'}` },
        {
          validator: (_, value) => {
            const text = value == null ? '' : String(value).trim();
            if (!text) return Promise.resolve();
            if (/^-\s*0+(?:\.0+)?$/.test(text)) {
              return Promise.reject(new Error('不能输入负零，请输入 0'));
            }
            return /^-?(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(text)
              ? Promise.resolve()
              : Promise.reject(new Error('请输入有效金额，不支持前导零，最多 12 位整数和 2 位小数'));
          },
        },
      ]}
    ><Input inputMode="decimal" /></Form.Item>
    <Form.Item name="evidence_reference" label="凭证依据" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} rows={2} /></Form.Item><Form.Item name="reason" label="处理原因" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} rows={2} /></Form.Item>
  </Form>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal>;
}
