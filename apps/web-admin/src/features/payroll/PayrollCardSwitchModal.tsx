import { useMemo, useState } from 'react';
import { Alert, AutoComplete, Form, Input, Modal, Radio, Select, message } from 'antd';
import { payrollApi, type PayrollCardSwitchIn } from './api';
import { COMMON_CHINESE_BANK_OPTIONS, validateChineseBankName } from './presentation';

export interface SelectableBankCard {
  account_id?: number | null;
  bank_name?: string | null;
  branch_name?: string | null;
  account_number?: string | null;
  account_number_masked?: string | null;
  last4?: string | null;
  is_payroll_card?: boolean;
}

interface PayrollCardSwitchModalProps {
  open: boolean;
  personId: number;
  personName?: string;
  cards: SelectableBankCard[];
  entrypoint: PayrollCardSwitchIn['entrypoint'];
  onClose: () => void;
  onSwitched: () => void;
}

export function PayrollCardSwitchModal({
  open,
  personId,
  personName,
  cards,
  entrypoint,
  onClose,
  onSwitched,
}: PayrollCardSwitchModalProps) {
  const structuredCards = useMemo(
    () => cards.filter((card): card is SelectableBankCard & { account_id: number } => typeof card.account_id === 'number'),
    [cards],
  );
  const [selectedMode, setSelectedMode] = useState<'existing' | 'new' | null>(null);
  const mode: 'existing' | 'new' = selectedMode ?? (structuredCards.length > 0 ? 'existing' : 'new');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form] = Form.useForm();

  const defaultTarget = structuredCards.find(c => !c.is_payroll_card)?.account_id ?? structuredCards[0]?.account_id;

  function handleAfterOpenChange(isOpen: boolean) {
    if (!isOpen) return;
    setSelectedMode(structuredCards.length > 0 ? 'existing' : 'new');
    setError(null);
    form.setFieldsValue({
      target_account_id: defaultTarget,
      bank_name: '',
      branch_name: '',
      account_number: '',
      reason: '',
      approval_ref: '',
    });
  }

  async function handleOk() {
    try {
      const values = await form.validateFields();
      setSubmitting(true);
      setError(null);
      const body: PayrollCardSwitchIn = mode === 'existing'
        ? {
            target_account_id: values.target_account_id,
            branch_name: '',
            reason: values.reason.trim(),
            approval_ref: (values.approval_ref ?? '').trim(),
            entrypoint,
          }
        : {
            bank_name: values.bank_name.trim(),
            branch_name: (values.branch_name ?? '').trim(),
            account_number: values.account_number.trim(),
            reason: values.reason.trim(),
            approval_ref: (values.approval_ref ?? '').trim(),
            entrypoint,
          };
      await payrollApi.switchBankCard(personId, body);
      message.success('发薪卡已切换并记入审计日志');
      onSwitched();
      onClose();
    } catch (err) {
      if (err && typeof err === 'object' && 'errorFields' in err) return;
      setError(err instanceof Error ? err.message : '变更发薪卡失败，请稍后重试');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      title={`变更唯一当前发薪卡${personName ? ` · ${personName}` : ''}`}
      okText="确认切换发薪卡"
      cancelText="取消"
      confirmLoading={submitting}
      afterOpenChange={handleAfterOpenChange}
      onOk={handleOk}
      onCancel={() => {
        setError(null);
        setSelectedMode(null);
        onClose();
      }}
      destroyOnHidden
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        title="切换后将自动停用旧发薪卡并启用新卡，确保员工始终仅有一张当前发薪卡，本次变更将记录审计日志。"
      />
      {error && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={error} />}
      <div style={{ marginBottom: 12 }}>
        <Radio.Group
          value={mode}
          onChange={event => setSelectedMode(event.target.value)}
          options={[
            { label: '选择已有银行卡', value: 'existing', disabled: structuredCards.length === 0 },
            { label: '登记新发薪卡（加密保存）', value: 'new' },
          ]}
        />
      </div>
      <Form form={form} layout="vertical">
        {mode === 'existing' ? (
          <Form.Item
            name="target_account_id"
            label="目标发薪卡"
            rules={[{ required: true, message: '请选择目标发薪卡' }]}
          >
            <Select
              placeholder="请选择要切换为当前发薪卡的账户"
              options={structuredCards.map(card => ({
                value: card.account_id,
                label: `${card.bank_name || '未填银行'}（尾号 ${card.last4 || card.account_number_masked?.slice(-4) || card.account_number?.slice(-4) || '—'}）${card.is_payroll_card ? ' [当前发薪卡]' : ''}`,
              }))}
            />
          </Form.Item>
        ) : (
          <>
            <Form.Item
              name="bank_name"
              label="银行名称"
              rules={[
                { required: true, message: '请填写银行名称（如：招商银行）' },
                {
                  validator: (_, value?: string) => {
                    if (!value || !value.trim()) return Promise.resolve();
                    const err = validateChineseBankName(value);
                    return err ? Promise.reject(new Error(err)) : Promise.resolve();
                  },
                },
              ]}
            >
              <AutoComplete
                options={COMMON_CHINESE_BANK_OPTIONS.map(bank => ({ value: bank }))}
                filterOption={(inputValue, option) =>
                  Boolean(option?.value.toLowerCase().includes(inputValue.trim().toLowerCase()))
                }
                placeholder="请选择或输入中文银行名称，例如：招商银行"
              >
                <Input maxLength={200} />
              </AutoComplete>
            </Form.Item>
            <Form.Item name="branch_name" label="开户行信息（选填）">
              <Input placeholder="例如：成都高新支行" maxLength={300} />
            </Form.Item>
            <Form.Item
              name="account_number"
              label="银行卡号（12-32位数字，提交后加密存储）"
              rules={[{ required: true, message: '请输入完整银行卡号' }]}
            >
              <Input.Password placeholder="请输入新发薪卡完整卡号" autoComplete="off" maxLength={40} />
            </Form.Item>
          </>
        )}
        <Form.Item
          name="reason"
          label="变更原因"
          rules={[{ required: true, message: '变更发薪卡必须填写原因' }]}
        >
          <Input.TextArea rows={2} placeholder="例如：员工挂失补办新招商银行卡" maxLength={500} />
        </Form.Item>
        <Form.Item name="approval_ref" label="飞书银行卡变更审批单号（选填）">
          <Input placeholder="例如：202612140008" maxLength={128} />
        </Form.Item>
      </Form>
    </Modal>
  );
}
