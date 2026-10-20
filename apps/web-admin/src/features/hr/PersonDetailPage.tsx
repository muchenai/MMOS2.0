import { useCallback, useState } from 'react';
import { ObjectDetailPage } from '@mmos/ui';
import { Alert, Button, Descriptions, Table, Typography } from 'antd';
import { api, type Capabilities } from '../projects/api';
import { hasBusinessAccess } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { AssignmentButton } from '../projects/AssignmentButton';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { hrApi } from './api';
import { ApprovalListPage } from './ApprovalListPage';
import { PersonnelChangesPage } from './PersonnelChangesPage';
import { canReadApprovals, canReadChanges } from './permissions';
import { PersonIdentityPanel } from '../person-links/PersonIdentityPanel';

function AssignmentHistory({ personId }: { personId: number }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.assignmentHistory(personId, signal), [personId]), { refreshOnPermissionsChanged: true });
  return !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table bordered rowKey="assignment_id" pagination={false} dataSource={state.data.items} scroll={{ x: 760 }} columns={[
    { title: '生效日期', dataIndex: 'effective_from' }, { title: '结束日期', dataIndex: 'effective_to', render: value => value ?? '当前' },
    ...[{ title: '公司', dataIndex: 'company_name_snapshot' }, { title: '部门', dataIndex: 'department_name_snapshot' }, { title: '职位', dataIndex: 'position_name_snapshot' }, { title: '主管', dataIndex: 'manager_name_snapshot' }].map(column => ({ ...column, render: (value: string | null) => value ?? '历史未采集' })),
  ]} />;
}
export function PersonDetailPage({ id, capabilities, navigate }: { id: number; capabilities: Capabilities; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.person(id, signal), [id]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const [identityRevision, setIdentityRevision] = useState(0);
  const row = state.data;
  const history = hasBusinessAccess(capabilities, 'hr.view_assignment_history');
  const change = hasBusinessAccess(capabilities, 'hr.change_primary_assignment');
  return <div className="hr-detail-page"><ObjectDetailPage title="人员详情" actions={<Button onClick={() => navigate('/people')}>返回人员主库</Button>}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Typography.Title level={2}>基础资料</Typography.Title>
      <Descriptions bordered column={{ xs: 1, md: 2 }} items={[
        { key: 'no', label: '工号', children: row.employee_no ?? '未匹配' }, { key: 'name', label: '姓名', children: row.name },
        { key: 'status', label: '档案状态', children: <EnumTag domain="person" value={row.status} /> }, { key: 'employment', label: '在职状态', children: <EnumTag domain="employment" value={row.employment_status} /> },
        { key: 'probation', label: '试用阶段', children: <EnumTag domain="probation" value={row.probation_status ?? 'UNKNOWN'} /> }, { key: 'conversion', label: '转正日期', children: row.conversion_date ?? '—' },
        { key: 'hire', label: '入职日期', children: row.hire_date ?? '—' }, { key: 'type', label: '用工类型', children: row.employment_type || '—' }, { key: 'level', label: '职级', children: row.job_level || '—' }, { key: 'created', label: '建档时间', children: formatDateTime(row.created_at) },
      ]} />
      <Typography.Title level={2}>当前任职</Typography.Title>
      <Descriptions bordered items={[
        { key: 'company', label: '公司', children: row.current_company?.name ?? '未确认' }, { key: 'department', label: '部门', children: row.current_department?.name ?? '未分配' }, { key: 'position', label: '公司职位', children: row.current_position?.name ?? '未分配' },
      ]} />
      {row.assignment_issue && <Alert type="warning" showIcon title="当前任职需核实" description={row.assignment_issue} />}
      {(history || change) && <AssignmentButton person={{ id: row.person_id, name: row.name }} canHistory={history} canChange={change} onChanged={state.reload} onDenied={state.deny} />}
      <PersonIdentityPanel personId={id} capabilities={capabilities} onApplied={() => { state.reload(); setIdentityRevision(value => value + 1); }} />
      {history && <><Typography.Title level={2}>任职历史</Typography.Title><AssignmentHistory personId={id} /></>}
      {canReadApprovals(capabilities) && <><Typography.Title level={2}>关联审批</Typography.Title><ApprovalListPage key={identityRevision} embedded personId={id} navigate={navigate} /></>}
      {canReadChanges(capabilities) && <><Typography.Title level={2}>人事异动</Typography.Title><PersonnelChangesPage embedded personId={id} navigate={navigate} capabilities={capabilities} /></>}
    </>}
  </ObjectDetailPage></div>;
}
