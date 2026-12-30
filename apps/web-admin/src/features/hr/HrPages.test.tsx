import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { fillDateInput } from '../../test/dateInput';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import BusinessPages from '../projects/BusinessPages';
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import type { Capabilities, Schema } from '../projects/api';
import { buildNavigation } from '../../app/navigation';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import { clearAllPersistedPageStates } from '../../shared/navigation/pageStateStore';
import { ApprovalListPage } from './ApprovalListPage';
import { OfferMaterialsPage } from './OfferMaterialsPage';
import { PersonnelChangesPage } from './PersonnelChangesPage';
import { PersonDetailPage } from './PersonDetailPage';
import { APPROVAL_RETURN_PATH_CHANGED_EVENT, approvalCategoryPath, clearApprovalReturnPath, lastApprovalReturnPath, rememberApprovalReturnPath, type ApprovalDefinition, type ApprovalDirectory } from './approvalSections';

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const approval: Schema['ApprovalDisplayEntry'] = { instance_code: 'instance-A', latest_event_id: 1, serial_number: null, approval_type: 'POSITION_TRANSFER', person_id: null, employee_no: null, person_name: null, feishu_status: 'PENDING', erp_status: 'OBSERVED', metadata_status: 'NOT_READ', metadata_error_code: '', occurred_at: null, received_at: '2026-10-13T00:00:00Z', effective_at: null, personnel_change_ids: [], read_only: true, can_retry_execution: false };
const leaveApproval: Schema['ApprovalDisplayEntry'] = { ...approval, instance_code: 'leave-1', approval_type: 'LEAVE', person_id: 7, employee_no: 'E007', person_name: '合成员工', form_detail: { leave_type: '事假', start_at: '2026-11-20T10:00:00+08:00', end_at: '2026-11-20T19:00:00+08:00', duration: '8', duration_unit: 'HOUR', reason: '家中有事' } };
const person: Schema['PersonDetail'] = { can_edit_monthly_cost_label: false, workExperienceSummary: null, person_id: 7, name: '合成员工', employee_no: 'E007', status: 'ACTIVE', employment_status: 'EMPLOYED', probation_status: 'UNKNOWN', employment_type: '', job_level: '', hire_date: null, conversion_date: null, created_at: '2026-10-13T00:00:00Z', person_type: 'EMPLOYEE', organization_id: null, position_id: null, position_name: null, current_company: null, current_department: null, current_position: null, manager_id: null, assignment_version: 0, assignment_status: 'NO_CURRENT_ASSIGNMENT', assignment_issue: null, dossier: null, benefits: null, projects: [] };
const linkState: Schema['PersonLinkStateOut'] = { state: 'UNLINKED', verified_at: null, reason: '尚未关联', technical: null };
const identity: Schema['PersonLinkPersonOut'] = { person, person_id: 7, name: person.name, employee_no: person.employee_no, company_id: null, links: { login: linkState, hr: linkState }, login_access: 'NOT_PROVISIONED', can_preview: false, can_confirm: false };
const change: Schema['PersonnelChangeEntry'] = { id: 9, person_id: 7, employee_no: 'E007', person_name: '合成员工', change_type: 'ASSIGNMENT', status: 'APPLIED', source_instance_code: null, effective_at: null, applied_at: '2026-10-13T00:00:00Z', created_at: '2026-10-13T00:00:00Z', result_version: 1 };
const summary: Schema['PersonnelChangeSummary'] = { company_id: null, company_name: null, department_id: null, department_name: null, position_id: null, position_name: null, manager_id: null, manager_name: null, employment_status: null, probation_status: null, conversion_date: null };
const capabilities: Capabilities = { ...EMPTY_CAPABILITIES, operations: { 'hr.view_people': true, 'hr.view_assignment_history': true, 'integration.view_approval_events': true, 'integration.view_sync': true } };
const navigate = vi.fn();
const directoryItems: ApprovalDefinition[] = [
  directoryItem('OUTING_REQUEST', '外出申请', 'PENDING'),
  directoryItem('PERSONAL_INFO_CHANGE', '个人信息变更申请', 'PAUSED'),
  directoryItem('BUSINESS_TRIP', '出差申请', 'SUPPORTED', 'BUSINESS_TRIP'),
  directoryItem('SALARY_ADJUSTMENT', '薪资变动审批', 'SUPPORTED', 'SALARY_ADJUSTMENT'),
  directoryItem('POSITION_TRANSFER', '岗位变动申请', 'SUPPORTED', 'POSITION_TRANSFER'),
  directoryItem('PROBATION_CONVERSION', '转正申请', 'SUPPORTED', 'PROBATION_CONVERSION'),
  directoryItem('REMOTE_WORK', '居家办公申请', 'SUPPORTED', 'REMOTE_WORK'),
  directoryItem('RESIGNATION', '离职申请', 'SUPPORTED', 'RESIGNATION'),
];
function directoryItem(
  category: ApprovalDefinition['category'],
  name: string,
  status: ApprovalDefinition['records_status'],
  queryType: ApprovalDefinition['records_query_type'] = null,
): ApprovalDefinition {
  return {
    category, name, route: approvalCategoryPath(category),
    definition_status: status === 'PAUSED' ? 'PENDING' : 'VERIFIED',
    records_status: status, records_query_type: queryType, can_read_records: status === 'SUPPORTED',
    can_create: false, can_handle: false, verified_at: status === 'PAUSED' ? null : '2026-11-18T11:45:51+08:00',
    reason_code: status.toLowerCase(), reason_text: '目录配置提示',
  };
}
const directory: ApprovalDirectory = { data: { items: directoryItems }, reload: vi.fn() };
function rememberedPage(path: string, account = 'a') {
  return <AppProviders><PilotNavigationProvider key={account} path={path}><BusinessPages path={path} capabilities={capabilities} navigate={navigate} userId={1} approvalDirectory={directory} /></PilotNavigationProvider></AppProviders>;
}
function page(path: string, caps: Capabilities = capabilities, approvalDirectory = directory) { return render(<AppProviders><BusinessPages path={path} capabilities={caps} navigate={navigate} userId={1} approvalDirectory={approvalDirectory} /></AppProviders>); }
beforeEach(() => { clearAllPersistedPageStates(); vi.clearAllMocks(); get.mockReset(); get.mockImplementation((path: string) => Promise.resolve(ok((path.endsWith('/approvals') || path.endsWith('/attendance-approvals')) ? { items: [approval], count: 41, summary: { OBSERVED: 41 }, statistics: { pending: 40, approved: 1, waiting: 0, needs_attention: 0, observed: 41 } } : path.endsWith('/assignments') ? { items: [], count: 0 } : path.endsWith('/personnel-changes') ? { items: [change], count: 1 } : path.endsWith('/personnel-changes/{change_id}') ? { ...change, before: { ...summary, department_name: '原部门', work_location_name: '历史办公点' }, after: { ...summary, department_name: '新部门', work_location_name: '新办公点' }, result_available: true, unprocessed_reason: null } : path.includes('/approvals/') ? { ...approval, target: {}, timeline: [{ id: 1, event_version: 1, feishu_status: 'PENDING', erp_status: 'OBSERVED', transport: 'SDK', occurred_at: null, received_at: approval.received_at }], unprocessed_reason: 'observed_only' } : path.includes('/person-links/') ? identity : person))); });

it('按人员展示当前和历任项目经理，缺失的日期不补成今天', async () => {
  const entries: Schema['PersonProjectManagerEntry'][] = [
    { key: 'current', manager_name: '现任经理', project_names: ['配音项目', '翻译项目'], starts_on: '2026-10-01', ends_on: null, status: 'CURRENT' },
    { key: 'period:2', manager_name: '待核经理', project_names: [], starts_on: '2026-08-01', ends_on: null, status: 'UNCONFIRMED' },
    { key: 'origin:1', manager_name: '前任经理', project_names: ['字幕项目'], starts_on: null, ends_on: '2026-07-31', status: 'HISTORICAL' },
  ];
  get.mockResolvedValue(ok({ ...person, project_manager_history: entries }));
  const caps = { ...capabilities, operations: { ...capabilities.operations, 'annotation.read_personnel_schedule': true } };
  page('/people/7', caps);
  fireEvent.click(await screen.findByRole('tab', { name: '项目经理履历' }));
  const panel = await screen.findByRole('tabpanel', { name: '项目经理履历' });
  const rows = within(panel).getAllByRole('row', { name: /现任经理|待核经理|前任经理/ });
  expect(rows).toHaveLength(3);
  expect(rows[0]).toHaveTextContent('现任经理配音项目、翻译项目2026-10-01至今当前');
  expect(rows[1]).toHaveTextContent('待核经理未记录2026-08-01未记录待核实');
  expect(rows[2]).toHaveTextContent('前任经理字幕项目未记录2026-07-31历史');
});

it('区分无调配权限和暂无经理履历', async () => {
  get.mockResolvedValue(ok({ ...person, project_manager_history: [] }));
  const view = page('/people/7');
  await screen.findByRole('heading', { name: person.name });
  expect(screen.queryByRole('tab', { name: '项目经理履历' })).not.toBeInTheDocument();
  view.unmount();
  page('/people/7', { ...capabilities, operations: { ...capabilities.operations, 'annotation.read_personnel_schedule': true } });
  fireEvent.click(await screen.findByRole('tab', { name: '项目经理履历' }));
  expect(await screen.findByText('暂无经理履历')).toBeVisible();
});

it('displays verified personnel file values and distinguishes empty and unconnected sources', async () => {
  const dossier: Schema['PersonDossier'] = {
    state: 'AVAILABLE', submitted_at: '2026-11-19T01:00:00Z',
    approval_attachments: [], approved_info_review_required: false, attachment_fields: [],
    values: { gender: '女', phone: '000-2001', address: null, emergency_name: '测试联系人',
      emergency_relationship: '朋友', emergency_phone: '000-1002', education: '本科',
      school: '核对后测试大学', major: null, graduation: null, english: null },
  };
  get.mockResolvedValue(ok({ ...person, dossier }));
  const view = page('/people/7');
  await screen.findByRole('heading', { name: person.name }, { timeout: 10000 });
  expect(screen.getByText('000-2001')).toBeInTheDocument();
  expect(screen.getByText('员工')).toBeInTheDocument();
  expect(screen.getByText('待确认')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '人员档案' }));
  expect(await screen.findByText('测试联系人')).toBeInTheDocument();
  expect(screen.getByText('核对后测试大学')).toBeInTheDocument();
  expect(screen.getByText('来源已核验')).toBeInTheDocument();
  expect(screen.getAllByText('已提供').length).toBeGreaterThan(0);
  expect(screen.getAllByText('暂无资料').length).toBeGreaterThan(0);
  view.unmount();
  get.mockResolvedValue(ok({ ...person, dossier: { state: 'NOT_CONNECTED' } }));
  page('/people/7');
  fireEvent.click(await screen.findByRole('tab', { name: '人员档案' }));
  expect(await screen.findByText('人员档案来源待接入')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: '去入职资料表核对来源' })).toHaveAttribute('href', '/hr/onboarding-materials');
  expect(screen.queryByText('测试联系人')).not.toBeInTheDocument();
});

