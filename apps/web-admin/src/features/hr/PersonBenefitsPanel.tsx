import { PersonnelAttachmentLink } from './PersonnelAttachmentLink';
import { Button, Descriptions, Space, Tag, Typography } from 'antd';
import type { ReactNode } from 'react';
import type { Schema } from '../projects/api';
import { personnelSourceValue } from './personnelSourceValues';

const bankFields = [
  ['bank_name', '银行名称'], ['account_number', '银行卡号'], ['branch_name', '开户行信息'], ['attachment', '银行卡附件'],
] as const;
const benefitSections = [
  { title: '薪资档案', fields: [
    ['salary', '当前薪资', '薪资'], ['subsidy', '能力补贴', '能力补贴'], ['standby', '待岗补贴资格', '是否享受待岗补贴'],
  ] },
  { title: '社保与公积金', fields: [
    ['social_start', '社保购买开始日期', '社保购买开始日期'], ['social_end', '社保购买停止日期', '社保购买停止日期'],
    ['social_unit', '社保单位', '社保单位'], ['housing', '是否购买公积金', '是否购买公积金'],
  ] },
  { title: '实习生责任险', fields: [['insurance', '雇主责任险', '雇主责任险']] },
  { title: '岗位成本参考', fields: [['star_cost', '晨星计划结算岗位成本', '晨星计划结算岗位成本']] },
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
  source_details?: Schema['PersonBankAccountView']['source_details'];
};

function valueWithState(value: ReactNode, hasValue: boolean, emptyLabel: string) {
  return <Space size={6} wrap>
    {hasValue ? <span>{value}</span> : <Typography.Text type="secondary">—</Typography.Text>}
    <Tag color={hasValue ? 'green' : undefined}>{hasValue ? '已提供' : emptyLabel}</Tag>
  </Space>;
}

function formatBankSourceReference(reference: string): string {
  if (reference === 'feishu:unlinked-bank-attachments') {
    return '飞书人员主库 · 历史未关联附件';
  }
  const feishuMatch = /^feishu:[^:]+:(.+)$/.exec(reference);
  if (feishuMatch) {
    return `飞书人员主库 · ${feishuMatch[1]}`;
  }
  if (reference.startsWith('FEISHU_PERSONAL_APPROVAL:')) {
    return '飞书个人信息变更审批';
  }
  const intakeMatch = /^(?:ONBOARDING_MATERIAL:)?onboarding-material:(\d+)$/.exec(reference);
  if (intakeMatch) {
    return `入职资料 #${intakeMatch[1]}`;
  }
  return reference;
}

function bankDescriptions(account: BankAccountView) {
  const items: Array<{ key: string; label: string; children: ReactNode }> = bankFields.map(([key, label]) => ({
    key,
    label,
    children: key === 'attachment' && account.attachment_url
      ? valueWithState(<Button type="link" href={account.attachment_url} target="_blank" rel="noopener noreferrer">查看银行卡附件</Button>, true, '待接入')
      : valueWithState(account[key] ?? '待接入', Boolean(account[key]), '待接入'),
  }));
  return <>
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 4 }} styles={{ label: { whiteSpace: 'nowrap' } }} items={items} />
    <Descriptions size="small" column={{ xs: 1, sm: 2 }} styles={{ label: { whiteSpace: 'nowrap' } }} items={[
      { key: 'state', label: '账户状态', children: account.state === 'VERIFIED' ? '已核实' : '待核对' },
      {
        key: 'source-records',
        label: '来源记录',
        children: account.source_records?.length
          ? account.source_records.map(formatBankSourceReference).join('、')
          : '暂无来源记录',
      },
    ]} />
    {!!account.source_details?.length && <details>
      <summary>账户来源明细</summary>
      {account.source_details.map((source, index) => <Descriptions key={source.reference} size="small"
        title={`来源 ${index + 1}（${formatBankSourceReference(source.reference)}）`}
        styles={{ label: { whiteSpace: 'nowrap' } }}
        column={{ xs: 1, sm: 3 }} items={[
          { key: 'bank', label: '银行名称', children: source.bank_name ?? '待核对' },
          { key: 'branch', label: '开户行', children: source.branch_name ?? '暂无' },
          { key: 'attachment', label: '附件', children: source.attachments?.length
            ? <Space wrap>{source.attachments.map(file => <PersonnelAttachmentLink key={file.download_url} file={file} />)}</Space>
            : source.has_attachment ? '来源有附件' : '暂无可见附件' },
        ]} />)}
    </details>}
  </>;
}

export function PersonBankPanel({ data }: { data?: Schema['PersonBenefits'] | null }) {
  const accounts: BankAccountView[] = data?.bank_accounts?.length ? data.bank_accounts : [data?.bank ?? {}];
  return <Space orientation="vertical" size={16} style={{ width: '100%' }}>
    {accounts.map((account, index) => <section className="person-benefits__bank-account" key={account.account_id ?? index}>
      <Typography.Text type="secondary">资料来源：{account.source ?? '待接入'}</Typography.Text>
      {bankDescriptions(account)}
      {account.reason && <Typography.Text type="warning">{account.reason}</Typography.Text>}
    </section>)}
  </Space>;
}

export function PersonBenefitsPanel({ data, source }: {
  data?: Schema['PersonBenefits'] | null;
  source?: Schema['PersonFeishuSource'] | null;
}) {
  const hasSource = source?.state === 'AVAILABLE' || source?.state === 'STALE';
  const empty = hasSource ? '暂无资料' : '待接入或待核对';
  return <Space orientation="vertical" size={16} style={{ width: '100%' }}>
    <Typography.Text type="secondary">资料来源：{hasSource ? '飞书人员主库' : data?.benefits?.source ?? empty}</Typography.Text>
    {source?.state === 'STALE' && <Tag color="orange">沿用最近成功的飞书资料</Tag>}
    {benefitSections.map(({ title, fields }) => <Descriptions key={title} title={title} bordered column={{ xs: 1, sm: 2, lg: 3 }}
      styles={{ label: { whiteSpace: 'nowrap' } }}
      items={fields.map(([key, label, sourceLabel]) => {
        const localValue = data?.benefits?.[key];
        const value = (localValue === '待接入或待核对' ? undefined : localValue) ?? personnelSourceValue(source, sourceLabel);
        return { key, label, children: valueWithState(value, Boolean(value), empty) };
      })} />)}
  </Space>;
}
