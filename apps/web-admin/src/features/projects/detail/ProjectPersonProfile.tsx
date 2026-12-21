import { useCallback, type ReactNode } from 'react';
import { DownloadOutlined } from '@ant-design/icons';
import { Button, Descriptions, Space, Tabs, Tag, Typography } from 'antd';
import { api, type Schema } from '../api';
import { ResourceState } from '../ResourceState';
import { useResource } from '../useResource';
import { formatWorkTypes } from '../personnelPresentation';
import { PersonnelMarkers } from '../PersonnelMarkers';
import { EnumTag } from '../../../shared/presentation/EnumTag';
import { MonthlyCostLabelValue, type MonthlyCostLabelDisplay } from '../../hr/MonthlyCostLabel';
import { OnboardingContractStatus, PersonnelStage } from '../../hr/PersonnelStatus';
import { employmentTypeLabel } from '../../hr/employmentTypeLabels';
import '../../hr/person-detail.css';

type MemberRow = Schema['ProjectPersonnelOut'] & { special_plan?: string | null };
type Profile = Schema['ProjectPersonnelProfileOut'];

type ProfileProps = {
  projectId: number;
  member: MemberRow;
};

function renderSpecialPlans(plans?: readonly string[] | null, fallbackPlan?: string | null): ReactNode {
  const cleaned = plans?.filter(plan => plan.trim() && plan.trim() !== '无') ?? [];
  if (cleaned.length > 0) {
    return <Space size={4} wrap>{cleaned.map(plan => <Tag key={plan}>{plan}</Tag>)}</Space>;
  }
  if (fallbackPlan && fallbackPlan.trim() && fallbackPlan.trim() !== '无') {
    return <Tag>{fallbackPlan.trim()}</Tag>;
  }
  return fallbackPlan?.trim() === '无' ? '无' : '—';
}

function renderRelationState(value?: Profile['relation_review_state']): ReactNode {
  if (value === 'PENDING_REVIEW') return <Tag color="orange">待核对</Tag>;
  if (value === 'HISTORICAL') return <Tag>历史关系</Tag>;
  return '正常';
}

function renderMemberIdentity(memberType: string, identityStatus?: string | null): ReactNode {
  if (memberType !== 'EXTERNAL') return <Tag>内部</Tag>;
  return <Space size={4}>
    <Tag>外部</Tag>
    {identityStatus === 'UNVERIFIED' && <Tag color="orange">未核实</Tag>}
    {identityStatus === 'VERIFIED' && <Tag color="green">已核实</Tag>}
  </Space>;
}

function renderCompanyFeishuAccount(account?: string | null, conflict?: boolean): ReactNode {
  if (!account) return '—';
  return conflict ? <>{account} <Tag color="orange">来源待核对</Tag></> : account;
}

function renderEducationAttachments(
  files?: readonly Schema['ProjectPersonnelEducationAttachmentOut'][] | null,
): ReactNode {
  if (!files?.length) return '—';
  return <Space size={[12, 6]} wrap>
    {files.map(file => {
      const unavailable = !file.current_source_available && (file.state === 'FAILED' || file.state === 'PENDING');
      if (unavailable) {
        return <Space key={file.download_url} size={4}>
          <Typography.Text type="secondary">{file.name}</Typography.Text>
          <Tag color={file.state === 'FAILED' ? 'orange' : undefined}>
            {file.state === 'FAILED' ? '归档失败' : '待归档'}
          </Tag>
        </Space>;
      }
      return <Button
        key={file.download_url}
        type="link"
        size="small"
        style={{ padding: 0, height: 'auto' }}
        icon={<DownloadOutlined />}
        href={file.download_url}
        download={file.name}
      >
        {file.name}
      </Button>;
    })}
  </Space>;
}

function ProjectParticipationSection({
  roles,
  workTypes,
  sources,
  relationState,
  firstWorkDate,
  lastWorkDate,
  onboardingContractStatus,
}: {
  roles?: readonly string[] | null;
  workTypes?: readonly string[] | null;
  sources?: readonly string[] | null;
  relationState?: Profile['relation_review_state'];
  firstWorkDate?: string | null;
  lastWorkDate?: string | null;
  onboardingContractStatus?: Profile['onboarding_contract_status'];
}) {
  return <section className="project-person-profile__section">
    <Descriptions
      title="本项目参与情况"
      className="project-person-profile__summary"
      size="small"
      layout="horizontal"
      column={{ xs: 1, sm: 2, lg: 3 }}
      items={[
        { key: 'role', label: '项目角色', children: roles?.join('、') || '—' },
        { key: 'work', label: '工作类型', children: formatWorkTypes(workTypes) },
        { key: 'source', label: '人员来源', children: sources?.join('、') || '—' },
        { key: 'relation', label: '关系状态', children: renderRelationState(relationState) },
        { key: 'first', label: '首次参与日期', children: firstWorkDate || '—' },
        { key: 'last', label: '最近参与日期', children: lastWorkDate || '—' },
        ...(onboardingContractStatus === 'UNSIGNED' ? [{
          key: 'contract-anomaly',
          label: '入职异常',
          children: <OnboardingContractStatus value={onboardingContractStatus} />,
        }] : []),
      ]}
    />
  </section>;
}