it('展示完整只读工作经历，不提供编辑、核对或下载入口', async () => {
  const summary = 'A 公司实习约 6 个月，负责字幕审核。项目实践：负责语音转写。';
  get.mockResolvedValue(ok({ ...person, workExperienceSummary: summary }));
  page('/people/7');
  expect(await screen.findByText('工作经历')).toBeVisible();
  expect(screen.getByText(summary)).toBeVisible();
  expect(screen.queryByRole('button', { name: /编辑工作经历|核对工作经历|重新提取/ })).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /下载简历/ })).not.toBeInTheDocument();
});

it('keeps an old person detail DTO with missing optional arrays usable', async () => {
  const legacy = {
    ...person, person_id: 4,
    projects: undefined,
    dossier: { state: 'AVAILABLE', submitted_at: null, values: { gender: '女', phone: null } },
  } as unknown as Schema['PersonDetail'];
  get.mockResolvedValue(ok(legacy));
  page('/people/4');
  expect(await screen.findByRole('heading', { name: '合成员工' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '人员档案' }));
  expect(screen.getByRole('tab', { name: '人员档案' })).toHaveAttribute('aria-selected', 'true');
});

it('keeps the personnel file tab when the detail has no dossier payload', async () => {
  get.mockResolvedValue(ok({ ...person, dossier: undefined }));
  page('/people/7');

  expect(await screen.findByRole('tab', { name: '人员档案' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '人员档案' }));
  expect(await screen.findByText('人员档案来源待接入')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: '去入职资料表核对来源' })).toBeInTheDocument();
});

it('hides sensitive dossier fields and attachments without their dedicated permissions', async () => {
  get.mockResolvedValue(ok({ ...person, dossier: {
    state: 'AVAILABLE', submitted_at: '2026-11-19T01:00:00Z', intake_id: 12,
    attachment_fields: ['identity_file'],
    values: { gender: '女', phone: '000-2001', identity_type: '身份证', identity_number: 'SECRET-1234', entered_on: '2026-11-01', leaves_on: null },
  } }));
  page('/people/7');
  fireEvent.click(await screen.findByRole('tab', { name: '人员档案' }));
  expect(screen.getByText('敏感人员资料需要单独权限')).toBeInTheDocument();
  expect(screen.queryByText('SECRET-1234')).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: '查看证件附件' })).not.toBeInTheDocument();
});

it('shows recruitment sources with onboarding access without historical contract access', async () => {
  const caps: Capabilities = {
    ...capabilities,
    operations: { ...capabilities.operations, 'hr.view_onboarding_cases': true },
  };
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path === '/api/v1/hr/onboarding-samples' ? [] : person,
  )));
  page('/people/7', caps);

  expect(await screen.findByRole('tab', { name: '来源与身份' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '招聘来源' }));
  expect(await screen.findByText('暂无已关联的招聘来源')).toBeInTheDocument();
});

const bankFile = '/api/v1/hr/onboarding-materials/12/attachments/bank_file/';
const personWithBenefits = {
  ...person,
  benefits: {
    bank_accounts: [{ account_id: 5, bank_name: '招商银行', account_number: '******1234', branch_name: '测试支行', attachment: '已提交', attachment_url: bankFile, source: '入职资料', state: 'VERIFIED', is_payroll_card: true, reason: null, source_records: ['intake:12'], source_details: [] }],
    benefits: { source: '待接入或待核对', salary: '待接入或待核对' },
  },
  feishu_source: { state: 'AVAILABLE', source: 'FEISHU_PERSONNEL_MASTER', mapped_field_count: 4, fields: [
    { name: '薪资', value: [{ text: '6000' }], redacted: false },
    { name: '雇主责任险', value: '不应展示', redacted: true },
    { name: '邮箱', value: 'hr-example@example.test', redacted: false },
    { name: '招聘计划', value: ['历史计划甲', '历史计划乙'], redacted: false },
  ] },
} satisfies Schema['PersonDetail'];

it('shows the projected bank and salary values without the old finance permissions', async () => {
  const caps = { ...capabilities, operations: { ...capabilities.operations,
    'hr.view_person_bank_summary': true, 'hr.view_person_bank_details': true, 'hr.view_person_material_attachments': true,
    'hr.view_person_salary': true, 'hr.view_onboarding_cases': true,
  } };
  get.mockImplementation((path: string) => Promise.resolve(ok(path === '/api/v1/hr/onboarding-samples' ? [] : personWithBenefits)));
  page('/people/7', caps);
  expect(await screen.findByText('hr-example@example.test')).toBeInTheDocument();
  fireEvent.click(await screen.findByRole('tab', { name: '银行资料' }));
  expect(await screen.findByText('资料来源：入职资料')).toBeInTheDocument();
  expect(screen.getByText('******1234')).toBeVisible();
  expect(screen.getByRole('link', { name: '查看银行卡附件' })).toHaveAttribute('href', bankFile);
  expect(screen.getByText('账户状态')).toBeInTheDocument();
  expect(screen.getByText('已核实')).toBeInTheDocument();
  expect(screen.getAllByText('已提供').length).toBeGreaterThan(0);
  expect(screen.getByText('intake:12')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '薪资与保障' }));
  expect(screen.getByText('资料来源：飞书人员主库')).toBeInTheDocument();
  expect(screen.getByText('社保与公积金')).toBeInTheDocument();
  expect(screen.getByText('6000')).toBeInTheDocument();
  expect(screen.queryByText('不应展示')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '招聘来源' }));
  expect(await screen.findByText('历史计划甲、历史计划乙')).toBeInTheDocument();
  expect(await screen.findByText('暂无已关联的招聘来源')).toBeInTheDocument();
});

it('uses independent nullable projections even when both old finance codes are granted', async () => {
  const caps = { ...capabilities, operations: { ...capabilities.operations,
    'annotation.view_bank_accounts': true, 'payroll.view_current_position_costs': true,
  } };
  get.mockResolvedValue(ok({ ...person, benefits: { bank: { attachment_url: bankFile } } }));
  page('/people/7', caps);
  await screen.findByRole('tab', { name: '基本资料' });
  expect(screen.queryByRole('tab', { name: '银行资料' })).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '薪资与保障' })).not.toBeInTheDocument();

  get.mockResolvedValue(ok({ ...person, benefits: { bank_accounts: [], benefits: null } }));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  fireEvent.click(await screen.findByRole('tab', { name: '银行资料' }));
  expect(screen.getByText('银行名称')).toBeVisible();
  expect(screen.queryByRole('link', { name: '查看银行卡附件' })).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '薪资与保障' })).not.toBeInTheDocument();

  get.mockResolvedValue(ok({ ...person, benefits: { bank_accounts: null, benefits: { salary: '7185.50' } } }));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  fireEvent.click(await screen.findByRole('tab', { name: '薪资与保障' }));
  expect(screen.getByText('7185.50')).toBeVisible();
  expect(screen.queryByRole('tab', { name: '银行资料' })).not.toBeInTheDocument();
});

it('drops sensitive rows and links during a detail reload and ignores its reply after revocation', async () => {
  let finishReload!: (value: ReturnType<typeof ok>) => void;
  const summaryOnly = { ...person, benefits: { bank_accounts: [{ ...personWithBenefits.benefits.bank_accounts[0],
    account_number: '****8901', attachment: null, attachment_url: null }], benefits: null } };
  get.mockResolvedValueOnce(ok(personWithBenefits))
    .mockImplementationOnce(() => new Promise(resolve => { finishReload = resolve; }))
    .mockResolvedValue(ok(summaryOnly));
  post.mockResolvedValueOnce(ok(personWithBenefits.feishu_source));
  page('/people/7');
  fireEvent.click(await screen.findByRole('tab', { name: '银行资料' }));
  expect(screen.getByRole('link', { name: '查看银行卡附件' })).toHaveAttribute('href', bankFile);
  fireEvent.click(screen.getByRole('tab', { name: '薪资与保障' }));
  expect(screen.getByText('6000')).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '飞书来源' }));
  fireEvent.click(screen.getByRole('button', { name: '刷新飞书来源' }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  function expectStaleValuesCleared() {
    expect(screen.queryByRole('tab', { name: '薪资与保障' })).not.toBeInTheDocument();
    expect(screen.queryByText('******1234')).not.toBeInTheDocument();
    expect(screen.queryByText('6000')).not.toBeInTheDocument();
    expect(document.querySelector(`a[href="${bankFile}"]`)).toBeNull();
  }
  expect(screen.queryByRole('tab', { name: '银行资料' })).not.toBeInTheDocument();
  expectStaleValuesCleared();
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  fireEvent.click(await screen.findByRole('tab', { name: '银行资料' }));
  await act(async () => finishReload(ok(personWithBenefits)));
  expect(screen.getByText('****8901')).toBeVisible();
  expectStaleValuesCleared();
});

it('keeps the name and employee number without an avatar in the person detail header', async () => {
  const src = '/api/v1/iam/avatar/' + 'c'.repeat(64) + '?person_id=7';
  get.mockResolvedValue(ok({ ...person, avatar_url: src }));
  render(<AppProviders><PersonDetailPage id={7} capabilities={capabilities} navigate={navigate} /></AppProviders>);
  const heading = await screen.findByRole('heading', { name: person.name });
  const header = heading.closest('header')!;
  expect(header).toHaveTextContent(person.employee_no!);
  expect(header.querySelector('.erp-person-avatar')).toBeNull();
});

it('discards the previous person and their pending source refresh when the person changes', async () => {
  let finishRefresh!: (value: ReturnType<typeof ok>) => void;
  let finishNextPerson!: (value: ReturnType<typeof ok>) => void;
  get.mockResolvedValueOnce(ok(personWithBenefits))
    .mockImplementationOnce(() => new Promise(resolve => { finishNextPerson = resolve; }));
  post.mockImplementationOnce(() => new Promise(resolve => { finishRefresh = resolve; }));
  const detail = (id: number) => <AppProviders><PersonDetailPage id={id} capabilities={capabilities} navigate={navigate} /></AppProviders>;
  const view = render(detail(7));
  fireEvent.click(await screen.findByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '飞书来源' }));
  expect(screen.getByText('6000')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '刷新飞书来源' }));
  view.rerender(detail(8));
  expect(screen.queryByRole('heading', { name: person.name })).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '银行资料' })).not.toBeInTheDocument();
  expect(screen.queryByText('6000')).not.toBeInTheDocument();
  await act(async () => finishNextPerson(ok({ ...person, person_id: 8, name: '第二位员工' })));
  await act(async () => finishRefresh(ok(personWithBenefits.feishu_source)));
  expect(screen.getByRole('heading', { name: '第二位员工' })).toBeVisible();
  expect(screen.queryByRole('tab', { name: '薪资与保障' })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(2);
});

it('shows already matched onboarding submissions on first open', async () => {
  get.mockImplementation((_path, options) => Promise.resolve(ok({
    count: options.params.query.status === 'all' ? 1 : 0,
    items: options.params.query.status === 'all' ? [{
      id: 13, source_key: 'OFFER-13', recruitment_number: 'REC-13',
      submitted_at: '2026-11-17T06:00:00Z', match_status: 'MATCHED', match_issue: '',
    }] : [],
  })));
  render(<AppProviders><OfferMaterialsPage canReview canIssue={false} /></AppProviders>);
  expect(await screen.findByRole('cell', { name: 'REC-13' })).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: '已关联' })).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/hr/onboarding-materials/submissions',
    expect.objectContaining({ params: { query: expect.objectContaining({ status: 'all', offset: 0 }) } }));
});

