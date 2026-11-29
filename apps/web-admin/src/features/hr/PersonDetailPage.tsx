import { Component, useCallback, useState, type ReactNode } from 'react';
import { DetailPageHeader } from '@mmos/ui';
import { Alert, Descriptions, Table, Tabs, Tag, Typography } from 'antd';
import { api, type Capabilities, type Schema } from '../projects/api';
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
import { PersonContractsPanel } from './PersonContractsPanel';
import { PersonDossierPanel } from './PersonDossierPanel';
import { PersonBankPanel, PersonBenefitsPanel } from './PersonBenefitsPanel';
import { PersonProjectsPanel } from './PersonProjectsPanel';
import { PersonAttendancePanel, PersonFeishuSourcePanel, PersonRecruitmentPanel } from './PersonSourcePanels';
import { personnelSourceValue } from './personnelSourceValues';
import { HistoricalAssignments } from './HistoricalAssignments';

const personTypeLabels: Record<string, string> = {
  EMPLOYEE: '员工', INTERNAL: '内部人员', EXTERNAL: '外部人员',
};

class PersonDetailTabBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed
      ? <Alert type="error" showIcon title="当前页签加载失败" description="部分历史资料缺少字段或来源暂不可用，请刷新后重试。" />
      : this.props.children;
  }
}

const assignmentStatusLabels: Record<Schema['PersonDetail']['assignment_status'], string> = {
  VALID: '已核验',
  PERSON_INELIGIBLE: '人员状态待核对',
  COMPANY_UNCONFIRMED: '公司待核对',
  NO_CURRENT_ASSIGNMENT: '暂无当前任职',
  ASSIGNMENT_CONFLICT: '任职关系冲突',
  PROJECTION_CONFLICT: '投影结果冲突',
  STRUCTURE_INVALID: '组织结构待核对',
  READ_CHANGED: '读取期间发生变化',
};

function assignmentStatusTag(status?: Schema['PersonDetail']['assignment_status']) {
  const label = status ? assignmentStatusLabels[status] : '待核对';
  return <Tag color={status === 'VALID' ? 'green' : undefined}>{label}</Tag>;
}

