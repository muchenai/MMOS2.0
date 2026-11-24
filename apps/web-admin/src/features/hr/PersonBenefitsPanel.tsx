import { Alert, Button, Descriptions, Space, Tag, Typography } from 'antd';
import type { ReactNode } from 'react';
import type { Capabilities, Schema } from '../projects/api';
import { hasBusinessAccess } from '../projects/permissions';

const bankFields = [
  ['bank_name', '银行名称'], ['account_number', '银行卡号'], ['branch_name', '开户行信息'], ['attachment', '银行卡附件'],
] as const;
const benefitFields = [
  ['salary', '当前薪资'], ['subsidy', '能力补贴'], ['standby', '待岗补贴资格'], ['social_start', '社保购买开始日期'],
  ['social_end', '社保停止日期'], ['social_unit', '社保单位'], ['housing', '是否购买公积金'], ['insurance', '雇主责任险'], ['star_cost', '晨星计划结算岗位成本'],
] as const;

type BankAccountView = {
  account_id?: number | null;
  bank_name?: string | null;
  account_number?: string | null;
  branch_name?: string | null;
  attachment?: string | null;
  attachment_url?: string | null;
  source?: string | null;
  state?: string | null;
  reason?: string | null;
  source_records?: string[];
};

function valueWithState(value: ReactNode, hasValue: boolean, emptyLabel: string) {
  return <Space size={6} wrap>
    <span>{value}</span>
    <Tag color={hasValue ? 'green' : undefined}>{hasValue ? '已提供' : emptyLabel}</Tag>
  </Space>;
}

function bankDescriptions(account: BankAccountView) {
  const items: Array<{ key: string; label: string; children: ReactNode }> = bankFields.map(([key, label]) => ({
    key,
    label,
    children: key === 'attachment' && account.attachment_url
      ? valueWithState(<Button type="link" href={account.attachment_url} target="_blank" rel="noopener noreferrer">查看银行卡附件</Button>, true, '待接入')
      : valueWithState(account[key] ?? '待接入', Boolean(account[key]), '待接入'),
  }));
  return <Descriptions bordered column={{ xs: 1, sm: 2 }} items={[...items,
    { key: 'state', label: '账户状态', children: account.state === 'VERIFIED' ? '已核实' : '待核对' },
    { key: 'source-records', label: '来源记录', children: account.source_records?.length ? account.source_records.join('、') : '暂无来源记录' },
  ]} />;
}

export function PersonBenefitsPanel({ capabilities, data }: { capabilities: Capabilities; data?: Schema['PersonBenefits'] | null }) {
  const canBank = hasBusinessAccess(capabilities, 'annotation.view_bank_accounts');
  const canBenefits = hasBusinessAccess(capabilities, 'payroll.view_current_position_costs');
  if (!canBank && !canBenefits) return <Alert type="warning" showIcon title="当前账号没有银行或薪资保障查看权限" />;
  const accounts = (data?.bank_accounts ?? []) as BankAccountView[];
  return <div className="person-benefits">
    {canBank && <section className="person-benefits__section" aria-label="银行资料"><Typography.Title level={5}>银行资料</Typography.Title>{accounts.length > 0 ? accounts.map((account, index) => <div className="person-benefits__bank-account" key={account.account_id ?? `legacy-${index}`}><Typography.Text type="secondary">资料来源：{account.source ?? '待接入'}</Typography.Text>{bankDescriptions(account)}{account.reason && <Typography.Text type="warning">{account.reason}</Typography.Text>}</div>) : <><Typography.Text type="secondary">资料来源：{data?.bank?.source ?? '待接入'}</Typography.Text><Descriptions bordered column={{ xs: 1, sm: 2 }} items={bankFields.map(([key, label]) => {
      const value = data?.bank?.[key];
      const attachment = key === 'attachment' && data?.bank?.attachment_url
        ? <Button type="link" href={data.bank.attachment_url} target="_blank" rel="noopener noreferrer">查看银行卡附件</Button>
        : value ?? '待接入';
      return { key, label, children: valueWithState(attachment, Boolean(value || data?.bank?.attachment_url), '待接入') };
    })} /></>}</section>}
    {canBenefits && <section className="person-benefits__section" aria-label="薪资与保障"><Typography.Title level={5}>薪资与保障</Typography.Title><Typography.Text type="secondary">资料来源：{data?.benefits?.source ?? '待接入或待核对'}</Typography.Text><Descriptions bordered column={{ xs: 1, sm: 2 }} items={benefitFields.map(([key, label]) => {
      const value = data?.benefits?.[key];
      return { key, label, children: valueWithState(value ?? '待接入或待核对', Boolean(value), '待接入或待核对') };
    })} /></section>}
  </div>;
}