it('provides scoped HR destinations and removes identity linking even when its old flag is true', () => {
  const items = buildNavigation({ capabilities: {
    ...capabilities, manage_person_links: true,
    operations: {
      ...capabilities.operations, 'hr.view_onboarding_candidates': true, 'hr.view_onboarding_cases': true,
      'hr.review_onboarding_materials': true, 'annotation.view_project': true, 'annotation.view_external_people': true,
      'hr.view_employmentcontract': true, 'hr.change_employmentcontract': true,
    },
  }, canReadAudit: false, approvalDefinitions: directoryItems });
  const hrItems = items.find(item => item.key === 'hr-management')?.children;
  expect(hrItems?.map(item => item.key)).toEqual([
    '/hr/candidates', 'hr-personnel-changes', '/hr/contracts',
    '/people', '/external-people', '/hr-approvals', '/directory-sync',
  ]);
  expect(hrItems?.find(item => item.key === 'hr-personnel-changes')?.children?.map(item => item.key)).toEqual([
    '/hr/onboarding', '/hr/onboarding-materials', '/hr/renewals',
  ]);
  expect(items.find(item => item.key === 'hr-management')?.children?.find(item => item.key === '/hr-approvals')?.children?.map(item => [item.key, item.label])).toEqual([
    ...directoryItems.map(item => [item.route, item.name]),
  ]);
});
it('shows separate statuses, unknown metadata, server-wide counts and keyboard row navigation', async () => {
  page('/hr-approvals/transfer');
  expect(await screen.findByRole('columnheader', { name: '飞书审批状态' })).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: '系统同步状态' })).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: '仅展示' })).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: '待审批' })).toBeInTheDocument();
  expect(screen.getAllByText('待读取').length).toBeGreaterThan(0);
  expect(screen.queryByText('未匹配')).not.toBeInTheDocument();
  expect(screen.getByText('40')).toBeInTheDocument();
  const row = screen.getByRole('cell', { name: '仅展示' }).closest('tr')!;
  fireEvent.keyDown(row, { key: 'Enter' });
  expect(navigate).toHaveBeenCalledWith('/hr-approvals/instance-A');
  fireEvent.click(row);
  expect(navigate).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole('button', { name: /刷新|同意|释放/ })).not.toBeInTheDocument();
});
it('sends ISO reception days and clears previous rows on a permission denial', async () => {
  page('/hr-approvals/transfer'); await screen.findByRole('cell', { name: '仅展示' });
  fillDateInput(screen.getByPlaceholderText('接收日期起'), '2026-10-12');
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ received_from: '2026-10-12' }) } })));
  fireEvent.click(within(screen.getByPlaceholderText('接收日期起').closest('.ant-picker')!).getByRole('button', { name: /清除|Clear/ }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ received_from: undefined }) } })));
  get.mockResolvedValue({ error: { detail: 'revoked' }, response: new Response('', { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText(/已清除页面资料/);
  expect(screen.queryByRole('cell', { name: '仅展示' })).not.toBeInTheDocument();
  const reads = get.mock.calls.length;
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'after denial' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  await act(async () => {});
  expect(get).toHaveBeenCalledTimes(reads);
});
it('shows safe approval details and explicitly distinguishes observation from execution', async () => {
  page('/hr-approvals/instance-A');
  expect(await screen.findByText("仅作记录展示，不自动改档案。")).toBeInTheDocument();
  expect(screen.getByText('审批展示资料待读取')).toBeInTheDocument();
  expect(screen.queryByText('审批记录尚未匹配人员')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '重新读取' })).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: '事件时间线' })).toBeInTheDocument();
  expect(screen.getAllByText('2026-10-13 08:00').length).toBeGreaterThan(0);
});
it('renders the normalised leave form detail on the approval detail page', async () => {
  get.mockResolvedValue(ok({ ...leaveApproval, target: {}, timeline: [], unprocessed_reason: null }));
  page('/hr-approvals/leave-1');
  expect(await screen.findByRole('heading', { name: '申请内容' })).toBeInTheDocument();
  expect(screen.getByText('假期类型')).toBeInTheDocument();
  expect(screen.getByText('事假')).toBeInTheDocument();
  expect(screen.getByText('8小时')).toBeInTheDocument();
  expect(screen.getByText('家中有事')).toBeInTheDocument();
});
it('renders probation self-evaluation narratives and form_kind dropdown filtering', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith('/approvals')
      ? {
          items: [{ ...approval, approval_type: 'PROBATION_CONVERSION', form_detail: { conversion_type: '如期转正' } }],
          count: 1,
          summary: { OBSERVED: 1 },
          statistics: { pending: 1, approved: 0, waiting: 0, needs_attention: 0, observed: 1 },
          form_kind_options: ['如期转正', '提前转正'],
        }
      : {
          ...approval,
          approval_type: 'PROBATION_CONVERSION',
          form_detail: {
            conversion_type: '如期转正',
            summary: '独立负责项目交付并按期上线',
            values_statement: '坦诚清晰，主动担当',
            career_plan: '提升团队协作与复盘深度',
          },
          target: {},
          timeline: [],
          unprocessed_reason: null,
        },
  )));
  const view = page('/hr-approvals/probation');
  const combo = await screen.findByRole('combobox', { name: '转正/评定' });
  fireEvent.mouseDown(combo);
  fireEvent.click((await screen.findAllByText('提前转正')).at(-1)!);
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/integrations/feishu/approvals',
    expect.objectContaining({ params: { query: expect.objectContaining({ form_kind: '提前转正' }) } }),
  ));
  view.unmount();

  page('/hr-approvals/probation-1');
  expect(await screen.findByText('工作总结')).toBeInTheDocument();
  expect(screen.getByText('独立负责项目交付并按期上线')).toBeInTheDocument();
  expect(screen.getByText('价值观践行')).toBeInTheDocument();
  expect(screen.getByText('坦诚清晰，主动担当')).toBeInTheDocument();
  expect(screen.getByText('职业规划')).toBeInTheDocument();
  expect(screen.getByText('提升团队协作与复盘深度')).toBeInTheDocument();
});
it('loads person tabs on demand with person-specific queries', async () => {
  page('/people/7');
  await screen.findByRole('heading', { name: '合成员工' });
  expect(screen.getByText('E007')).toBeInTheDocument();
  expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['基本资料', '人员档案', '任职记录', '关联审批', '人事变动', '飞书出勤记录', '来源与身份']);
  expect(get.mock.calls.every(([path]) => path === '/api/v1/hr/people/{person_id}')).toBe(true);
  fireEvent.click(screen.getByRole('tab', { name: '人事变动' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/hr/personnel-changes', expect.objectContaining({ params: { query: expect.objectContaining({ person_id: 7 }) } })));
  fireEvent.click(screen.getByRole('tab', { name: '关联审批' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ person_id: 7 }) } })));
  fireEvent.click(screen.getByRole('button', { name: '返回人员主库' }));
  expect(navigate).toHaveBeenCalledWith('/people');
});
it('does not expose tabs or load sections for denied permissions', async () => {
  page('/people/7', { ...EMPTY_CAPABILITIES, operations: { 'hr.view_people': true } });
  await screen.findByRole('heading', { name: '合成员工' });
  expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['基本资料', '人员档案', '飞书出勤记录']);
  expect(screen.queryByRole('tab', { name: '来源与身份' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '飞书出勤记录' }));
  fireEvent.click(screen.getByRole('tab', { name: '请假记录' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/attendance-approvals', expect.objectContaining({ params: { path: { person_id: 7 }, query: expect.objectContaining({ kind: 'LEAVE' }) } })));
  expect(get.mock.calls.some(([path]) => path === '/api/v1/integrations/feishu/approvals')).toBe(false);
});
it('shows the attendance framework and loads only the selected person’s recruitment records', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path === '/api/v1/hr/onboarding-samples'
    ? [{ id: 77, candidate_id: 88, recruitment_number: 'RC-007', project: '授权项目', recruiter: '联络员甲', role: '数据标注员', work_location: '线上', department: '交付部', arrival_date: '2026-11-08', training_schedule: { day_one: '2026-11-08', day_two: '2026-11-09', issue: null }, training_passed_date: '2026-11-12', recruitment_link_verified: true, hiring_confirmed: true, hiring_intent: 'CONFIRMED', account: { status: 'activated' }, contract_status: 'signed', material_check: { state: 'COMPLETE' }, formal_registration: { state: 'registered' }, training_subsidy: { state: 'generated', basis: 'day_one', can_retry: false, money: { days: '1', unit_rate: 80, amount: 80, history: [] } } }]
    : (path.endsWith('/approvals') || path.endsWith('/attendance-approvals')) ? { items: [leaveApproval], count: 1, summary: { OBSERVED: 1 }, statistics: { pending: 0, approved: 1, waiting: 0, needs_attention: 0, observed: 1 } }
    : path.endsWith('/attendance') ? { state: 'NOT_CONNECTED', month: '2026-11', source: 'FEISHU_PERSONAL_ATTENDANCE', daily: [], history: [], can_refresh: true }
    : person)));
  page('/people/7', { ...capabilities, operations: { ...capabilities.operations, 'hr.view_onboarding_cases': true } });
  fireEvent.click(await screen.findByRole('tab', { name: '飞书出勤记录' }));
  expect(screen.getByLabelText('统计月份')).toHaveAttribute('id', 'person-7-attendance-month');
  expect(await screen.findByRole('button', { name: /刷新本月出勤/ })).toBeInTheDocument();
  expect(screen.getByRole('tab', { name: '每日打卡' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '请假记录' }));
  // 请假/加班记录直接读本人的飞书审批，并按表单明细展示假期类型与时段。
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/hr/people/{person_id}/attendance-approvals',
    expect.objectContaining({ params: { path: { person_id: 7 }, query: expect.objectContaining({ kind: 'LEAVE' }) } })));
  expect(await screen.findByRole('columnheader', { name: '实际发生时段' })).toBeInTheDocument();
  expect(screen.getByText('事假')).toBeInTheDocument();
  expect(screen.getByText('8 小时')).toBeInTheDocument();
  expect(screen.getByText('2026-11-20 10:00 ~ 2026-11-20 19:00')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '加班记录' }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/hr/people/{person_id}/attendance-approvals',
    expect.objectContaining({ params: { path: { person_id: 7 }, query: expect.objectContaining({ kind: 'OVERTIME' }) } })));
  expect(screen.getByLabelText('统计月份')).toHaveAttribute('id', 'person-7-attendance-month');
  expect(get.mock.calls.filter(([path]) => path === '/api/v1/hr/people/{person_id}/attendance')).toHaveLength(1);
  expect(get).toHaveBeenCalledWith('/api/v1/hr/people/{person_id}/attendance', expect.objectContaining({ params: { path: { person_id: 7 }, query: { month: expect.any(String) } } }));
  fireEvent.click(screen.getByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '招聘来源' }));
  expect(await screen.findByText('RC-007')).toBeInTheDocument();
  expect(screen.getByText('联络员甲')).toBeInTheDocument();
  expect(get).toHaveBeenLastCalledWith('/api/v1/hr/onboarding-samples',
    expect.objectContaining({ params: { query: { person_id: 7 } } }));
  fireEvent.click(screen.getByRole('button', { name: '查看入职办理' }));
  expect(navigate).toHaveBeenCalledWith('/hr/onboarding/77');
  fireEvent.click(screen.getByRole('button', { name: '展开行' }));
  expect(await screen.findByText('已确认入职')).toBeInTheDocument();
  expect(screen.getByText('企业账号')).toBeInTheDocument();
  expect(screen.getByText('资料完整')).toBeInTheDocument();
  expect(screen.getByText('次日培训日期')).toBeInTheDocument();
  expect(screen.getByText('2026-11-09')).toBeInTheDocument();
  expect(screen.getByText('应发金额')).toBeInTheDocument();
});