function AssignmentHistory({ personId, navigate }: { personId: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.assignmentHistory(personId, signal), [personId]), { refreshOnPermissionsChanged: true });
  return !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table bordered rowKey="assignment_id" pagination={{ pageSize: 10, showSizeChanger: false, hideOnSinglePage: true }} dataSource={state.data.items} scroll={{ x: 1100 }} columns={[
    { title: '生效日期', dataIndex: 'effective_from' }, { title: '结束日期', dataIndex: 'effective_to', render: formatAssignmentEndDate },
    ...[{ title: '公司', dataIndex: 'company_name_snapshot' }, { title: '部门', dataIndex: 'department_name_snapshot' }, { title: '职位', dataIndex: 'position_name_snapshot' }, { title: '工作地点', dataIndex: 'work_location_name_snapshot' }, { title: '主管', dataIndex: 'manager_name_snapshot' }].map(column => ({ ...column, render: (value: string | null) => value ?? '—' })),
    { title: '任职状态', dataIndex: 'status', render: (value: string | null) => value === 'ACTIVE' ? '当前任职' : value === 'CLOSED' ? '历史任职' : value ?? '待核对' },
    { title: '变更依据', dataIndex: 'change_reason', render: (value: string | null) => value || '未记录' },
    { title: '记录时间', dataIndex: 'created_at', render: formatDateTime },
    { title: '来源', render: (_: unknown, row: { source_change_id?: number | null }) => row.source_change_id ? <Typography.Link onClick={() => navigate(`/personnel-changes/${row.source_change_id}`)}>查看人事变动</Typography.Link> : '历史来源未采集' },
  ]} />;
}
export function PersonDetailPage({ id, capabilities, navigate }: { id: number; capabilities: Capabilities; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.person(id, signal), [id]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const [identityRevision, setIdentityRevision] = useState(0);
  const row = state.data;
  const dossier: Schema['PersonDossier'] = row?.dossier ?? { state: 'NOT_CONNECTED', attachment_fields: [], approval_attachments: [], approved_info_review_required: false };
  const source = row?.feishu_source;
  const companyAccountValues = [...new Set(['工作号', '飞书账号'].map(name => personnelSourceValue(source, name)).filter(Boolean))];
  const history = hasBusinessAccess(capabilities, 'hr.view_assignment_history');
  const change = hasBusinessAccess(capabilities, 'hr.change_primary_assignment');
  const readHistoricalContracts = hasBusinessAccess(capabilities, 'hr.view_employmentcontract');
  const readOnboardingCases = hasBusinessAccess(capabilities, 'hr.view_onboarding_cases');
  const readSensitiveDossier = hasBusinessAccess(capabilities, 'hr.view_person_sensitive_profile');
  const readDossierAttachments = hasBusinessAccess(capabilities, 'hr.view_person_material_attachments');
  const readApprovalRecords = canReadApprovals(capabilities);
  const [selectedTab, setSelectedTab] = useState('basic');
  const tabs = [
    { key: 'basic', label: '基本资料', children: <Descriptions column={{ xs: 1, sm: 2, lg: 3 }} layout="vertical" items={row ? [
      { key: 'gender', label: '性别', children: dossier.values?.gender ?? personnelSourceValue(source, '性别') ?? '暂无资料' },
      { key: 'phone', label: '联系电话', children: dossier.values?.phone ?? personnelSourceValue(source, '联系电话') ?? '暂无资料' },
      { key: 'email', label: '邮箱', children: personnelSourceValue(source, '邮箱') ?? '暂无资料' },
      { key: 'company-account', label: '企业飞书账号', children: companyAccountValues.length > 1
        ? <>{companyAccountValues.join(' / ')} <Tag color="orange">来源待核对</Tag></>
        : companyAccountValues[0] ?? '暂无资料' },
      { key: 'personal-account', label: '个人飞书账号', children: personnelSourceValue(source, '个人飞书帐号') ?? '暂无资料' },
      { key: 'hire', label: '入职日期', children: row.hire_date ?? '—' },
      { key: 'probation-start', label: '试用期开始日期', children: row.probation_start_date ?? '待核对' },
      { key: 'first-work', label: '首次参加工作日期', children: row.first_work_date ?? '待核对' },
      { key: 'special-plans', label: '特殊计划', children: row.special_plans?.length ? row.special_plans.map(plan => <Tag key={plan}>{plan}</Tag>) : '暂无已确认计划' },
      { key: 'on-duty', label: '在岗时长', children: row.on_duty_days == null ? '待核实' : `${row.on_duty_days} 天` },
      { key: 'person-type', label: '人员类型', children: row.person_type ? personTypeLabels[row.person_type] ?? row.person_type : '待核对' },
      { key: 'type', label: '用工类型', children: row.employment_type || '—' },
      { key: 'level', label: '职级', children: row.job_level || '—' },
      { key: 'probation', label: '试用阶段', children: <EnumTag domain="probation" value={row.probation_status} /> },
      { key: 'stage', label: '人员阶段', children: <PersonnelStage value={row.personnel_stage} /> },
      { key: 'contract', label: '入职异常', children: <OnboardingContractStatus value={row.onboarding_contract_status} /> },
      { key: 'conversion', label: '转正日期', children: row.conversion_date ?? '—' },
      { key: 'status', label: '档案状态', children: <EnumTag domain="person" value={row.status} /> },
      { key: 'created', label: '建档时间', children: <Typography.Text type="secondary">{formatDateTime(row.created_at)}</Typography.Text> },
    ] : []} /> },
    ...(dossier ? [{ key: 'dossier', label: '人员档案', children: <PersonDossierPanel dossier={dossier} source={source}
      canViewSensitive={readSensitiveDossier} canViewAttachments={readDossierAttachments} /> }] : []),
    ...(row && hasBusinessAccess(capabilities, 'annotation.view_project') ? [{ key: 'projects', label: '项目关联', children: <PersonProjectsPanel projects={row.projects ?? []} /> }] : []),
    ...(hasBusinessAccess(capabilities, 'annotation.view_bank_accounts') ? [{ key: 'bank', label: '银行资料', children: <PersonBankPanel data={row?.benefits} /> }] : []),
    ...(hasBusinessAccess(capabilities, 'payroll.view_current_position_costs') ? [{ key: 'benefits', label: '薪资与保障', children: <PersonBenefitsPanel data={row?.benefits} source={source} /> }] : []),
    ...(hasBusinessAccess(capabilities, 'hr.edit_person') && hasBusinessAccess(capabilities, 'organization.view_work_locations') ? [{ key: 'onboarding-location', label: '入职地点', children: <OnboardingLocationPanel key={id} personId={id} onApplied={state.reload} navigate={navigate} /> }] : []),
    ...(history ? [{ key: 'assignments', label: '任职记录', children: <>
      <AssignmentHistory key={row?.assignment_version} personId={id} navigate={navigate} />
      <HistoricalAssignments personId={id} canImport={hasBusinessAccess(capabilities, 'hr.import_assignment_history')} onSaved={state.reload} />
    </> }] : []),
    ...(readApprovalRecords ? [{ key: 'approvals', label: '关联审批', children: <ApprovalListPage key={identityRevision} embedded personId={id} navigate={navigate} /> }] : []),
    ...(canReadChanges(capabilities) ? [{ key: 'changes', label: '人事变动', children: <PersonnelChangesPage personId={id} navigate={navigate} capabilities={capabilities} /> }] : []),
    ...(readOnboardingCases || readHistoricalContracts ? [{
      key: 'contracts', label: '合同管理', children: <PersonContractsPanel key={id} personId={id}
        readOnboarding={readOnboardingCases} readHistorical={readHistoricalContracts} />,
    }] : []),
    {
      key: 'attendance', label: '飞书出勤记录',
      children: <PersonAttendancePanel key={id} personId={id} canReadApprovalRecords={readApprovalRecords} navigate={navigate} />,
    },
    ...(readOnboardingCases ? [{
      key: 'recruitment', label: '招聘来源', children: <PersonRecruitmentPanel personId={id} source={source} navigate={navigate} />,
    }] : []),
    ...(row?.feishu_source ? [{
      key: 'feishu-source', label: '飞书来源',
      children: <PersonFeishuSourcePanel personId={id} source={row.feishu_source} reload={state.reload} />,
    }] : []),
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
          { key: 'assignment-status', label: '任职字段状态', children: assignmentStatusTag(row.assignment_status) },
          { key: 'company', label: '公司', children: row.current_company?.name ?? '未确认' },
          { key: 'department', label: '部门', children: row.current_department?.name ?? '未分配' },
          { key: 'position', label: '岗位', children: row.current_position?.name ?? '未分配' },
          { key: 'location', label: '工作地点', children: row.current_work_location?.name ?? '未指定' },
          { key: 'manager', label: '直属经理', children: row.current_manager?.name ?? '未分配' },
        ]} />
        {row.assignment_issue && <Alert className="person-detail__issue" type="warning" showIcon title="当前任职需核实" description={row.assignment_issue} />}
        <PersonDetailTabBoundary><Tabs activeKey={tabs.some(tab => tab.key === selectedTab) ? selectedTab : 'basic'} onChange={setSelectedTab} items={tabs} /></PersonDetailTabBoundary>
      </section>
    </>}
  </div>;
}
