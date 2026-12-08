import { Alert, Button, Descriptions, Space, Tag, Typography } from 'antd';
import type { Schema } from '../projects/api';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { spaLinkProps } from '../../shared/navigation/spaLink';
import { PersonnelAttachmentLink } from './PersonnelAttachmentLink';
import { personnelSourceAttachments, personnelSourceValue } from './personnelSourceValues';

const personal = [
  ['gender', '性别', '性别'], ['ethnicity', '民族', '民族'], ['political_status', '政治面貌', '政治面貌'], ['birthday', '生日', '生日'],
  ['native_place', '籍贯', '籍贯'], ['has_previous_name', '是否有曾用名', '是否存在曾用名'], ['previous_name', '曾用名', '曾用名'],
  ['phone', '联系电话', '联系电话'], ['address', '联系地址', '联系地址'],
] as const;
const emergency = [
  ['emergency_name', '紧急联系人', '紧急联系人'], ['emergency_relationship', '紧急联系人关系', '紧急联系人关系'],
  ['emergency_phone', '紧急联系人电话', '紧急联系人电话号码'],
] as const;
const identity = [
  ['identity_type', '证照类别', '人员（证照）类别'], ['identity_number', '证件号码', ''],
  ['identity_card_number', '身份证号', '身份证号'], ['return_permit_number', '回乡证', '港澳通行证'],
  ['taiwan_permit_number', '台胞证', '台胞证'], ['passport_number', '护照号', '护照号'],
  ['entered_on', '首次入境时间', '首次入境时间'], ['leaves_on', '预计离境时间', '预计离境时间'],
] as const;
const education = [
  ['education', '学历', '学历'], ['school', '学校', '学校'], ['institution_tier', '院校等级', '院校等级'],
  ['major', '专业', '专业'], ['major_type', '专业类型', '专业类型'], ['graduation', '毕业年月', '毕业年月'],
  ['special_plan', '特殊计划', ''],
] as const;
const resume = [['resume_supplement', '简历补充', '简历补充']] as const;
const ability = [['english', '英语水平', '英语水平'], ['ability_tags', '能力标签', '能力标签']] as const;

export function PersonDossierPanel({ dossier, source, canViewSensitive = true, canViewAttachments = true, projectView = false, navigate }: {
  dossier: Schema['PersonDossier'];
  source?: Schema['PersonFeishuSource'] | null;
  canViewSensitive?: boolean;
  canViewAttachments?: boolean;
  projectView?: boolean;
  navigate?: (path: string) => void;
}) {
  const canReadSource = source?.state === 'AVAILABLE' || source?.state === 'STALE';
  if (dossier.state === 'NOT_CONNECTED' && !canReadSource) {
    return <Alert type="info" showIcon title="人员档案来源待接入"
      description="该人员暂无核验通过的入职资料关联。请先到入职资料表核对招聘编号和资料来源。"
      action={!projectView && <Button type="link" {...spaLinkProps('/hr/onboarding-materials', navigate)}>去入职资料表核对来源</Button>} />;
  }
  const values = dossier.values;
  if ((dossier.state === 'NEEDS_REVIEW' || !values) && !canReadSource) {
    return <Alert type="warning" showIcon title="入职资料关联待核对"
      description="建档回执与入职资料关联未能核对，请到入职资料表查验原入职清单。"
      action={!projectView && <Button type="link" {...spaLinkProps('/hr/onboarding-materials', navigate)}>去入职资料表处理</Button>} />;
  }
  const display = (key: string, value: unknown): string => {
    if (value === null || value === undefined || value === '') return '暂无资料';
    if (key.endsWith('_number') && typeof value === 'string' && value.length > 4) return `${'*'.repeat(value.length - 4)}${value.slice(-4)}`;
    return typeof value === 'boolean' ? (value ? '是' : '否') : String(value);
  };
  const attachmentLabels: Record<string, string> = {
    identity_file: '证件附件',
    education_file: '学历证明附件',
    bank_file: '银行卡附件',
  };
  const attachmentFields = (dossier.attachment_fields ?? []).filter(field =>
    !projectView || field === 'education_file');
  const historicalAttachments: Record<string, Schema['PersonSourceAttachmentView'][]> = {
    '教育资料': [
      ...(dossier.approval_attachments ?? []),
      ...personnelSourceAttachments(source, '学信网报告（在校生）/毕业证、学位证（毕业生）'),
    ],
    '履历资料': projectView ? [] : personnelSourceAttachments(source, '简历汇总'),
    '证件资料': !projectView && canViewSensitive ? personnelSourceAttachments(source, '身份证正反面pdf文件') : [],
  };
  const fieldContent = (key: string, value: unknown) => {
    const hasValue = value !== null && value !== undefined && value !== '';
    return <Space size={6} wrap>
      {hasValue ? <span>{display(key, value)}</span> : <Typography.Text type="secondary">—</Typography.Text>}
      <Tag color={hasValue ? 'green' : undefined}>{hasValue ? '已提供' : '暂无资料'}</Tag>
    </Space>;
  };
  return <div className="person-dossier">
    <Space className="person-dossier__source" size={8} wrap>
      {dossier.submitted_at && <><Typography.Text type="secondary">来源为已核验的入职资料，提交时间 {formatDateTime(dossier.submitted_at)}</Typography.Text>
        <Tag color="green">来源已核验</Tag></>}
      {dossier.approved_info_at && <Typography.Text type="secondary">飞书个人信息审批最近入账 {formatDateTime(dossier.approved_info_at)}</Typography.Text>}
      {dossier.approved_info_review_required && <Tag color="orange">审批状态已变化，沿用最近可信资料，待核对</Tag>}
      {canReadSource && <Typography.Text type="secondary">飞书人员主库最近成功读取 {formatDateTime(source.last_success_at)}</Typography.Text>}
      {source?.state === 'STALE' && <Tag color="orange">沿用最近成功的飞书资料</Tag>}
    </Space>
    <div className="person-dossier__grid">{[
      { title: '个人资料', fields: personal },
      { title: '紧急联系', fields: emergency },
      ...(canViewSensitive ? [{ title: '证件资料', fields: identity }] : []),
      { title: '教育资料', fields: education },
      { title: '履历资料', fields: resume },
      { title: '能力资料', fields: ability },
    ].map(({ title, fields }) => <section className="person-dossier__section" key={title}><Descriptions title={title}
      column={{ xs: 1, sm: 2, lg: 3 }} layout="horizontal"
      items={fields.map(([key, label, sourceName]) => {
        const local = (values as Record<string, unknown> | null | undefined)?.[key];
        const historical = sourceName && canReadSource ? personnelSourceValue(source, sourceName) : undefined;
        return { key, label, children: fieldContent(key, local ?? historical) };
      })} />
      {canViewAttachments && !!historicalAttachments[title]?.length && <Space wrap>
        {historicalAttachments[title].map(file => <PersonnelAttachmentLink key={file.download_url} file={file} />)}
      </Space>}
    </section>)}</div>
    {!canViewSensitive && <Alert type="info" showIcon title="敏感人员资料需要单独权限" description="证件、入境和离境字段已隐藏。" />}
    {canViewAttachments && dossier.intake_id && attachmentFields.length > 0 && <Space wrap>
      {attachmentFields.map(field => <Button key={field} type="link" href={`/api/v1/hr/onboarding-materials/${dossier.intake_id}/attachments/${field}/`} target="_blank" rel="noopener noreferrer">查看{attachmentLabels[field] || '资料附件'}</Button>)}
    </Space>}
  </div>;
}