it('refreshes personal attendance through the real sync endpoint', async () => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation((path: string, options: unknown) => path.endsWith('/attendance')
    ? Promise.resolve(ok({ state: 'NOT_CONNECTED', month: '2026-11', source: 'FEISHU_PERSONAL_ATTENDANCE', daily: [], history: [], can_refresh: true }))
    : originalGet(path, options));
  post.mockResolvedValue(ok({
    state: 'AVAILABLE', month: '2026-11', total_hours: '8.000', total_days: '1.000',
    read_at: '2026-11-26T01:00:00Z', daily: [], history: [], source: 'FEISHU_PERSONAL_ATTENDANCE',
  }));
  page('/people/7');
  fireEvent.click(await screen.findByRole('tab', { name: '飞书出勤记录' }));
  const refresh = await screen.findByRole('button', { name: /刷新本月出勤/ });
  await waitFor(() => expect(refresh).not.toBeDisabled());
  fireEvent.click(refresh);
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    '/api/v1/hr/people/{person_id}/attendance/sync',
    expect.objectContaining({ params: { path: { person_id: 7 }, query: { month: expect.any(String) } } }),
  ));
});

it('shows real before/after change evidence without inventing a source approval', async () => {
  page('/personnel-changes/9');
  expect(await screen.findByText('原部门')).toBeInTheDocument();
  expect(screen.getByText('历史办公点')).toBeInTheDocument();
  expect(screen.getByText('新办公点')).toBeInTheDocument();
  expect(screen.getByText('新部门')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /来源审批/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '返回人员详情' }));
  expect(navigate).toHaveBeenCalledWith('/people/7');
});

it('opens a linked change from approval and can return to its source', async () => {
  get.mockResolvedValueOnce(ok({ ...approval, target: {}, timeline: [], personnel_change_ids: [9] }));
  const view = page('/hr-approvals/instance-A');
  fireEvent.click(await screen.findByRole('button', { name: '查看关联人事异动' }));
  expect(navigate).toHaveBeenCalledWith('/personnel-changes/9');

  get.mockResolvedValueOnce(ok({ ...change, before: summary, after: summary, source_instance_code: 'instance-A' }));
  view.rerender(<AppProviders><BusinessPages path="/personnel-changes/9" capabilities={capabilities} navigate={navigate} userId={1} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '返回来源审批' }));
  expect(navigate).toHaveBeenLastCalledWith('/hr-approvals/instance-A');
});

it('retires the standalone personnel changes list for authorized HR users', async () => {
  page('/personnel-changes');
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it.each(['/people/7', '/person-links', '/hr-approvals', '/hr-approvals/onboarding', '/hr-approvals/probation', '/hr-approvals/transfer', '/hr-approvals/resignation', '/hr-approvals/types/OUTING_REQUEST', '/personnel-changes/9'])('denies removed or granular-only route %s in legacy mode', async path => {
  page(path, { ...capabilities, permissions_mode: 'LEGACY', manage_people: true, manage_person_links: true });
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it('keeps approval source links independently gated in person history', async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...change, source_instance_code: 'instance/source' }] }));
  const view = render(<AppProviders><PersonnelChangesPage personId={7} capabilities={capabilities} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '来源审批' }));
  expect(navigate).toHaveBeenCalledWith('/hr-approvals/instance%2Fsource');
  expect(navigate).toHaveBeenCalledTimes(1);
  view.rerender(<AppProviders><PersonnelChangesPage personId={7} capabilities={{ ...capabilities, operations: { 'hr.view_people': true, 'hr.view_assignment_history': true } }} navigate={navigate} /></AppProviders>);
  expect(screen.queryByRole('button', { name: '来源审批' })).not.toBeInTheDocument();
});
it.each(['integration.view_approval_events', 'hr.view_assignment_history'])('requires the HR read intersection alongside %s', async operation => {
  page(operation.startsWith('integration') ? '/hr-approvals' : '/personnel-changes/9', { ...EMPTY_CAPABILITIES, operations: { [operation]: true } });
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});
it('sends server search, inclusive end date and page offset rather than filtering the loaded page', async () => {
  page('/hr-approvals/transfer'); await screen.findByRole('cell', { name: '仅展示' });
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'E007' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  const endInput = screen.getByPlaceholderText('接收日期止');
  fireEvent.mouseDown(endInput);
  fireEvent.focus(endInput);
  fireEvent.change(endInput, { target: { value: '2026-10-13' } });
  fireEvent.keyDown(endInput, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(endInput);
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ q: 'E007', received_to: '2026-10-13', offset: 0, limit: 20 }) } })));
  await screen.findByRole('cell', { name: '仅展示' });
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ offset: 20, q: 'E007' }) } })));
});

it('redirects the retired /hr-approvals root directly to the last visited or first category', async () => {
  clearApprovalReturnPath();
  rememberApprovalReturnPath(approvalCategoryPath('PROBATION_CONVERSION'));
  page('/hr-approvals');
  await waitFor(() =>
    expect(navigate).toHaveBeenCalledWith(approvalCategoryPath('PROBATION_CONVERSION'), { replace: true }),
  );
  expect(screen.queryByLabelText('转正申请')).not.toBeInTheDocument();
});

it('guides the old onboarding approval link only to a permitted onboarding checklist', async () => {
  const view = page('/hr-approvals/onboarding');
  expect(await screen.findByText('入职办理请使用入职清单')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '前往入职清单' })).not.toBeInTheDocument();
  view.rerender(<AppProviders><BusinessPages path="/hr-approvals/onboarding" capabilities={{ ...capabilities,
    operations: { ...capabilities.operations, 'hr.view_onboarding_cases': true },
  }} navigate={navigate} userId={1} approvalDirectory={directory} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '前往入职清单' }));
  expect(navigate).toHaveBeenCalledWith('/hr/onboarding');
  expect(get).not.toHaveBeenCalled();
});

it.each(directoryItems.filter(item => !item.can_read_records && item.category !== 'OUTING_REQUEST'))('shows the declared state of $category without fetching a list', async item => {
  page(item.route);
  expect(await screen.findByLabelText(item.name)).toBeInTheDocument();
  expect(screen.getByText(item.records_status === 'PAUSED' ? '接入暂缓' : '审批记录待接入')).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});

it('shows directory errors with a retry and no legacy list', async () => {
  const reload = vi.fn();
  page('/hr-approvals', capabilities, { error: new Error('directory failed'), reload });
  await screen.findByText('审批目录读取失败');
  fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }));
  expect(reload).toHaveBeenCalledOnce();
  expect(get).not.toHaveBeenCalled();
});

it('shows unavailable source configuration without querying approval records', async () => {
  const item = directoryItem('POSITION_TRANSFER', '岗位变动申请', 'UNAVAILABLE');
  page(item.route, capabilities, { ...directory, data: { items: [item] } });
  await screen.findByText('当前环境配置不可用');
  expect(screen.queryByText('暂无符合条件的审批记录')).not.toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it.each(['/hr-approvals/types', '/hr-approvals/%74ypes', '/hr-approvals/types/UNKNOWN'])('denies reserved or invalid route %s without an instance read', async path => {
  page(path);
  await screen.findByText('对象不存在或当前账号无权访问');
  expect(get).not.toHaveBeenCalled();
});

it('distinguishes a failed records query from an authorized empty result', async () => {
  get.mockResolvedValueOnce({ error: { detail: 'unavailable' }, response: new Response('', { status: 502 }) });
  page(approvalCategoryPath('RESIGNATION'));
  await screen.findByText('审批记录读取失败');
  expect(screen.queryByText('暂无符合条件的审批记录')).not.toBeInTheDocument();
  get.mockResolvedValueOnce(ok({ items: [], count: 0, summary: {}, statistics: { pending: 0, approved: 0, waiting: 0, needs_attention: 0, observed: 0 } }));
  fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }));
  await screen.findByText('暂无符合条件的审批记录');
  expect(screen.getByLabelText('待审批数量')).toHaveTextContent('0');
});

it.each([
  ['probation', '转正申请', 'PROBATION_CONVERSION'],
  ['transfer', '岗位变动申请', 'POSITION_TRANSFER'],
  ['resignation', '离职申请', 'RESIGNATION'],
])('opens the %s section with its server-side type filter and counts', async (path, label, approvalType) => {
  page(`/hr-approvals/${path}`);
  expect(await screen.findByLabelText(label)).toBeInTheDocument();
  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
  await screen.findByRole('cell', { name: '仅展示' });
  expect(get).toHaveBeenCalledExactlyOnceWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: approvalType, offset: 0, limit: 20 }) } }));
  expect(screen.queryByRole('combobox', { name: '审批类型' })).not.toBeInTheDocument();
  expect(screen.getByLabelText('待审批数量')).toHaveTextContent('40');
});

it('offers an explicit read-only sync for supported HR approval records', async () => {
  post.mockResolvedValue(ok({ discovered: 0, created: 0, enriched: 0, failed: 0, read_only: true, queued: true, queued_count: 1 }));
  page('/hr-approvals/transfer');
  await screen.findByRole('cell', { name: '仅展示' });
  fireEvent.click(screen.getByRole('button', { name: '同步近24小时' }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith('/api/v1/integrations/feishu/approvals/sync', {
      body: { approval_type: 'POSITION_TRANSFER' },
    }),
  );
});

it('clears the previous category rows and filters while another standalone page loads', async () => {
  const view = page('/hr-approvals/transfer');
  await screen.findByRole('cell', { name: '仅展示' });
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'E007' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ params: { query: expect.objectContaining({ q: 'E007' }) } })));
  get.mockImplementation(() => new Promise(() => {}));
  view.rerender(<AppProviders><BusinessPages path={approvalCategoryPath("RESIGNATION")} capabilities={capabilities} navigate={navigate} userId={1} approvalDirectory={directory} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: 'RESIGNATION', q: '', offset: 0 }) } })));
  expect(screen.queryByRole('cell', { name: '仅展示' })).not.toBeInTheDocument();
});

it('returns an approval detail to the category identified by its real type', async () => {
  page('/hr-approvals/instance-A');
  await screen.findByRole('heading', { name: '事件时间线' });
  fireEvent.click(screen.getByRole('button', { name: '返回审批列表' }));
  expect(navigate).toHaveBeenCalledWith(approvalCategoryPath('POSITION_TRANSFER'));
});

