import { useCallback, type ReactNode } from 'react';
import { Space, Tabs, Typography } from 'antd';
import { api, type Capabilities } from '../api';
import { ResourceState } from '../ResourceState';
import { hasBusinessAccess } from '../permissions';
import { useResource } from '../useResource';
import { hrApi } from '../../hr/api';
import { canReadPersonDetail } from '../../hr/permissions';
import { EnumTag } from '../../../shared/presentation/EnumTag';
import { PersonAssignmentSummary } from '../../hr/PersonAssignmentSummary';
import { PersonBasicPanel } from '../../hr/PersonBasicPanel';
import { MonthlyCostLabelValue, type MonthlyCostLabelDisplay } from '../../hr/MonthlyCostLabel';
import { PersonDossierPanel } from '../../hr/PersonDossierPanel';
import { PersonRecruitmentPanel } from '../../hr/PersonSourcePanels';
import '../../hr/person-detail.css';

type ProfileProps = {
  personId: number;
  monthlyCostLabel?: MonthlyCostLabelDisplay;
  navigate?: (path: string) => void;
  projectSummary: ReactNode;
};

export function ProjectPersonProfile(props: ProfileProps) {
  const access = useResource(api.capabilities, { refreshOnPermissionsChanged: true });
  if (!access.data) return <><ResourceState error={access.error} reload={access.reload} />{access.error && props.projectSummary}</>;
  if (!canReadPersonDetail(access.data)) return <>
    <Typography.Paragraph type="secondary">当前权限可查看以下项目资料。</Typography.Paragraph>
    {props.projectSummary}
  </>;
  return <AuthorizedProfile {...props} capabilities={access.data} />;
}

function AuthorizedProfile({ personId, monthlyCostLabel, capabilities, navigate, projectSummary }: ProfileProps & { capabilities: Capabilities }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.person(personId, signal), [personId]),
    { refreshOnPermissionsChanged: true });
  const row = state.data;
  if (!row) return <><ResourceState error={state.error} reload={state.reload} />{state.error && projectSummary}</>;

  return <>
    <Typography.Paragraph><Space>
      <span>工号 {row.employee_no ?? '未匹配'}</span>
      <EnumTag domain="employment" value={row.employment_status} />
    </Space></Typography.Paragraph>
    <PersonAssignmentSummary row={row} />
    <Tabs defaultActiveKey="basic" items={[
      { key: 'basic', label: '基本资料', children: <>
        <PersonBasicPanel row={row} monthlyCostLabel={<MonthlyCostLabelValue record={row.monthly_cost_label ?? monthlyCostLabel} />} />
        <details className="project-person-profile__details"><summary>查看项目参与信息</summary>{projectSummary}</details>
      </> },
      { key: 'dossier', label: '人员档案', children: <PersonDossierPanel projectView
        source={row.feishu_source} dossier={row.dossier ?? { state: 'NOT_CONNECTED', attachment_fields: [], approval_attachments: [], approved_info_review_required: false }}
        canViewSensitive={hasBusinessAccess(capabilities, 'hr.view_person_sensitive_profile')}
        canViewAttachments={hasBusinessAccess(capabilities, 'hr.view_person_material_attachments')} /> },
      ...(hasBusinessAccess(capabilities, 'hr.view_onboarding_cases') ? [{
        key: 'recruitment', label: '招聘来源',
        children: <PersonRecruitmentPanel personId={personId} source={row.feishu_source} navigate={navigate} readOnly />,
      }] : []),
    ]} />
  </>;
}
