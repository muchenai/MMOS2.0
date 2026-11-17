import { useCallback, useState } from 'react';
import { DetailPageHeader } from '@mmos/ui';
import { Alert, Descriptions, Table, Tabs, Typography } from 'antd';
import { api, type Capabilities } from '../projects/api';
import { hasBusinessAccess } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { AssignmentButton } from '../projects/AssignmentButton';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { formatAssignmentEndDate, formatDateTime } from '../../shared/presentation/dateTime';
import { hrApi } from './api';
import { ApprovalListPage } from './ApprovalListPage';
import { PersonnelChangesPage } from './PersonnelChangesPage';
import { OnboardingContractStatus, PersonnelStage } from './PersonnelStatus';
import { OnboardingLocationPanel } from './OnboardingLocationPanel';
import { canReadApprovals, canReadChanges } from './permissions';
import { canReadLinks } from '../person-links/permissions';
import './person-detail.css';
import { PersonIdentityPanel } from '../person-links/PersonIdentityPanel';

function AssignmentHistory({ personId }: { personId: number }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.assignmentHistory(personId, signal), [personId]), { refreshOnPermissionsChanged: true });
  return !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table bordered rowKey="assignment_id" pagination={{ pageSize: 10, showSizeChanger: false, hideOnSinglePage: true }} dataSource={state.data.items} scroll={{ x: 760 }} columns={[
    { title: '生效日期', dataIndex: 'effective_from' }, { title: '结束日期', dataIndex: 'effective_to', render: formatAssignmentEndDate },
    ...[{ title: '公司', dataIndex: 'company_name_snapshot' }, { title: '部门', dataIndex: 'department_name_snapshot' }, { title: '职位', dataIndex: 'position_name_snapshot' }, { title: '工作地点', dataIndex: 'work_location_name_snapshot' }, { title: '主管', dataIndex: 'manager_name_snapshot' }].map(column => ({ ...column, render: (value: string | null) => value ?? '—' })),
  ]} />;
}
export function PersonDetailPage({ id, capabilities, navigate }: { id: number; capabilities: Capabilities; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.person(id, signal), [id]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const [identityRevision, setIdentityRevision] = useState(0);
  const row = state.data;
  const history = hasBusinessAccess(capabilities, 'hr.view_assignment_history');
  const change = hasBusinessAccess(capabilities, 'hr.change_primary_assignment');
  const [selectedTab, setSelectedTab] = useState('basic');
  const tabs = [
    { key: 'basic', label: '基本资料', children: <Descriptions column={{ xs: 1, sm: 2, lg: 3 }} layout="vertical" items={row ? [
      { key: 'hire', label: '入职日期', children: row.hire_date ?? '—' },
      { key: 'type', label: '用工类型', children: row.employment_type || '—' },
      { key: 'level', label: '职级', children: row.job_level || '—' },
      { key: 'stage', label: '人员阶段', children: <PersonnelStage value={row.personnel_stage} /> },
      { key: 'contract', label: '入职异常', children: <OnboardingContractStatus value={row.onboarding_contract_status} /> },
      { key: 'conversion', label: '转正日期', children: row.conversion_date ?? '—' },
      { key: 'status', label: '档案状态', children: <EnumTag domain="person" value={row.status} /> },
      { key: 'created', label: '建档时间', children: <Typography.Text type="secondary">{formatDateTime(row.created_at)}</Typography.Text> },
    ] : []} /> },
    ...(hasBusinessAccess(capabilities, 'hr.edit_person') && hasBusinessAccess(capabilities, 'organization.view_work_locations') ? [{ key: 'onboarding-location', label: '入职地点', children: <OnboardingLocationPanel key={id} personId={id} onApplied={state.reload} /> }] : []),
    ...(history ? [{ key: 'assignments', label: '任职记录', children: <AssignmentHistory key={row?.assignment_version} personId={id} /> }] : []),
    ...(canReadApprovals(capabilities) ? [{ key: 'approvals', label: '关联审批', children: <ApprovalListPage key={identityRevision} embedded personId={id} navigate={navigate} /> }] : []),
    ...(canReadChanges(capabilities) ? [{ key: 'changes', label: '人事异动', children: <PersonnelChangesPage embedded personId={id} navigate={navigate} capabilities={capabilities} /> }] : []),
    ...(canReadLinks(capabilities) ? [{ key: 'identity', label: '身份与登录', children: <PersonIdentityPanel compact personId={id} capabilities={capabilities} onApplied={() => { state.reload(); setIdentityRevision(value => value + 1); }} /> }] : []),
  ];
  return <div className="person-detail">
    <DetailPageHeader
      className="person-detail__header"
      title={row?.name ?? '人员详情'}
      back={{ label: '返回人员主库', onClick: () => navigate('/people') }}
      status={row && <EnumTag domain="employment" value={row.employment_status} />}
      description={row && <div className="person-detail__number"><span>工号</span> <Typography.Text copyable={row.employee_no ? { text: row.employee_no } : false}>{row.employee_no ?? '未匹配'}</Typography.Text></div>}
      actions={row && (history || change) && <AssignmentButton person={{ id: row.person_id, name: row.name }} canHistory={history} canChange={change} onChanged={state.reload} onDenied={state.deny} />}
    />
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <section className="person-detail__card" aria-label="人员资料">
        <Descriptions className="person-detail__assignment" column={{ xs: 1, sm: 2, lg: 3 }} items={[
          { key: 'company', label: '公司', children: row.current_company?.name ?? '未确认' },
          { key: 'department', label: '部门', children: row.current_department?.name ?? '未分配' },
          { key: 'position', label: '岗位', children: row.current_position?.name ?? '未分配' },
          { key: 'location', label: '工作地点', children: row.current_work_location?.name ?? '未指定' },
          { key: 'manager', label: '直属经理', children: row.current_manager?.name ?? '未分配' },
        ]} />
        {row.assignment_issue && <Alert className="person-detail__issue" type="warning" showIcon title="当前任职需核实" description={row.assignment_issue} />}
        <Tabs activeKey={tabs.some(tab => tab.key === selectedTab) ? selectedTab : 'basic'} onChange={setSelectedTab} items={tabs} />
      </section>
    </>}
  </div>;
}