it('distinguishes future execution and cutoff states from receipt handling', async () => {
  get.mockResolvedValue(ok({ ...approval, erp_status: 'BEFORE_CUTOFF', target: {}, timeline: [], execution_error: '审批发起早于启用起点', can_retry_execution: false, unprocessed_reason: null }));
  page('/hr-approvals/instance-A');
  expect(await screen.findByText('启用前审批')).toBeInTheDocument();
  expect(screen.getByText('审批发起早于启用起点')).toBeInTheDocument();
});

it('shows independent probation status without assuming existing employees are on trial', async () => {
  get.mockResolvedValue(ok({ ...person, current_manager: { id: 8, name: '测试直属经理' } }));
  page('/people/7');
  await screen.findByRole('tab', { name: '基本资料' });
  expect(screen.getByText('直属经理')).toBeInTheDocument();
  expect(screen.getByText('测试直属经理')).toBeInTheDocument();
  expect(screen.getByText('人员阶段')).toBeInTheDocument();
  expect(screen.getByText('待确认')).toBeInTheDocument();
  expect(screen.getByText('入职合同状态')).toBeInTheDocument();
  expect(screen.getAllByText('待核对').length).toBeGreaterThan(0);
  expect(screen.getAllByText('未确认').length).toBeGreaterThan(0);
  expect(screen.getByText('转正日期')).toBeInTheDocument();
  expect(screen.queryByText('试用期')).not.toBeInTheDocument();
});

it('shows confirmed business dates and source special-plan labels in the person summary', async () => {
  get.mockResolvedValue(ok({ ...person, probation_start_date: '2026-11-02', first_work_date: '2026-11-01', special_plans: ['魔鬼训练营', '晨星计划'] }));
  page('/people/7');
  expect(await screen.findAllByText('2026-11-02')).toHaveLength(2);
  expect(screen.getByText('2026-11-01')).toBeVisible();
  expect(screen.getByText('魔鬼训练营')).toBeVisible();
  expect(screen.getByText('晨星计划')).toBeVisible();
});

it('rechecks executable approvals once and preserves safe evidence on an upstream failure', async () => {
  get.mockResolvedValue(ok({ ...approval, erp_status: 'REVIEW_REQUIRED', target: {}, timeline: [], can_retry_execution: true, execution_error: '生效日期需要人工核实', execution_before: { department_name: '原部门' }, execution_after: { department_name: '新部门' } }));
  post.mockResolvedValue({ error: { detail: '飞书读取失败，请稍后重新核验' }, response: new Response('', { status: 502 }) });
  page('/hr-approvals/instance-A', { ...capabilities, operations: { ...capabilities.operations, 'integration.configure_hr_approvals': true } });
  fireEvent.click(await screen.findByRole('button', { name: '重新核验' }));
  await screen.findByText('飞书读取失败，请稍后重新核验');
  expect(screen.getByText('原部门')).toBeInTheDocument();
  expect(screen.getByText('新部门')).toBeInTheDocument();
  expect(post).toHaveBeenCalledExactlyOnceWith('/api/v1/integrations/feishu/approval-execution/instances/{instance_code}/retry', expect.objectContaining({ params: { path: { instance_code: 'instance-A' } }, body: { idempotency_key: expect.any(String) } }));
});

it('does not restore approval details when a pending recheck succeeds after a permission denial', async () => {
  const row = { ...approval, erp_status: 'REVIEW_REQUIRED', target: {}, timeline: [], can_retry_execution: true };
  get.mockResolvedValue(ok(row));
  let finish: (value: unknown) => void = () => {};
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  page('/hr-approvals/instance-A', { ...capabilities, operations: { ...capabilities.operations, 'integration.configure_hr_approvals': true } });
  const retry = await screen.findByRole('button', { name: '重新核验' });
  fireEvent.click(retry); fireEvent.click(retry);
  expect(post).toHaveBeenCalledTimes(1);
  get.mockResolvedValue({ error: { detail: 'revoked' }, response: new Response('', { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText(/已清除页面资料/);
  const reads = get.mock.calls.length;
  get.mockResolvedValue(ok(row));
  await act(async () => finish(ok({ job_id: 1, state: 'PENDING' })));
  expect(screen.queryByRole('heading', { name: '事件时间线' })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(reads);
});

it('keeps raw receipt handling distinct from actual HR application', async () => {
  get.mockResolvedValue(ok({ ...approval, erp_status: 'PROCESSED', target: {}, timeline: [{ id: 1, event_version: 1, erp_status: 'OBSERVED', feishu_status: 'APPROVED', transport: 'SDK_WEBSOCKET', occurred_at: null, received_at: approval.received_at }], can_retry_execution: false }));
  page('/hr-approvals/instance-A');
  expect(await screen.findByText('事件已处理；是否生效请查看人事异动结果。')).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: '仅展示' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '重新核验' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /同意|驳回/ })).not.toBeInTheDocument();
});

it('preserves assignment warnings and paginates assignment records', async () => {
  const items = Array.from({ length: 11 }, (_, index) => ({
    assignment_id: index + 1, effective_from: '2026-01-01', effective_to: index === 0 ? '2026-11-20' : null,
    company_name_snapshot: '测试公司', department_name_snapshot: '测试部门',
    position_name_snapshot: '岗位' + (index + 1), manager_name_snapshot: null,
    status: index === 0 ? 'ACTIVE' : 'CLOSED', change_reason: '调岗审批', created_at: '2026-01-01T00:00:00Z',
  }));
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/assignments') ? { count: 11, items } : { ...person, assignment_issue: '部门信息需核实' })));
  page('/people/7');
  expect(await screen.findByText('部门信息需核实')).toBeVisible();
  expect(screen.getByText('暂无当前任职')).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '任职记录' }));
  await screen.findByRole('cell', { name: '岗位1' });
  expect(screen.getByRole('cell', { name: '当前任职' })).toBeVisible();
  expect(screen.getAllByRole('cell', { name: '调岗审批' }).length).toBeGreaterThan(0);
  expect(screen.getByRole('cell', { name: '2026-11-19' })).toBeVisible();
  expect(screen.queryByRole('cell', { name: '岗位11' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle('2'));
  expect(await screen.findByRole('cell', { name: '岗位11' })).toBeVisible();
});

it.each(['probation', 'transfer', 'resignation'])('restores %s filters after real detail unmount, isolates other sections and accounts', async section => {
  const path = `/hr-approvals/${section}`;
  const view = render(rememberedPage(path));
  await screen.findByRole('cell', { name: '仅展示' });
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'Synthetic employee' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '飞书审批状态' }));
  fireEvent.click(await screen.findByText('已通过', { selector: '.ant-select-item-option-content' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '系统同步状态' }));
  fireEvent.click(await screen.findByText('已接收', { selector: '.ant-select-item-option-content' }));
  fillDateInput(screen.getByPlaceholderText('接收日期起'), '2026-10-12');
  fillDateInput(screen.getByPlaceholderText('接收日期止'), '2026-10-13');
  fireEvent.click(await screen.findByTitle('2'));
  const query = { q: 'Synthetic employee', feishu_status: 'APPROVED', erp_status: 'RECEIVED', received_from: '2026-10-12', received_to: '2026-10-13', offset: 20, limit: 20 };
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ params: { query: expect.objectContaining(query) } })));
  view.rerender(rememberedPage('/hr-approvals/instance-A'));
  await screen.findByRole('heading', { name: '事件时间线' });
  expect(screen.queryByLabelText('搜索审批')).not.toBeInTheDocument();
  view.rerender(rememberedPage(path));
  await screen.findByRole('cell', { name: '仅展示' });
  expect(screen.getByLabelText('搜索审批')).toHaveValue('Synthetic employee');
  expect(screen.getByPlaceholderText('接收日期起')).toHaveValue('2026-10-12');
  expect(screen.getByPlaceholderText('接收日期止')).toHaveValue('2026-10-13');
  expect(screen.getByTitle('2')).toHaveClass('ant-pagination-item-active');
  expect(screen.getByRole('combobox', { name: '飞书审批状态' }).closest('.ant-select')).toHaveTextContent('已通过');
  expect(screen.getByRole('combobox', { name: '系统同步状态' }).closest('.ant-select')).toHaveTextContent('已接收');
  expect(get).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ params: { query: expect.objectContaining(query) } }));
  view.rerender(rememberedPage(`/hr-approvals/${section === 'transfer' ? 'probation' : 'transfer'}`));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ params: { query: expect.objectContaining({ q: '', offset: 0 }) } })));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('');
  view.rerender(rememberedPage(path, 'b'));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ params: { query: expect.objectContaining({ q: '', offset: 0 }) } })));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('');
});

it('keeps embedded per-person searches out of the top-level fixed HR slots', async () => {
  const renderList = (embedded: boolean, personId?: number) => <AppProviders><PilotNavigationProvider path="/hr-approvals/transfer"><ApprovalListPage key={`${embedded}-${personId}`} approvalType="POSITION_TRANSFER" embedded={embedded} personId={personId} navigate={navigate} /></PilotNavigationProvider></AppProviders>;
  const view = render(renderList(false));
  await screen.findByRole('cell', { name: '仅展示' });
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'top-level' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  view.rerender(renderList(true, 7));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('');
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'person-only' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  view.rerender(renderList(true, 8));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('');
  view.rerender(renderList(false));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('top-level');
});

it('bounds long approval cells while retaining accessible text and full unlinked names in detail', async () => {
  const name = '合成人员姓名'.repeat(35);
  const serial = 'APPROVAL-'.repeat(40);
  const error = '合成执行说明'.repeat(50);
  get.mockResolvedValue(ok({ items: [{ ...approval, person_name: name, serial_number: serial, execution_error: error }], count: 1 }));
  const view = page('/hr-approvals/transfer');
  const nameCell = await screen.findByRole('cell', { name });
  expect(nameCell).toHaveClass('ant-table-cell-ellipsis');
  expect(screen.getByRole('cell', { name: serial })).toHaveClass('ant-table-cell-ellipsis');
  expect(screen.getByRole('cell', { name: error })).toHaveClass('ant-table-cell-ellipsis');
  expect(nameCell.closest('table')).toHaveStyle({ tableLayout: 'fixed' });
  get.mockResolvedValue(ok({ ...approval, person_name: name, serial_number: serial, execution_error: error, target: {}, timeline: [] }));
  view.rerender(<AppProviders><BusinessPages path="/hr-approvals/instance-A" capabilities={capabilities} navigate={navigate} userId={1} /></AppProviders>);
  expect(await screen.findByText(name)).toBeVisible();
  expect(screen.getByText(serial)).toBeVisible();
  expect(screen.getByText(error)).toBeVisible();
});


it('places the existing recheck action in the detail header without adding approval actions', async () => {
  get.mockResolvedValue(ok({ ...approval, target: {}, timeline: [], can_retry_execution: true }));
  page('/hr-approvals/instance-A', { ...capabilities, operations: { ...capabilities.operations, 'integration.configure_hr_approvals': true } });
  const retry = await screen.findByRole('button', { name: '重新核验' });
  expect(retry.closest('.erp-detail-header')).not.toBeNull();
  expect(screen.queryByRole('button', { name: /同意|驳回/ })).not.toBeInTheDocument();
});

