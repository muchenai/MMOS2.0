import { Alert, Button, Descriptions, Space, Tag, Typography } from 'antd';
import type { Schema } from '../projects/api';
import { formatDateTime } from '../../shared/presentation/dateTime';

const personal = [
  ['gender', '性别'], ['ethnicity', '民族'], ['political_status', '政治面貌'], ['birthday', '生日'],
  ['native_place', '籍贯'], ['has_previous_name', '是否有曾用名'], ['previous_name', '曾用名'],
  ['phone', '联系电话'], ['address', '联系地址'],
  ['identity_type', '证照类别'], ['identity_number', '证件号码'], ['entered_on', '首次入境时间'], ['leaves_on', '预计离境时间'],
] as const;
const emergency = [
  ['emergency_name', '紧急联系人'], ['emergency_relationship', '紧急联系人关系'], ['emergency_phone', '紧急联系人电话'],
] as const;
const education = [
  ['education', '学历'], ['school', '学校'], ['institution_tier', '院校等级'], ['major', '专业'],
  ['major_type', '专业类型'], ['graduation', '毕业年月'], ['english', '英语水平'], ['ability_tags', '能力标签'],
  ['resume_supplement', '简历补充'], ['special_plan', '特殊计划'],
] as const;

export function PersonDossierPanel({ dossier, canViewSensitive = true, canViewAttachments = true, projectView = false }: {
  dossier: Schema['PersonDossier'];
  canViewSensitive?: boolean;
  canViewAttachments?: boolean;
  projectView?: boolean;
}) {
  if (dossier.state === 'NOT_CONNECTED') {
    return <Alert type="info" showIcon title="人员档案来源待接入"
      description="该人员暂无核验通过的入职资料关联。请先到入职资料表核对招聘编号和资料来源。"
      action={!projectView && <Button type="link" href="/hr/onboarding-materials">去入职资料表核对来源</Button>} />;
  }
  const values = dossier.values;
  if (dossier.state === 'NEEDS_REVIEW' || !values) {
    return <Alert type="warning" showIcon title="入职资料关联待核对"
      description="建档回执与入职资料关联未能核对，请到入职资料表查验原入职清单。"
      action={!projectView && <Button type="link" href="/hr/onboarding-materials">去入职资料表处理</Button>} />;
  }
  const display = (key: string, value: unknown): string => {
    if (value === null || value === undefined || value === '') return '暂无资料';
    if (key === 'identity_number' && typeof value === 'string' && value.length > 4) return `${'*'.repeat(value.length - 4)}${value.slice(-4)}`;
    return typeof value === 'boolean' ? (value ? '是' : '否') : String(value);
  };
  const attachmentLabels: Record<string, string> = {
    identity_file: '证件附件',
    education_file: '学历证明附件',
    bank_file: '银行卡附件',
  };
  const attachmentFields = (dossier.attachment_fields ?? []).filter(field =>
    !projectView || field === 'education_file');
  const visiblePersonal = canViewSensitive
    ? personal
    : personal.filter(([key]) => !['identity_type', 'identity_number', 'entered_on', 'leaves_on'].includes(key));
  const fieldContent = (key: string, value: unknown) => {
    const hasValue = value !== null && value !== undefined && value !== '';
    return <Space size={6} wrap>
      <span>{display(key, value)}</span>
      <Tag color={hasValue ? 'green' : undefined}>{hasValue ? '已提供' : '暂无资料'}</Tag>
    </Space>;
  };
  return <div className="person-dossier">
    <Space className="person-dossier__source" size={8} wrap>
      <Typography.Text type="secondary">来源为已核验的入职资料，提交时间 {formatDateTime(dossier.submitted_at)}</Typography.Text>
      <Tag color="green">来源已核验</Tag>
    </Space>
    <div className="person-dossier__grid">{[
      { title: '个人资料', fields: visiblePersonal },
      { title: '紧急联系', fields: emergency },
      { title: '教育与能力', fields: education },
    ].map(({ title, fields }) => <section className="person-dossier__section" key={title}><Descriptions title={title}
      column={{ xs: 1, sm: 2, lg: 3 }} layout="horizontal"
      items={fields.map(([key, label]) => ({ key, label, children: fieldContent(key, (values as Record<string, unknown>)[key]) }))} /></section>)}</div>
    {!canViewSensitive && <Alert type="info" showIcon title="敏感人员资料需要单独权限" description="证件、入境和离境字段已隐藏。" />}
    {canViewAttachments && dossier.intake_id && attachmentFields.length > 0 && <Space wrap>
      {attachmentFields.map(field => <Button key={field} type="link" href={`/api/v1/hr/onboarding-materials/${dossier.intake_id}/attachments/${field}/`} target="_blank" rel="noopener noreferrer">查看{attachmentLabels[field] || '资料附件'}</Button>)}
    </Space>}
  </div>;
}