function UnlinkedProfileContent({ member, monthlyCostLabel }: { member: MemberRow; monthlyCostLabel?: MonthlyCostLabelDisplay }) {
  const hasMarkers = Boolean(member.training_stage || member.onboarding_anomalies?.length);
  return <div className="project-person-profile">
    <Typography.Paragraph className="project-person-profile__header">
      <Space wrap>
        <span>人员编号 {member.employee_no || '—'}</span>
        {renderMemberIdentity(member.member_type ?? 'INTERNAL', member.identity_status)}
        {hasMarkers && <PersonnelMarkers row={{
          training_stage: member.training_stage,
          onboarding_anomalies: member.onboarding_anomalies,
          special_plans: [],
        }} />}
      </Space>
    </Typography.Paragraph>
    <Typography.Paragraph type="secondary">该人员尚未关联人员主库档案，以下为项目资料。</Typography.Paragraph>
    <div className="project-person-profile__sections">
      <ProjectParticipationSection
        roles={member.roles}
        workTypes={member.work_types}
        sources={member.sources}
        relationState={member.relation_review_state}
        firstWorkDate={member.first_work_date}
        lastWorkDate={member.last_work_date}
      />
      <section className="project-person-profile__section">
        <Descriptions
          title="岗位与用工信息"
          className="person-detail__basic"
          size="small"
          layout="horizontal"
          column={{ xs: 1, sm: 2, lg: 3 }}
          items={[
            { key: 'identity', label: '人员身份', children: (member.member_type === 'EXTERNAL' ? '外部' : '内部') + (member.roster_is_part_time ? ' · 兼职' : '') },
            { key: 'position', label: '用工类型', children: member.roster_employment_type || '—' },
            { key: 'cost-label', label: '人员成本级别', children: <MonthlyCostLabelValue record={monthlyCostLabel} /> },
            { key: 'plan', label: '特殊计划', children: renderSpecialPlans(member.special_plans, member.special_plan) },
          ]}
        />
      </section>
    </div>
  </div>;
}

export function ProjectPersonProfile({ projectId, member }: ProfileProps) {
  const isLinkedPerson = /^person:([1-9]\d*)$/.test(member.key);
  if (!isLinkedPerson) {
    return <UnlinkedProfileContent member={member} monthlyCostLabel={member.monthly_cost_label} />;
  }
  return <LinkedPersonProfile projectId={projectId} member={member} />;
}