it('keeps an untyped generic approval list local even when its type selector is set', async () => {
  const tree = (generic: boolean) => <AppProviders><PilotNavigationProvider path="/hr-approvals/transfer"><ApprovalListPage key={String(generic)} approvalType={generic ? undefined : 'POSITION_TRANSFER'} navigate={navigate} /></PilotNavigationProvider></AppProviders>;
  const view = render(tree(true));
  await screen.findByRole('cell', { name: '仅展示' });
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'generic-only' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '审批类型' }));
  fireEvent.click(await screen.findByText('岗位变动', { selector: '.ant-select-item-option-content' }));
  view.rerender(tree(false));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('');
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ params: { query: expect.objectContaining({ q: '', approval_type: 'POSITION_TRANSFER' }) } })));
  view.rerender(tree(true));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('');
});


it('saves and registers the onboarding location with the displayed record version', async () => {
  let saved = false;
  let applied = false;
  get.mockImplementation(async (path: string) => ok(
    path.endsWith('/onboarding-work-locations')
      ? [{ onboarding_id: 12, work_location_id: saved ? 3 : null, version: applied ? 2 : saved ? 1 : 0, applied_at: applied ? '2026-11-11T00:00:00Z' : null }]
      : path.endsWith('/work-locations')
        ? { items: [{ id: 3, name: '测试总部', selectable: true }] }
        : path.includes('/person-links/')
          ? identity
          : { ...person, current_work_location: applied ? { id: 3, name: '测试总部', code: 'L3' } : null },
  ));
  put.mockImplementation(async () => {
    saved = true;
    return ok({ onboarding_id: 12, work_location_id: 3, version: 1 });
  });
  post.mockImplementationOnce(async () => {
    applied = true;
    return ok({ onboarding_id: 12, work_location_id: 3, version: 2, applied_at: '2026-11-11T00:00:00Z' });
  });
  page('/people/7', { ...capabilities, operations: {
    ...capabilities.operations, 'hr.edit_person': true, 'organization.view_work_locations': true,
  } });
  fireEvent.click(await screen.findByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '入职地点' }));
  fireEvent.mouseDown(await screen.findByRole('combobox', { name: '入职记录 12 的工作地点' }));
  fireEvent.click(await screen.findByText('测试总部'));
  fireEvent.click(screen.getByRole('button', { name: '保存地点' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith(
    '/api/v1/hr/onboarding/{onboarding_id}/work-location',
    expect.objectContaining({
      params: { path: { onboarding_id: 12 } },
      body: { work_location_id: 3, expected_version: 0 },
    }),
  ));
  await waitFor(() => expect(screen.getByRole('button', { name: '保存地点' })).toBeDisabled());
  fireEvent.click(screen.getByRole('button', { name: '登记到人员主库' }));
  fireEvent.click(await screen.findByRole('button', { name: '确认登记' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    '/api/v1/hr/onboarding/{onboarding_id}/work-location/apply',
    expect.objectContaining({ params: { path: { onboarding_id: 12 } }, body: { expected_version: 1 } }),
  ));
  expect(await screen.findByText('已登记到人员主库')).toBeInTheDocument();
  await waitFor(() => expect(screen.getAllByText('测试总部').length).toBeGreaterThan(1));
});

it('formats feishu_source values, dates, attachments, and bank source references without raw JSON or technical keys', async () => {
  const hash = 'a'.repeat(64);
  get.mockResolvedValue(ok({
    ...person,
    dossier: { state: 'AVAILABLE', attachment_fields: [], approval_attachments: [], approved_info_review_required: false, values: { gender: '男', phone: null } },
    benefits: {
      bank_accounts: [{
        account_id: 9,
        bank_name: '中国银行',
        account_number: '****2749',
        branch_name: '测试支行',
        attachment: '飞书来源有附件',
        source: '飞书人员主库',
        state: 'VERIFIED',
        reason: null,
        source_records: ['feishu:recvtjQ9KyfYU1:中国银行卡号'],
        source_details: [{
          reference: 'feishu:recvtjQ9KyfYU1:中国银行卡号',
          bank_name: '中国银行',
          branch_name: '测试支行',
          has_attachment: true,
          attachments: [{ name: '中国银行卡.pdf', download_url: `/api/v1/hr/people/7/feishu-source/attachments/fld_bank/${hash}`, state: 'ARCHIVED' }],
        }],
      }],
      bank: {},
      benefits: {},
    },
    feishu_source: {
      state: 'AVAILABLE',
      source: 'FEISHU_PERSONNEL_MASTER',
      source_record_id: 'recvtjQ9KyfYU1',
      mapped_field_count: 6,
      last_success_at: '2026-12-03T08:00:00Z',
      last_attempt_at: '2026-12-03T08:00:00Z',
      failure_reason: null,
      fields: [
        { name: '专业', value: [{ text: '电子信息工程', type: 'text' }], redacted: false },
        { name: '交付线归属 (自动)', value: { type: 1, value: [{ text: '标注交付线', type: 'text' }] }, redacted: false },
        { name: '社保购买开始日期', value: 1788192000000, redacted: false },
        { name: '出勤状态关联', value: { link_record_ids: null }, redacted: false },
        { name: '入职 PM', value: [{ id: 'ou_abc', name: '李经理', en_name: 'Li', avatar_url: 'https://example.test/a.png' }], redacted: false },
        { name: '身份证正反面pdf文件', value: [{ name: '证件.pdf', download_url: `/api/v1/hr/people/7/feishu-source/attachments/fld_id/${hash}`, state: 'ARCHIVED' }], redacted: false },
        { name: '其他银行卡正反面pdf文件', value: [], redacted: false },
      ],
    },
  }));
  page('/people/7');
  fireEvent.click(await screen.findByRole('tab', { name: '银行资料' }));
  expect(await screen.findByText('飞书人员主库 · 中国银行卡号')).toBeInTheDocument();
  expect(screen.getByText('来源 1（飞书人员主库 · 中国银行卡号）')).toBeInTheDocument();
  expect(screen.queryByText(/recvtjQ9KyfYU1/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('tab', { name: '薪资与保障' }));
  expect(await screen.findByText('2026-09-01')).toBeInTheDocument();
  expect(screen.queryByText('1788192000000')).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '飞书来源' }));
  expect(await screen.findByText('飞书人员主库多维表')).toBeInTheDocument();
  expect(screen.getByText('电子信息工程')).toBeInTheDocument();
  expect(screen.getByText('标注交付线')).toBeInTheDocument();
  expect(screen.getByText('李经理')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: '证件.pdf' })).toHaveAttribute('href', `/api/v1/hr/people/7/feishu-source/attachments/fld_id/${hash}`);
  expect(screen.queryByText(/ou_abc|avatar_url|link_record_ids|FEISHU_PERSONNEL_MASTER|\[\]/)).not.toBeInTheDocument();
});

it('formats pure approval dates without 00:00, includes resignation/remote reasons, and exposes WAITING/APPLIED filters', async () => {
  get.mockResolvedValue(ok({
    items: [
      {
        ...approval,
        instance_code: 'res-1',
        approval_type: 'RESIGNATION',
        serial_number: '202612040109',
        effective_at: null,
        form_detail: { last_workday: '2026-12-10T00:00:00+08:00', reason: '个人职业规划' },
      },
      {
        ...approval,
        instance_code: 'rem-1',
        approval_type: 'REMOTE_WORK',
        serial_number: '202612040110',
        effective_at: null,
        form_detail: {
          outing_type: '居家办公',
          duration: '8',
          duration_unit: 'HOUR',
          start_at: '2026-12-05T09:00:00+08:00',
          end_at: '2026-12-05T18:00:00+08:00',
          reason: '配合社区检修',
        },
      },
    ],
    count: 2,
    pending_reads: 0,
    read_failures: 0,
    statistics: { pending: 0, approved: 2, waiting: 1, needs_attention: 0, observed: 0 },
  }));
  page('/hr-approvals/resignation');
  expect(await screen.findByText('个人职业规划')).toBeInTheDocument();
  expect(screen.getByText('最后工作日 2026-12-10')).toBeInTheDocument();
  expect(screen.getByText('2026-12-10')).toBeInTheDocument();
  expect(screen.getByText(/配合社区检修/)).toBeInTheDocument();
  expect(screen.queryByText(/2026-12-10 00:00|已读取申请内容/)).not.toBeInTheDocument();

  const erpSelect = screen.getByRole('combobox', { name: '系统同步状态' });
  fireEvent.mouseDown(erpSelect);
  fireEvent.change(erpSelect, { target: { value: '待生效' } });
  expect(await screen.findByText('待生效', { selector: '.ant-select-item-option-content' })).toBeInTheDocument();
  fireEvent.change(erpSelect, { target: { value: '已生效' } });
  expect(await screen.findByText('已生效', { selector: '.ant-select-item-option-content' })).toBeInTheDocument();
});

it('shows planned target copy for WAITING personnel change instead of 历史未采集', async () => {
  get.mockResolvedValue(ok({
    id: 55,
    person_id: 7,
    employee_no: 'MCE000000000004',
    person_name: '刘欣炆',
    change_type: 'RESIGNATION',
    status: 'WAITING',
    source_instance_code: null,
    effective_at: '2026-12-10T16:00:00Z',
    applied_at: null,
    created_at: '2026-12-04T06:00:00Z',
    result_version: null,
    before: {
      company_name: '测试公司',
      department_name: '数据部',
      position_name: '工程师',
      manager_name: null,
      work_location_name: '重庆',
      employment_status: 'LEAVING',
      probation_status: 'REGULAR',
      conversion_date: null,
    },
    after: {
      company_name: '测试公司',
      department_name: '数据部',
      position_name: '工程师',
      manager_name: null,
      work_location_name: '重庆',
      employment_status: 'LEFT',
      probation_status: 'REGULAR',
      conversion_date: null,
    },
    result_available: false,
    unprocessed_reason: '尚未生效，请核实业务处理状态',
    late_kind: null,
    can_release: false,
  }));
  page('/personnel-changes/55');
  expect(await screen.findByText('该异动尚未到生效时间（待生效）')).toBeInTheDocument();
  expect(screen.getAllByText('待生效时确认').length).toBeGreaterThan(0);
  expect(screen.queryByText('历史未采集')).not.toBeInTheDocument();
});

