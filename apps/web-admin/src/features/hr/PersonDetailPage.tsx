import { Component, useCallback, useState, type ReactNode } from 'react';
import { ClampedCellText, DetailPageHeader } from '@mmos/ui';
import { Alert, Spin, Table, Tabs, Typography } from 'antd';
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
import { PersonAssignmentSummary } from './PersonAssignmentSummary';
import { PersonBasicPanel } from './PersonBasicPanel';
import { MonthlyCostLabel } from './MonthlyCostLabel';
import { OnboardingLocationPanel } from './OnboardingLocationPanel';
import { canReadApprovals, canReadChanges } from './permissions';
import { canReadLinks } from '../person-links/permissions';
import './person-detail.css';
import { PersonIdentityPanel } from '../person-links/PersonIdentityPanel';
import { PersonContractsPanel } from './PersonContractsPanel';
import { PersonDossierPanel } from './PersonDossierPanel';
import { PersonBankPanel, PersonBenefitsPanel } from './PersonBenefitsPanel';
import { CoveragePersonPanel } from '../payroll/coverage/CoveragePersonPanel';
import { canChangePayrollBankCard, canViewSalaryProfiles, canViewSocialSecurity } from '../payroll/access';
import { PersonManagerHistory, PersonProjectsPanel } from './PersonProjectsPanel';
import { PersonAttendancePanel, PersonFeishuSourcePanel, PersonRecruitmentPanel } from './PersonSourcePanels';
import { HistoricalAssignments } from './HistoricalAssignments';
import type { PersonAttendanceViewState } from './PersonAttendanceRecords';
import { useReturnOrigin, type ReturnOrigin } from '../../shared/navigation/pilotNavigation';
import { usePersistedEntityState } from '../../shared/navigation/usePersistedState';

type SourceIdentitySubTab = 'recruitment' | 'feishu-source' | 'identity' | 'onboarding-location';

type PersonDetailViewState = {
  tab: string;
  sourceSubTab?: SourceIdentitySubTab;
  attendance?: PersonAttendanceViewState;
};

const SOURCE_IDENTITY_SUB_TABS = new Set<SourceIdentitySubTab>(['recruitment', 'feishu-source', 'identity', 'onboarding-location']);
const DEFAULT_PERSON_DETAIL_STATE: PersonDetailViewState = { tab: 'basic' };

function normalizePersonDetailState(raw: unknown, fallback: PersonDetailViewState): PersonDetailViewState {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Partial<PersonDetailViewState>;
  const rawTab = typeof candidate.tab === 'string' && candidate.tab ? candidate.tab : fallback.tab;
  const isLegacySub = SOURCE_IDENTITY_SUB_TABS.has(rawTab as SourceIdentitySubTab);
  const subFromField =
    typeof candidate.sourceSubTab === 'string' && SOURCE_IDENTITY_SUB_TABS.has(candidate.sourceSubTab as SourceIdentitySubTab)
      ? (candidate.sourceSubTab as SourceIdentitySubTab)
      : undefined;
  return {
    tab: isLegacySub ? 'source-identity' : rawTab,
    sourceSubTab: isLegacySub ? (rawTab as SourceIdentitySubTab) : subFromField,
    attendance: candidate.attendance && typeof candidate.attendance === 'object' ? candidate.attendance : undefined,
  };
}

function resolvePersonBackTarget(origin: ReturnOrigin | undefined): { label: string; path: string } {
  if (origin) {
    if (origin.pathname === '/project-people') return { label: '返回在项人员', path: origin.path };
    if (origin.pathname === '/project-intern-pool') return { label: '返回可用人员', path: origin.path };
    if (origin.pathname.startsWith('/hr-approvals/')) return { label: '返回审批详情', path: origin.path };
    if (/^\/personnel-changes\/[1-9]\d*$/.test(origin.pathname)) return { label: '返回人事异动', path: origin.path };
    if (origin.pathname === '/hr/onboarding' || /^\/hr\/onboarding\/[1-9]\d*$/.test(origin.pathname)) {
      return { label: '返回入职清单', path: '/hr/onboarding' };
    }
    if (/^\/hr\/candidates\/[1-9]\d*$/.test(origin.pathname)) return { label: '返回候选人详情', path: origin.path };
    if (origin.pathname === '/directory-sync') return { label: '返回飞书同步中心', path: '/directory-sync' };
  }
  return { label: '返回人员主库', path: '/people' };
}

class PersonDetailTabBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed
      ? <Alert type="error" showIcon title="当前页签加载失败" description="部分历史资料缺少字段或来源暂不可用，请刷新后重试。" />
      : this.props.children;
  }
}

function AssignmentHistory({ personId, navigate }: { personId: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.assignmentHistory(personId, signal), [personId]), { refreshOnPermissionsChanged: true });
  return !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table bordered rowKey="assignment_id" pagination={{ pageSize: 10, showSizeChanger: false, hideOnSinglePage: true }} dataSource={state.data.items} scroll={{ x: 1100 }} columns={[
    { title: '生效日期', dataIndex: 'effective_from' }, { title: '结束日期', dataIndex: 'effective_to', render: formatAssignmentEndDate },
    ...[{ title: '公司', dataIndex: 'company_name_snapshot' }, { title: '部门', dataIndex: 'department_name_snapshot' }, { title: '职位', dataIndex: 'position_name_snapshot' }, { title: '工作地点', dataIndex: 'work_location_name_snapshot' }, { title: '主管', dataIndex: 'manager_name_snapshot' }].map(column => ({ ...column, render: (value: string | null) => value ?? '—' })),
    { title: '任职状态', dataIndex: 'status', render: (value: string | null) => value === 'ACTIVE' ? '当前任职' : value === 'CLOSED' ? '历史任职' : value ?? '待核对' },
    { title: '变更依据', dataIndex: 'change_reason', width: 220, render: (value: string | null) => <ClampedCellText text={value} emptyText="未记录" /> },
    { title: '记录时间', dataIndex: 'created_at', render: formatDateTime },
    { title: '来源', render: (_: unknown, row: { source_change_id?: number | null }) => row.source_change_id ? <Typography.Link onClick={() => navigate(`/personnel-changes/${row.source_change_id}`)}>查看人事变动</Typography.Link> : '历史来源未采集' },
  ]} />;
}
export function PersonDetailPage({ id, capabilities, navigate }: { id: number; capabilities: Capabilities; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.person(id, signal), [id]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, resetKey: id });
  const [identityRevision, setIdentityRevision] = useState(0);
  // Keep independent tabs mounted during a reload, but render only fresh detail fields.
  const hasCurrentPerson = state.data?.person_id === id;
  const row = hasCurrentPerson && !state.loading ? state.data : undefined;
  const dossier: Schema['PersonDossier'] = row?.dossier ?? { state: 'NOT_CONNECTED', attachment_fields: [], approval_attachments: [], approved_info_review_required: false };
  const source = row?.feishu_source;
  const history = hasBusinessAccess(capabilities, 'hr.view_assignment_history');
  const change = hasBusinessAccess(capabilities, 'hr.change_primary_assignment');
  const readHistoricalContracts = hasBusinessAccess(capabilities, 'hr.view_employmentcontract');
  const readOnboardingCases = hasBusinessAccess(capabilities, 'hr.view_onboarding_cases');
  const readCandidates = hasBusinessAccess(capabilities, 'hr.view_onboarding_candidates');
  const readSensitiveDossier = hasBusinessAccess(capabilities, 'hr.view_person_sensitive_profile');
  const readDossierAttachments = hasBusinessAccess(capabilities, 'hr.view_person_material_attachments');
  const readApprovalRecords = canReadApprovals(capabilities);
  const canChangePayrollCard = canChangePayrollBankCard(capabilities);
  const canViewPayrollProfile = canViewSalaryProfiles(capabilities);
  const canViewSocial = canViewSocialSecurity(capabilities);
  const [viewState, setViewState] = usePersistedEntityState<PersonDetailViewState>(
    'detail.person',
    id,
    DEFAULT_PERSON_DETAIL_STATE,
    { normalize: normalizePersonDetailState },
  );
  const selectedTab = SOURCE_IDENTITY_SUB_TABS.has(viewState.tab as SourceIdentitySubTab)
    ? 'source-identity'
    : viewState.tab;
  const setSourceSubTab = useCallback(
    (nextSub: string) => {
      if (!SOURCE_IDENTITY_SUB_TABS.has(nextSub as SourceIdentitySubTab)) return;
      setViewState(prev =>
        prev.sourceSubTab === nextSub ? prev : { ...prev, sourceSubTab: nextSub as SourceIdentitySubTab },
      );
    },
    [setViewState],
  );
  const handleAttendanceChange = useCallback(
    (attendance: PersonAttendanceViewState) => setViewState(prev => ({ ...prev, attendance })),
    [setViewState],
  );
  const backTarget = resolvePersonBackTarget(useReturnOrigin(`person:${id}`));
  const keepingFeishuSourceDuringReload =
    state.loading &&
    hasCurrentPerson &&
    selectedTab === 'source-identity' &&
    viewState.sourceSubTab === 'feishu-source';
  const sourceIdentityItems = [
    ...(readOnboardingCases ? [{
      key: 'recruitment' as const,
      label: '招聘来源',
      children: <PersonRecruitmentPanel personId={id} source={source} navigate={navigate} canViewCandidates={readCandidates} />,
    }] : []),
    ...(row?.feishu_source || keepingFeishuSourceDuringReload ? [{
      key: 'feishu-source' as const,
      label: '飞书来源',
      children: row?.feishu_source
        ? <PersonFeishuSourcePanel personId={id} source={row.feishu_source} reload={state.reload} deny={state.deny} />
        : <Spin />,
    }] : []),
    ...(canReadLinks(capabilities) ? [{
      key: 'identity' as const,
      label: '身份与登录',
      children: <PersonIdentityPanel compact personId={id} capabilities={capabilities} onApplied={() => { state.reload(); setIdentityRevision(value => value + 1); }} />,
    }] : []),
    ...(hasBusinessAccess(capabilities, 'hr.edit_person') && hasBusinessAccess(capabilities, 'organization.view_work_locations') ? [{
      key: 'onboarding-location' as const,
      label: '入职地点',
      children: <OnboardingLocationPanel key={id} personId={id} onApplied={state.reload} navigate={navigate} />,
    }] : []),
  ];
  const firstSourceSubTab = sourceIdentityItems[0]?.key;
  const availableSourceSubTabs = sourceIdentityItems.map(item => item.key).join(',');
  const setSelectedTab = useCallback(
    (nextTab: string) =>
      setViewState(prev => {
        if (nextTab === 'source-identity') {
          const validKeys = availableSourceSubTabs ? availableSourceSubTabs.split(',') : [];
          const nextSub =
            prev.sourceSubTab && validKeys.includes(prev.sourceSubTab)
              ? prev.sourceSubTab
              : firstSourceSubTab;
          return prev.tab === nextTab && prev.sourceSubTab === nextSub
            ? prev
            : { ...prev, tab: nextTab, sourceSubTab: nextSub };
        }
        return prev.tab === nextTab ? prev : { ...prev, tab: nextTab };
      }),
    [availableSourceSubTabs, firstSourceSubTab, setViewState],
  );
  const activeSourceSubTab = viewState.sourceSubTab
    ? (sourceIdentityItems.some(item => item.key === viewState.sourceSubTab) ? viewState.sourceSubTab : undefined)
    : firstSourceSubTab;
  const hasExplicitMissingSubTab = selectedTab === 'source-identity' && !activeSourceSubTab;
  const tabs = [
    { key: 'basic', label: '基本资料', children: row && <PersonBasicPanel row={row} monthlyCostLabel={row.monthly_cost_label &&
      <MonthlyCostLabel key={`${id}-${row.monthly_cost_label.version}`} personId={id} personName={row.name} record={row.monthly_cost_label}
        options={row.monthly_cost_label_options ?? []} editable={!!row.can_edit_monthly_cost_label} showTimeline reload={state.reload} deny={state.deny} />} /> },
    { key: 'dossier', label: '人员档案', children: row && <PersonDossierPanel
      key={id}
      personId={id}
      active={selectedTab === 'dossier'}
      dossier={dossier}
      source={source}
      canViewSensitive={readSensitiveDossier}
      canViewAttachments={readDossierAttachments}
      navigate={navigate}
    /> },
    ...(row && hasBusinessAccess(capabilities, 'annotation.view_project') ? [{ key: 'projects', label: '项目关联', children: <PersonProjectsPanel projects={row.projects ?? []} /> }] : []),
    ...(row?.project_manager_history != null && hasBusinessAccess(capabilities, 'annotation.read_personnel_schedule') ? [{
      key: 'manager-history', label: '项目经理履历', children: <PersonManagerHistory entries={row.project_manager_history} />,
    }] : []),
    ...(row && (row.benefits?.bank_accounts != null || canChangePayrollCard) ? [{
      key: 'bank',
      label: '银行资料',
      children: <PersonBankPanel
        key={id}
        active={selectedTab === 'bank'}
        data={row.benefits}
        personId={id}
        personName={row.name}
        canChangePayrollCard={canChangePayrollCard}
        canViewBankDetails={hasBusinessAccess(capabilities, 'hr.view_person_bank_details')}
        onCardSwitched={state.reload}
      />,
    }] : []),
    ...(row && (row.benefits?.benefits != null || canViewPayrollProfile || canViewSocial || capabilities.operations?.['payroll.view_housing_fund']) ? [{
      key: 'benefits',
      label: '薪资与保障',
      children: <><PersonBenefitsPanel
        data={row.benefits}
        source={source}
        personId={id}
        personSearchKey={row.employee_no || row.name}
        canViewPayrollProfile={canViewPayrollProfile}
        canViewLegacySalary={row.benefits?.benefits != null}
        canViewSocialSecurity={canViewSocial}
        navigate={navigate}
      />{capabilities.operations?.['payroll.view_housing_fund'] === true && <CoveragePersonPanel key={id} personId={id} />}</>,
    }] : []),
    ...(history ? [{ key: 'assignments', label: '任职记录', children: <>
      <AssignmentHistory key={row?.assignment_version} personId={id} navigate={navigate} />
      <HistoricalAssignments personId={id} canImport={hasBusinessAccess(capabilities, 'hr.import_assignment_history')} onSaved={state.reload} />
    </> }] : []),
    ...(readApprovalRecords ? [{ key: 'approvals', label: '关联审批', children: <ApprovalListPage key={identityRevision} embedded personId={id} navigate={navigate} /> }] : []),
    ...(canReadChanges(capabilities) ? [{ key: 'changes', label: '人事变动', children: <PersonnelChangesPage embedded personId={id} navigate={navigate} capabilities={capabilities} /> }] : []),
    ...(readOnboardingCases ||
    readHistoricalContracts ||
    hasBusinessAccess(capabilities, 'hr.issue_certificates') ||
    hasBusinessAccess(capabilities, 'hr.manage_school_documents') ? [{
      key: 'contracts', label: '合同管理', children: <PersonContractsPanel key={id} personId={id}
        readOnboarding={readOnboardingCases}
        readHistorical={readHistoricalContracts}
        readCertificates={
          hasBusinessAccess(capabilities, 'hr.issue_certificates') ||
          readHistoricalContracts
        }
        readSchoolDocuments={
          hasBusinessAccess(capabilities, 'hr.manage_school_documents') ||
          readHistoricalContracts
        } />,
    }] : []),
    {
      key: 'attendance', label: '飞书出勤记录',
      children: <PersonAttendancePanel key={id} personId={id} canReadApprovalRecords={readApprovalRecords} navigate={navigate} attendanceState={viewState.attendance} onAttendanceChange={handleAttendanceChange} />,
    },
    ...(sourceIdentityItems.length > 0 ? [{
      key: 'source-identity',
      label: '来源与身份',
      children: activeSourceSubTab ? (
        <Tabs
          type="card"
          size="small"
          activeKey={activeSourceSubTab}
          onChange={setSourceSubTab}
          items={sourceIdentityItems}
        />
      ) : null,
    }] : []),
  ];
  return <div className="person-detail">
    <DetailPageHeader
      className="person-detail__header"
      title={row?.name ?? '人员详情'}
      back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
      status={row && <EnumTag domain="employment" value={row.employment_status} />}
      description={row && <div className="person-detail__number"><span>工号</span> <Typography.Text copyable={row.employee_no ? { text: row.employee_no } : false}>{row.employee_no ?? '未匹配'}</Typography.Text></div>}
      actions={row && (history || change) && <AssignmentButton person={{ id: row.person_id, name: row.name }} canHistory={history} canChange={change} onChanged={state.reload} onDenied={state.deny} />}
    />
    {!hasCurrentPerson ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <section className="person-detail__card" aria-label="人员资料">
        {row ? <PersonAssignmentSummary row={row} /> : <ResourceState reload={state.reload} />}
        <PersonDetailTabBoundary><Tabs className="person-detail__tabs" tabBarGutter={16} activeKey={!hasExplicitMissingSubTab && tabs.some(tab => tab.key === selectedTab) ? selectedTab : 'basic'} onChange={setSelectedTab} items={tabs} /></PersonDetailTabBoundary>
      </section>
    </>}
  </div>;
}