function LinkedPersonProfile({ projectId, member }: ProfileProps) {
  const state = useResource(
    useCallback((signal: AbortSignal) => api.projectPersonnelProfile(projectId, member.key, signal), [projectId, member.key]),
    { refreshOnPermissionsChanged: true },
  );
  const profile = state.data;
  if (!profile) {
    return <>
      <ResourceState error={state.error} reload={state.reload} />
      {state.error && <UnlinkedProfileContent member={member} monthlyCostLabel={member.monthly_cost_label} />}
    </>;
  }

  if (!profile.has_master_profile) {
    return <UnlinkedProfileContent member={member} monthlyCostLabel={profile.monthly_cost_label ?? member.monthly_cost_label} />;
  }

  const background = profile.background;
  const hasMarkers = Boolean(profile.training_stage || profile.onboarding_anomalies?.length);
  const costLabel = profile.monthly_cost_label ?? member.monthly_cost_label;

  return <div className="project-person-profile">
    <Typography.Paragraph className="project-person-profile__header">
      <Space wrap>
        <span>工号 {profile.employee_no || '未匹配'}</span>
        {renderMemberIdentity(profile.member_type, profile.identity_status)}
        {profile.employment_status && <EnumTag domain="employment" value={profile.employment_status} />}
        {hasMarkers && <PersonnelMarkers row={{
          training_stage: profile.training_stage,
          onboarding_anomalies: profile.onboarding_anomalies,
          special_plans: [],
        }} />}
      </Space>
    </Typography.Paragraph>
    <Descriptions
      className="person-detail__assignment"
      size="small"
      column={{ xs: 1, sm: 2 }}
      items={[
        { key: 'department', label: '部门', children: profile.department_name || '—' },
        { key: 'position', label: '岗位', children: profile.position_name || profile.position || '—' },
        { key: 'location', label: '工作地点', children: profile.work_location_name || '—' },
        { key: 'manager', label: '直属经理', children: profile.manager_name || '—' },
      ]}
    />
    <Tabs
      defaultActiveKey="overview"
      items={[
        {
          key: 'overview',
          label: '用人概览',
          children: <div className="project-person-profile__sections">
            <ProjectParticipationSection
              roles={profile.roles}
              workTypes={profile.work_types}
              sources={profile.sources}
              relationState={profile.relation_review_state}
              firstWorkDate={profile.first_work_date}
              lastWorkDate={profile.last_work_date}
              onboardingContractStatus={profile.onboarding_contract_status}
            />
            <section className="project-person-profile__section">
              <Descriptions
                title="岗位与用工信息"
                className="person-detail__basic"
                size="small"
                layout="horizontal"
                column={{ xs: 1, sm: 2, lg: 3 }}
                items={[
                  { key: 'identity', label: '人员身份', children: (member.member_type === 'EXTERNAL' ? '外部' : '内部') + ((profile.roster_is_part_time ?? member.roster_is_part_time) ? ' · 兼职' : '') },
                  { key: 'gender', label: '性别', children: profile.gender || '—' },
                  { key: 'cost-label', label: '人员成本级别', children: <MonthlyCostLabelValue record={costLabel} /> },
                  { key: 'level', label: '职级', children: profile.job_level || '—' },
                  {
                    key: 'employment-type',
                    label: '用工类型',
                    children: (profile.roster_is_part_time ?? member.roster_is_part_time)
                      ? '—'
                      : (profile.roster_employment_type ?? member.roster_employment_type ?? (profile.employment_type === 'PART_TIME' ? '' : employmentTypeLabel(profile.employment_type))) || '—',
                  },
                  { key: 'stage', label: '人员阶段', children: <PersonnelStage value={profile.personnel_stage} /> },
                  { key: 'special-plans', label: '特殊计划', children: renderSpecialPlans(profile.special_plans, member.special_plan) },
                  { key: 'hire-date', label: '入职日期', children: profile.hire_date || '—' },
                  { key: 'on-duty', label: '在岗时长', children: profile.on_duty_days == null ? '—' : `${profile.on_duty_days} 天` },
                  {
                    key: 'company-account',
                    label: '企业飞书账号',
                    children: renderCompanyFeishuAccount(profile.company_feishu_account, profile.company_feishu_account_conflict),
                  },
                  { key: 'work-email', label: '工作邮箱', children: profile.work_email || '—' },
                ]}
              />
            </section>
          </div>,
        },
        {
          key: 'background',
          label: '能力与背景',
          children: <div className="project-person-profile__sections">
            <section className="project-person-profile__section">
              <Descriptions
                title="教育背景"
                className="person-detail__basic"
                size="small"
                layout="horizontal"
                column={{ xs: 1, sm: 2, lg: 3 }}
                items={[
                  { key: 'education', label: '学历', children: background?.education || '—' },
                  { key: 'institution-tier', label: '院校等级', children: background?.institution_tier || '—' },
                  { key: 'school', label: '学校', children: background?.school || '—' },
                  { key: 'major', label: '专业', children: background?.major || '—' },
                  { key: 'major-type', label: '专业类型', children: background?.major_type || '—' },
                  { key: 'graduation', label: '毕业年月', children: background?.graduation || '—' },
                  {
                    key: 'education-attachments',
                    label: '学历证明附件',
                    span: 'filled',
                    children: renderEducationAttachments(background?.education_attachments),
                  },
                ]}
              />
            </section>
            <section className="project-person-profile__section">
              <Descriptions
                title="能力与经历"
                className="person-detail__basic"
                size="small"
                layout="horizontal"
                column={{ xs: 1, sm: 2 }}
                items={[
                  { key: 'english', label: '英语水平', children: background?.english || '—' },
                  { key: 'ability-tags', label: '能力标签', children: background?.ability_tags || '—' },
                  { key: 'work-experience', label: '工作经历', span: 'filled', children: background?.work_experience_summary || '—' },
                  { key: 'resume-supplement', label: '简历补充', span: 'filled', children: background?.resume_supplement || '—' },
                ]}
              />
            </section>
          </div>,
        },
      ]}
    />
  </div>;
}