it('keeps full 10-column approval table within 1110px and syncs breadcrumbs from embedded or direct detail', async () => {
  clearApprovalReturnPath();
  rememberApprovalReturnPath(approvalCategoryPath('LEAVE'));

  get.mockResolvedValue(ok({
    items: [leaveApproval],
    count: 1,
    statistics: { pending: 0, approved: 1, waiting: 0, needs_attention: 0, observed: 0 },
  }));
  const view = render(
    <AppProviders>
      <PilotNavigationProvider path="/people/7">
        <ApprovalListPage embedded personId={7} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  const cell = await screen.findByRole('cell', { name: '请假' });
  const cols = Array.from(cell.closest('table')!.querySelectorAll('colgroup col'));
  const totalWidth = cols.reduce((sum, col) => sum + Number.parseInt((col as HTMLElement).style.width || '0', 10), 0);
  expect(totalWidth).toBeGreaterThan(0);
  expect(totalWidth).toBeLessThanOrEqual(1280);

  const overtimeDetail = {
    ...approval,
    instance_code: 'overtime-1',
    approval_type: 'OVERTIME' as const,
    serial_number: '202612040093',
    target: {},
    timeline: [],
  };
  let notified = 0;
  const onChanged = () => { notified += 1; };
  window.addEventListener(APPROVAL_RETURN_PATH_CHANGED_EVENT, onChanged);
  get.mockResolvedValue(ok(overtimeDetail));
  view.rerender(
    <AppProviders>
      <BusinessPages path="/hr-approvals/overtime-1" capabilities={capabilities} navigate={navigate} userId={1} />
    </AppProviders>,
  );
  expect(await screen.findByRole('heading', { name: '加班详情' })).toBeInTheDocument();
  await waitFor(() => expect(lastApprovalReturnPath()).toBe('/hr-approvals/types/OVERTIME_REQUEST'));
  expect(notified).toBeGreaterThan(0);
  window.removeEventListener(APPROVAL_RETURN_PATH_CHANGED_EVENT, onChanged);
});

it.each([
  'BUSINESS_TRIP',
  'SALARY_ADJUSTMENT',
  'REMOTE_WORK',
  'PERSONAL_INFO_CHANGE',
  'LEAVE',
  'OVERTIME',
] as const)('persists standalone %s approval filters per account without cross-user leakage and supports clear', async approvalType => {
  const renderAccount = (userId: number, path: string, type?: typeof approvalType) => (
    <AppProviders>
      <PilotNavigationProvider key={userId} path={path} userId={userId}>
        {type ? <ApprovalListPage key={type} approvalType={type} navigate={navigate} /> : <div data-testid="other-page" />}
      </PilotNavigationProvider>
    </AppProviders>
  );
  const routePath = approvalCategoryPath(approvalType);
  const view = render(renderAccount(101, routePath, approvalType));
  await screen.findByLabelText('搜索审批');
  expect(screen.queryByRole('button', { name: '清除条件' })).not.toBeInTheDocument();

  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: `kw-${approvalType}` } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/integrations/feishu/approvals',
    expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: approvalType, q: `kw-${approvalType}` }) } }),
  ));
  expect(screen.getByRole('button', { name: '清除条件' })).toBeInTheDocument();

  // Unmount to another page and return under same account -> restored
  view.rerender(renderAccount(101, '/hr-approvals/instance-A'));
  expect(screen.getByTestId('other-page')).toBeInTheDocument();
  view.rerender(renderAccount(101, routePath, approvalType));
  await waitFor(() => expect(screen.getByLabelText('搜索审批')).toHaveValue(`kw-${approvalType}`));

  // Different approval category stays isolated
  const otherType = approvalType === 'BUSINESS_TRIP' ? 'REMOTE_WORK' : 'BUSINESS_TRIP';
  view.rerender(renderAccount(101, approvalCategoryPath(otherType), otherType));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('');

  // Account switch -> zero cross-user leakage (module-level cache is gone)
  view.rerender(renderAccount(202, routePath, approvalType));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/integrations/feishu/approvals',
    expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: approvalType, q: '', offset: 0 }) } }),
  ));
  expect(screen.getByLabelText('搜索审批')).toHaveValue('');

  // Clear button resets persisted query
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'temp' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  fireEvent.click(await screen.findByRole('button', { name: '清除条件' }));
  await waitFor(() => expect(screen.getByLabelText('搜索审批')).toHaveValue(''));
  expect(screen.queryByRole('button', { name: '清除条件' })).not.toBeInTheDocument();
});

it('does not overwrite lastApprovalReturnPath when opening an approval from embedded person detail', async () => {
  clearApprovalReturnPath();
  rememberApprovalReturnPath(approvalCategoryPath('PROBATION_CONVERSION'));
  get.mockResolvedValue(ok({
    items: [leaveApproval],
    count: 1,
    statistics: { pending: 0, approved: 1, waiting: 0, needs_attention: 0, observed: 0 },
  }));
  render(
    <AppProviders>
      <PilotNavigationProvider path="/people/7" userId={1}>
        <ApprovalListPage embedded personId={7} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  const cell = await screen.findByRole('cell', { name: '请假' });
  fireEvent.click(cell.closest('tr')!);
  expect(navigate).toHaveBeenCalledWith('/hr-approvals/leave-1');
  expect(lastApprovalReturnPath()).toBe(approvalCategoryPath('PROBATION_CONVERSION'));
});

it('persists PersonDetailPage selected tab and nested attendance sub-tab per person and account', async () => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation((path: string, options?: { params?: { path?: { person_id?: number } } }) =>
    path.endsWith('/attendance')
      ? Promise.resolve(ok({ state: 'NOT_CONNECTED', month: '2026-11', source: 'FEISHU_PERSONAL_ATTENDANCE', daily: [], history: [], can_refresh: true }))
      : path === '/api/v1/hr/people/{person_id}'
        ? Promise.resolve(ok({ ...person, person_id: options?.params?.path?.person_id ?? person.person_id }))
        : originalGet(path, options));
  const renderPerson = (path: string, userId = 1) => (
    <AppProviders>
      <PilotNavigationProvider key={userId} path={path} userId={userId}>
        <BusinessPages path={path} capabilities={capabilities} navigate={navigate} userId={userId} approvalDirectory={directory} />
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderPerson('/people/7', 1));
  fireEvent.click(await screen.findByRole('tab', { name: '飞书出勤记录' }));
  fireEvent.click(await screen.findByRole('tab', { name: '请假记录' }));
  await waitFor(() => expect(screen.getByRole('tab', { name: '请假记录' })).toHaveAttribute('aria-selected', 'true'));

  // Navigate away and return to /people/7 -> restores both outer tab and inner attendance sub-tab
  view.rerender(renderPerson('/hr-approvals/instance-A', 1));
  await screen.findByRole('heading', { name: '事件时间线' });
  view.rerender(renderPerson('/people/7', 1));
  expect(await screen.findByRole('tab', { name: '飞书出勤记录' })).toHaveAttribute('aria-selected', 'true');
  expect(await screen.findByRole('tab', { name: '请假记录' })).toHaveAttribute('aria-selected', 'true');

  // Different person starts on basic tab
  view.rerender(renderPerson('/people/8', 1));
  expect(await screen.findByRole('tab', { name: '基本资料' })).toHaveAttribute('aria-selected', 'true');

  // Different account starts on basic tab
  view.rerender(renderPerson('/people/7', 2));
  expect(await screen.findByRole('tab', { name: '基本资料' })).toHaveAttribute('aria-selected', 'true');
});

it.each([
  ['/project-people', '返回在项人员', '/project-people'],
  ['/project-intern-pool', '返回可用人员', '/project-intern-pool'],
  ['/hr-approvals/instance-A', '返回审批详情', '/hr-approvals/instance-A'],
  ['/personnel-changes/9', '返回人事异动', '/personnel-changes/9'],
  ['/hr/onboarding/77', '返回入职清单', '/hr/onboarding'],
  ['/hr/candidates/42', '返回候选人详情', '/hr/candidates/42'],
  ['/directory-sync', '返回飞书同步中心', '/directory-sync'],
])('shows cross-module back button on PersonDetailPage when entered from %s', async (fromPath, expectedLabel, expectedTarget) => {
  const renderPath = (path: string) => (
    <AppProviders>
      <PilotNavigationProvider path={path} userId={1}>
        {path === '/people/7'
          ? <BusinessPages path={path} capabilities={capabilities} navigate={navigate} userId={1} approvalDirectory={directory} />
          : <div data-testid="origin" />}
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderPath(fromPath));
  expect(screen.getByTestId('origin')).toBeInTheDocument();
  view.rerender(renderPath('/people/7'));
  const backButton = await screen.findByRole('button', { name: expectedLabel });
  fireEvent.click(backButton);
  expect(navigate).toHaveBeenLastCalledWith(expectedTarget);
});

it.each([
  ['/people/7', '返回人员详情', '/people/7'],
  ['/personnel-changes/9', '返回人事异动', '/personnel-changes/9'],
])('shows cross-module back button on ApprovalDetailPage when entered from %s', async (fromPath, expectedLabel, expectedTarget) => {
  const renderPath = (path: string) => (
    <AppProviders>
      <PilotNavigationProvider path={path} userId={1}>
        {path === '/hr-approvals/instance-A'
          ? <BusinessPages path={path} capabilities={capabilities} navigate={navigate} userId={1} approvalDirectory={directory} />
          : <div data-testid="origin" />}
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderPath(fromPath));
  view.rerender(renderPath('/hr-approvals/instance-A'));
  const backButton = await screen.findByRole('button', { name: expectedLabel });
  fireEvent.click(backButton);
  expect(navigate).toHaveBeenLastCalledWith(expectedTarget);
});

it('shows cross-module back button to person detail on PersonnelChangeDetailPage when entered from /people/7', async () => {
  get.mockResolvedValue(ok({ ...change, before: summary, after: summary, source_instance_code: 'instance-A', result_available: true, unprocessed_reason: null }));
  const renderPath = (path: string) => (
    <AppProviders>
      <PilotNavigationProvider path={path} userId={1}>
        {path === '/personnel-changes/9'
          ? <BusinessPages path={path} capabilities={capabilities} navigate={navigate} userId={1} approvalDirectory={directory} />
          : <div data-testid="origin" />}
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderPath('/people/7'));
  view.rerender(renderPath('/personnel-changes/9'));
  const backButton = await screen.findByRole('button', { name: '返回人员详情' });
  fireEvent.click(backButton);
  expect(navigate).toHaveBeenLastCalledWith('/people/7');
});

it('shows attendance subject mismatch warning even when metadata_status is READ and translates metadata read errors', async () => {
  get.mockResolvedValueOnce(ok({
    ...approval,
    instance_code: 'leave-subject-unmatched',
    approval_type: 'LEAVE',
    metadata_status: 'READ',
    metadata_error_code: 'approval_subject_unmatched',
    target: {},
    timeline: [],
  }));
  const view = page('/hr-approvals/leave-subject-unmatched');
  expect(await screen.findByText('审批人员关联待核对')).toBeInTheDocument();
  expect(screen.getAllByText('飞书身份与人员主库关联待核对').length).toBeGreaterThan(0);

  get.mockResolvedValueOnce(ok({
    ...approval,
    instance_code: 'leave-read-failed',
    approval_type: 'LEAVE',
    metadata_status: 'FAILED',
    metadata_error_code: 'approval_read_rejected',
    target: {},
    timeline: [],
  }));
  view.rerender(
    <AppProviders>
      <BusinessPages path="/hr-approvals/leave-read-failed" capabilities={capabilities} navigate={navigate} userId={1} />
    </AppProviders>,
  );
  expect(await screen.findByText('飞书审批读取权限或请求被拒绝')).toBeInTheDocument();
  expect(screen.queryByText(/approval_read_rejected|approval_subject_unmatched/)).not.toBeInTheDocument();
});

it('isolates global candidate navigation, /hr/candidates routes, and person candidate links behind hr.view_onboarding_candidates', async () => {
  const pmCaps: Capabilities = {
    ...EMPTY_CAPABILITIES,
    operations: {
      'annotation.view_project': true,
      'hr.view_people': true,
      'hr.view_onboarding_cases': true,
      'hr.assess_onboarding_candidates': true,
      'hr.view_onboarding_candidates': false,
      'hr.view_formal_candidate_register': false,
    },
  };
  const items = buildNavigation({ capabilities: pmCaps, canReadAudit: false, approvalDefinitions: directoryItems });
  const hrChildren = items.find(item => item.key === 'hr-management')?.children ?? [];
  expect(hrChildren.some(item => item.key === '/hr/candidates')).toBe(false);

  const deniedView = page('/hr/candidates', pmCaps);
  expect(await screen.findByText(/权限|无权|无法访问/)).toBeInTheDocument();
  deniedView.unmount();

  const detailDenied = page('/hr/candidates/42', pmCaps);
  expect(await screen.findByText(/权限|无权|无法访问/)).toBeInTheDocument();
  detailDenied.unmount();

  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/onboarding-samples') {
      return Promise.resolve(ok([{
        id: 10,
        candidate_id: 42,
        recruitment_number: 'R-42',
        project: '隔离项目',
        recruiter: '招聘甲',
        training_passed_date: '2026-11-18',
        account: { status: 'activated' },
        contract_status: 'signed',
      }]));
    }
    return Promise.resolve(ok(person));
  });

  const withoutCandidatePerm = render(
    <AppProviders><PersonDetailPage id={7} capabilities={pmCaps} navigate={navigate} /></AppProviders>,
  );
  fireEvent.click(await screen.findByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '招聘来源' }));
  expect(await screen.findByText('R-42')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '查看入职办理' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '查看候选记录' })).not.toBeInTheDocument();
  withoutCandidatePerm.unmount();

  const hrCaps: Capabilities = {
    ...pmCaps,
    operations: { ...pmCaps.operations, 'hr.view_onboarding_candidates': true },
  };
  render(<AppProviders><PersonDetailPage id={7} capabilities={hrCaps} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '招聘来源' }));
  const linkBtn = await screen.findByRole('button', { name: '查看候选记录' });
  fireEvent.click(linkBtn);
  expect(navigate).toHaveBeenCalledWith('/hr/candidates/42');
});

it('shows backfill modal with enabled_from safety notice on writable approval pages, auto-closes on submit, and displays live progress', async () => {
  post.mockResolvedValue(ok({
    job_ids: [88],
    queued_count: 1,
    start_date: '2026-11-01',
    through_date: '2026-11-30',
    approval_types: ['RESIGNATION'],
  }));
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/integrations/feishu/approvals') {
      return Promise.resolve(ok({
        count: 1,
        items: [{ ...approval, approval_type: 'RESIGNATION' }],
        statistics: { pending: 1, approved: 0, waiting: 0, attention: 0, observed: 1 },
        history_read_state: 'READING',
        history_progress: {
          state: 'READING',
          discovered_count: 30,
          completed_count: 12,
          failed_count: 0,
          pending_count: 18,
          start_date: '2026-11-01',
          through_date: '2026-11-30',
        },
        pending_reads: 18,
        can_backfill: true,
      }));
    }
    return Promise.resolve(ok(person));
  });

  page('/hr-approvals/resignation');
  expect(await screen.findByText(/正在补读历史审批：已读取 12 \/ 共发现 30 条，剩余 18 条/)).toBeVisible();

  fireEvent.click(screen.getByRole('button', { name: '补读历史审批' }));
  expect(await screen.findByText(/早于系统启用起点的历史审批单导入后仅作只读留存展示/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: '开始补读' }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      '/api/v1/integrations/feishu/approvals/attendance-history/backfill',
      expect.objectContaining({
        body: expect.objectContaining({ approval_types: ['RESIGNATION'] }),
      }),
    ),
  );
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
});

it('shows distinct read-only detail copy for leave vs business trip and collapses consecutive duplicate API_CONFIRMED timeline rows', async () => {
  get.mockImplementation((path: string, opts?: { params?: { path?: { instance_code?: string } } }) => {
    const code = opts?.params?.path?.instance_code;
    if (path === '/api/v1/integrations/feishu/approvals/{instance_code}' && code === 'leave-1') {
      return Promise.resolve(ok({
        ...approval,
        instance_code: 'leave-1',
        approval_type: 'LEAVE',
        timeline: [],
      }));
    }
    if (path === '/api/v1/integrations/feishu/approvals/{instance_code}' && code === 'trip-1') {
      return Promise.resolve(ok({
        ...approval,
        instance_code: 'trip-1',
        approval_type: 'BUSINESS_TRIP',
        timeline: [
          {
            id: 101,
            transport: 'API_CONFIRMED',
            feishu_status: 'PENDING',
            erp_status: 'PENDING_APPROVAL',
            reason: '',
            occurred_at: '2026-12-10T01:00:00Z',
            received_at: '2026-12-10T01:00:00Z',
            last_checked_at: '2026-12-10T01:10:00Z',
            check_count: 2,
          },
          {
            id: 102,
            transport: 'API_CONFIRMED',
            feishu_status: 'PENDING',
            erp_status: 'PENDING_APPROVAL',
            reason: '',
            occurred_at: '2026-12-10T01:15:00Z',
            received_at: '2026-12-10T01:15:00Z',
            last_checked_at: '2026-12-10T01:15:00Z',
            check_count: 1,
          },
        ],
      }));
    }
    return Promise.resolve(ok(person));
  });

  const leaveView = page('/hr-approvals/leave-1');
  expect(
    await screen.findByText('仅作记录展示，不自动改档案；已关联至该员工「飞书出勤记录」供核对。'),
  ).toBeVisible();
  leaveView.unmount();

  page('/hr-approvals/trip-1');
  expect(
    await screen.findByText('仅作记录展示，不自动改档案。'),
  ).toBeVisible();
  expect(await screen.findByText(/官方接口复核（最近复核于.*累计复核 3 次）/)).toBeVisible();
});

it('shows Feishu source reference, exact unmatched reason, and rematch action on unmatched approvals', async () => {
  const unmatchedEntry = {
    ...approval,
    instance_code: 'inst-unmatched-1',
    approval_type: 'POSITION_TRANSFER',
    metadata_status: 'READ',
    person_id: null,
    employee_no: null,
    person_name: null,
    subject_ref_name: '张三',
    subject_ref_employee_no: 'MCE88888',
    unmatched_reason_code: 'company_mismatch',
    unmatched_reason: '该员工主库「所属公司」为空或与当前审批配置主体不一致，请在人员主库核对所属公司',
    target: {},
    timeline: [],
  };
  let rematched = false;
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/integrations/feishu/approvals') {
      return Promise.resolve(ok({
        count: 1,
        items: [unmatchedEntry],
        statistics: { pending: 1, approved: 0, waiting: 0, needs_attention: 0, observed: 1 },
      }));
    }
    if (path === '/api/v1/integrations/feishu/approvals/{instance_code}') {
      return Promise.resolve(ok(rematched ? {
        ...unmatchedEntry,
        person_id: 7,
        employee_no: 'MCE88888',
        person_name: '张三',
        subject_ref_name: null,
        subject_ref_employee_no: null,
        unmatched_reason_code: null,
        unmatched_reason: null,
      } : unmatchedEntry));
    }
    return Promise.resolve(ok(person));
  });
  post.mockImplementation(async (path: string) => {
    if (path === '/api/v1/integrations/feishu/approvals/{instance_code}/rematch') {
      rematched = true;
      return ok({
        ...unmatchedEntry,
        person_id: 7,
        employee_no: 'MCE88888',
        person_name: '张三',
        subject_ref_name: null,
        subject_ref_employee_no: null,
        unmatched_reason_code: null,
        unmatched_reason: null,
      });
    }
    return ok({});
  });

  const listView = page('/hr-approvals/transfer');
  expect(await screen.findByText('未匹配（飞书原单：张三 / 工号：MCE88888）')).toBeInTheDocument();
  expect(screen.getByText(/所属公司.*为空或与当前审批配置主体不一致/)).toBeInTheDocument();
  listView.unmount();

  page('/hr-approvals/inst-unmatched-1');
  expect(await screen.findByText('审批记录尚未匹配人员')).toBeVisible();
  expect(screen.getByText(/未匹配原因：.*所属公司/)).toBeVisible();
  expect(screen.getByText(/飞书原单参考：姓名：张三 \/ 飞书工号：MCE88888/)).toBeVisible();
  expect(screen.getByText('未匹配（飞书原单：张三 / 工号：MCE88888）')).toBeVisible();

  fireEvent.click(screen.getByRole('button', { name: '去人员主库核对' }));
  expect(navigate).toHaveBeenCalledWith('/people?search=MCE88888');

  fireEvent.click(screen.getByRole('button', { name: '重新匹配' }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      '/api/v1/integrations/feishu/approvals/{instance_code}/rematch',
      { params: { path: { instance_code: 'inst-unmatched-1' } } },
    ),
  );
  expect(await screen.findByRole('button', { name: '张三' })).toBeVisible();
  expect(screen.queryByText('审批记录尚未匹配人员')).not.toBeInTheDocument();
});

it('separates structured approval summary from 2-line clamped long reasons with scrollable tooltip preview', async () => {
  const longReason = '第一行紧急交付项目加班说明：完成 5000 条标注质检复核。\n第二行补充说明：同步整理异常样本并回传客户验收报告，避免影响次日上线节点。'.repeat(4);
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/integrations/feishu/approvals') {
      return Promise.resolve(ok({
        count: 2,
        items: [
          {
            ...approval,
            instance_code: 'ot-long-1',
            approval_type: 'OVERTIME',
            serial_number: '202612110001',
            form_detail: {
              overtime_type: '工作日加班',
              duration: '4',
              duration_unit: 'HOUR',
              start_at: '2026-12-10T18:30:00+08:00',
              end_at: '2026-12-10T22:30:00+08:00',
              reason: longReason,
            },
          },
          {
            ...approval,
            instance_code: 'trip-long-2',
            approval_type: 'BUSINESS_TRIP',
            serial_number: '202612110002',
            form_detail: {
              trip_type: '项目驻场',
              departure: '重庆',
              destination: '上海',
              date_interval: '2026-12-12 ~ 2026-12-15',
              reason: '拜访客户沟通年度交付方案',
            },
          },
        ],
        statistics: { pending: 0, approved: 2, waiting: 0, needs_attention: 0, observed: 2 },
      }));
    }
    return Promise.resolve(ok(person));
  });

  const { container } = render(
    <AppProviders>
      <PilotNavigationProvider path={approvalCategoryPath('OVERTIME')} userId={1}>
        <ApprovalListPage approvalType="OVERTIME" navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByText('工作日加班 · 4小时 · 2026-12-10 18:30 ~ 2026-12-10 22:30')).toBeInTheDocument();
  expect(screen.getByText('项目驻场 · 重庆 → 上海 · 2026-12-12 ~ 2026-12-15')).toBeInTheDocument();

  const headlines = container.querySelectorAll('.hr-approval-form-headline');
  const notes = container.querySelectorAll('.hr-approval-form-note');
  expect(headlines).toHaveLength(2);
  expect(notes).toHaveLength(2);
  expect(headlines[0].textContent).not.toContain('紧急交付项目加班说明');
  expect(notes[0].textContent).toContain('第一行紧急交付项目加班说明');

  // Hovering the form cell previews the full reason in a scrollable tooltip; clicking row still opens detail.
  fireEvent.mouseEnter(notes[0]);
  expect(await screen.findByRole('tooltip')).toHaveTextContent('第二行补充说明：同步整理异常样本');

  fireEvent.click(headlines[0]);
  expect(navigate).toHaveBeenCalledWith('/hr-approvals/ot-long-1');
});
