import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { fillDateInput } from '../../test/dateInput';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import BusinessPages from '../projects/BusinessPages';
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import type { Capabilities, Schema } from '../projects/api';
import { buildNavigation } from '../../app/navigation';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import { ApprovalListPage } from './ApprovalListPage';

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const approval: Schema['ApprovalDisplayEntry'] = { instance_code: 'instance-A', latest_event_id: 1, serial_number: null, approval_type: 'POSITION_TRANSFER', person_id: null, employee_no: null, person_name: null, feishu_status: 'PENDING', erp_status: 'OBSERVED', metadata_status: 'NOT_READ', metadata_error_code: '', occurred_at: null, received_at: '2026-10-13T00:00:00Z', effective_at: null, personnel_change_ids: [], read_only: true, can_retry_execution: false };
const person: Schema['PersonDetail'] = { person_id: 7, name: '合成员工', employee_no: 'E007', status: 'ACTIVE', employment_status: 'EMPLOYED', probation_status: 'UNKNOWN', employment_type: '', job_level: '', hire_date: null, conversion_date: null, created_at: '2026-10-13T00:00:00Z', person_type: 'EMPLOYEE', organization_id: null, position_id: null, position_name: null, manager_id: null, current_company: null, current_department: null, current_position: null, assignment_version: 0, assignment_status: 'NO_CURRENT_ASSIGNMENT', assignment_issue: null };
const linkState: Schema['PersonLinkStateOut'] = { state: 'UNLINKED', verified_at: null, reason: '尚未关联', technical: null };
const identity: Schema['PersonLinkPersonOut'] = { person, person_id: 7, name: person.name, employee_no: person.employee_no, company_id: null, links: { login: linkState, hr: linkState }, login_access: 'NOT_PROVISIONED', can_preview: false, can_confirm: false };
const change: Schema['PersonnelChangeEntry'] = { id: 9, person_id: 7, employee_no: 'E007', person_name: '合成员工', change_type: 'ASSIGNMENT', status: 'APPLIED', source_instance_code: null, effective_at: null, applied_at: '2026-10-13T00:00:00Z', created_at: '2026-10-13T00:00:00Z', result_version: 1 };
const summary: Schema['PersonnelChangeSummary'] = { company_id: null, company_name: null, department_id: null, department_name: null, position_id: null, position_name: null, manager_id: null, manager_name: null, employment_status: null, probation_status: null, conversion_date: null };
const capabilities: Capabilities = { ...EMPTY_CAPABILITIES, operations: { 'hr.view_people': true, 'hr.view_assignment_history': true, 'integration.view_approval_events': true, 'integration.view_sync': true } };
const navigate = vi.fn();
function rememberedPage(path: string, account = 'a') {
  return <AppProviders><PilotNavigationProvider key={account} path={path}><BusinessPages path={path} capabilities={capabilities} navigate={navigate} userId={1} /></PilotNavigationProvider></AppProviders>;
}
function page(path: string, caps: Capabilities = capabilities) { return render(<AppProviders><BusinessPages path={path} capabilities={caps} navigate={navigate} userId={1} /></AppProviders>); }
beforeEach(() => { vi.clearAllMocks(); get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/approvals') ? { items: [approval], count: 41, summary: { OBSERVED: 41 }, statistics: { pending: 40, approved: 1, waiting: 0, needs_attention: 0, observed: 41 } } : path.endsWith('/assignments') ? { items: [], count: 0 } : path.endsWith('/personnel-changes') ? { items: [change], count: 1 } : path.endsWith('/personnel-changes/{change_id}') ? { ...change, before: { ...summary, department_name: '原部门', work_location_name: '历史办公点' }, after: { ...summary, department_name: '新部门', work_location_name: '新办公点' }, result_available: true, unprocessed_reason: null } : path.includes('/approvals/') ? { ...approval, target: {}, timeline: [{ id: 1, event_version: 1, feishu_status: 'PENDING', erp_status: 'OBSERVED', transport: 'SDK', occurred_at: null, received_at: approval.received_at }], unprocessed_reason: 'observed_only' } : path.includes('/person-links/') ? identity : person))); });

it('provides scoped HR destinations and removes identity linking even when its old flag is true', () => {
  const items = buildNavigation({ capabilities: {
    ...capabilities, manage_person_links: true,
    operations: { ...capabilities.operations, 'hr.view_onboarding_candidates': true, 'hr.view_onboarding_cases': true },
  }, canReadAudit: false });
  expect(items.find(item => item.key === 'hr-management')?.children?.map(item => item.key)).toEqual([
    '/hr/candidates', '/hr/onboarding', '/hr/contracts',
    '/people', '/hr-approvals', '/personnel-changes', '/directory-sync',
  ]);
  expect(items.find(item => item.key === 'hr-management')?.children?.find(item => item.key === '/hr-approvals')?.children?.map(item => [item.key, item.label])).toEqual([
    ['/hr-approvals/onboarding', '入职'], ['/hr-approvals/probation', '转正'], ['/hr-approvals/transfer', '调岗'], ['/hr-approvals/resignation', '离职'],
  ]);
});
it('shows separate statuses, unknown metadata, server-wide counts and keyboard row navigation', async () => {
  page('/hr-approvals/transfer');
  expect(await screen.findByRole('columnheader', { name: '飞书审批状态' })).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: 'ERP同步状态' })).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: '仅观察' })).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: '待审批' })).toBeInTheDocument();
  expect(screen.getAllByText('待读取').length).toBeGreaterThan(0);
  expect(screen.getAllByText('未匹配').length).toBeGreaterThan(0);
  expect(screen.getByText('40')).toBeInTheDocument();
  const row = screen.getByRole('cell', { name: '仅观察' }).closest('tr')!;
  fireEvent.keyDown(row, { key: 'Enter' });
  expect(navigate).toHaveBeenCalledWith('/hr-approvals/instance-A');
  fireEvent.click(row);
  expect(navigate).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole('button', { name: /刷新|同意|释放/ })).not.toBeInTheDocument();
});
it('sends ISO reception days and clears previous rows on a permission denial', async () => {
  page('/hr-approvals/transfer'); await screen.findByRole('cell', { name: '仅观察' });
  fillDateInput(screen.getByLabelText('接收日期起'), '2026-10-12');
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ received_from: '2026-10-12' }) } })));
  fireEvent.click(within(screen.getByLabelText('接收日期起').closest('.ant-picker')!).getByRole('button', { name: /清除|Clear/ }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ received_from: undefined }) } })));
  get.mockResolvedValue({ error: { detail: 'revoked' }, response: new Response('', { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText(/已清除页面资料/);
  expect(screen.queryByRole('cell', { name: '仅观察' })).not.toBeInTheDocument();
  const reads = get.mock.calls.length;
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'after denial' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  await act(async () => {});
  expect(get).toHaveBeenCalledTimes(reads);
});
it('shows safe approval details and explicitly distinguishes observation from execution', async () => {
  page('/hr-approvals/instance-A');
  expect(await screen.findByText("仅观察，未变更人事资料。")).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: '事件时间线' })).toBeInTheDocument();
  expect(screen.getAllByText('2026-10-13 08:00').length).toBeGreaterThan(0);
});
it('loads person tabs on demand with person-specific queries', async () => {
  page('/people/7');
  await screen.findByRole('heading', { name: '合成员工' });
  expect(screen.getByText('E007')).toBeInTheDocument();
  expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['基本资料', '任职记录', '关联审批', '人事异动', '身份与登录']);
  expect(get.mock.calls.every(([path]) => path === '/api/v1/hr/people/{person_id}')).toBe(true);
  fireEvent.click(screen.getByRole('tab', { name: '人事异动' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/hr/personnel-changes', expect.objectContaining({ params: { query: expect.objectContaining({ person_id: 7 }) } })));
  fireEvent.click(screen.getByRole('tab', { name: '关联审批' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ person_id: 7 }) } })));
  fireEvent.click(screen.getByRole('button', { name: '返回人员主库' }));
  expect(navigate).toHaveBeenCalledWith('/people');
});
it('does not expose tabs or load sections for denied permissions', async () => {
  page('/people/7', { ...EMPTY_CAPABILITIES, operations: { 'hr.view_people': true } });
  await screen.findByRole('heading', { name: '合成员工' });
  expect(screen.getAllByRole('tab')).toHaveLength(1);
  expect(get.mock.calls.every(([path]) => path === '/api/v1/hr/people/{person_id}')).toBe(true);
});
it('shows real before/after change evidence without inventing a source approval', async () => {
  page('/personnel-changes/9');
  expect(await screen.findByText('原部门')).toBeInTheDocument();
  expect(screen.getByText('历史办公点')).toBeInTheDocument();
  expect(screen.getByText('新办公点')).toBeInTheDocument();
  expect(screen.getByText('新部门')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /来源审批/ })).not.toBeInTheDocument();
});
it.each(['/people/7', '/person-links', '/hr-approvals', '/hr-approvals/onboarding', '/hr-approvals/probation', '/hr-approvals/transfer', '/hr-approvals/resignation', '/personnel-changes'])('denies removed or granular-only route %s in legacy mode', async path => {
  page(path, { ...capabilities, permissions_mode: 'LEGACY', manage_people: true, manage_person_links: true });
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it('keeps approval source links independently gated on the real change list', async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...change, source_instance_code: 'instance/source' }] }));
  const view = page('/personnel-changes');
  fireEvent.click(await screen.findByRole('button', { name: '来源审批' }));
  expect(navigate).toHaveBeenCalledWith('/hr-approvals/instance%2Fsource');
  expect(navigate).toHaveBeenCalledTimes(1);
  view.rerender(<AppProviders><BusinessPages path="/personnel-changes" capabilities={{ ...capabilities, operations: { 'hr.view_people': true, 'hr.view_assignment_history': true } }} navigate={navigate} userId={1} /></AppProviders>);
  expect(screen.queryByRole('button', { name: '来源审批' })).not.toBeInTheDocument();
});
it.each(['integration.view_approval_events', 'hr.view_assignment_history'])('requires the HR read intersection alongside %s', async operation => {
  page(operation.startsWith('integration') ? '/hr-approvals' : '/personnel-changes', { ...EMPTY_CAPABILITIES, operations: { [operation]: true } });
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});
it('sends server search, inclusive end date and page offset rather than filtering the loaded page', async () => {
  page('/hr-approvals/transfer'); await screen.findByRole('cell', { name: '仅观察' });
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'E007' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  fillDateInput(screen.getByLabelText('接收日期止'), '2026-10-13');
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ q: 'E007', received_to: '2026-10-13', offset: 0, limit: 20 }) } })));
  await screen.findByRole('cell', { name: '仅观察' });
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ offset: 20, q: 'E007' }) } })));
});

it.each(['/hr-approvals', '/hr-approvals/onboarding'])('shows the standalone empty onboarding page at %s without querying other approvals', async path => {
  page(path);
  expect(await screen.findByRole('heading', { name: '入职审批' })).toBeInTheDocument();
  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
  expect(screen.getByText('暂无入职审批')).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it.each([
  ['probation', '转正', 'PROBATION_CONVERSION'],
  ['transfer', '调岗', 'POSITION_TRANSFER'],
  ['resignation', '离职', 'RESIGNATION'],
])('opens the %s section with its server-side type filter and counts', async (path, label, approvalType) => {
  page(`/hr-approvals/${path}`);
  expect(await screen.findByRole('heading', { name: `${label}审批` })).toBeInTheDocument();
  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
  await screen.findByRole('cell', { name: '仅观察' });
  expect(get).toHaveBeenCalledExactlyOnceWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: approvalType, offset: 0, limit: 20 }) } }));
  expect(screen.queryByRole('combobox', { name: '审批类型' })).not.toBeInTheDocument();
  expect(screen.getByLabelText('待审批数量')).toHaveTextContent('40');
});

it('clears the previous category rows and filters while another standalone page loads', async () => {
  const view = page('/hr-approvals/transfer');
  await screen.findByRole('cell', { name: '仅观察' });
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'E007' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ params: { query: expect.objectContaining({ q: 'E007' }) } })));
  get.mockImplementation(() => new Promise(() => {}));
  view.rerender(<AppProviders><BusinessPages path="/hr-approvals/resignation" capabilities={capabilities} navigate={navigate} userId={1} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/approvals', expect.objectContaining({ params: { query: expect.objectContaining({ approval_type: 'RESIGNATION', q: '', offset: 0 }) } })));
  expect(screen.queryByRole('cell', { name: '仅观察' })).not.toBeInTheDocument();
});

it('returns an approval detail to the category identified by its real type', async () => {
  page('/hr-approvals/instance-A');
  await screen.findByRole('heading', { name: '事件时间线' });
  fireEvent.click(screen.getByRole('button', { name: '返回审批列表' }));
  expect(navigate).toHaveBeenCalledWith('/hr-approvals/transfer');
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
  expect(screen.getByText('入职异常')).toBeInTheDocument();
  expect(screen.getByText('待核对')).toBeInTheDocument();
  expect(screen.getAllByText('未确认').length).toBeGreaterThan(0);
  expect(screen.getByText('转正日期')).toBeInTheDocument();
  expect(screen.queryByText('试用期')).not.toBeInTheDocument();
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
  expect(screen.getByRole('cell', { name: '仅观察' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '重新核验' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /同意|驳回/ })).not.toBeInTheDocument();
});

it('preserves assignment warnings and paginates assignment records', async () => {
  const items = Array.from({ length: 11 }, (_, index) => ({
    assignment_id: index + 1, effective_from: '2026-01-01', effective_to: index === 0 ? '2026-11-20' : null,
    company_name_snapshot: '测试公司', department_name_snapshot: '测试部门',
    position_name_snapshot: '岗位' + (index + 1), manager_name_snapshot: null,
  }));
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/assignments') ? { count: 11, items } : { ...person, assignment_issue: '部门信息需核实' })));
  page('/people/7');
  expect(await screen.findByText('部门信息需核实')).toBeVisible();
  fireEvent.click(screen.getByRole('tab', { name: '任职记录' }));
  await screen.findByRole('cell', { name: '岗位1' });
  expect(screen.getByRole('cell', { name: '2026-11-19' })).toBeVisible();
  expect(screen.queryByRole('cell', { name: '岗位11' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle('2'));
  expect(await screen.findByRole('cell', { name: '岗位11' })).toBeVisible();
});

it.each(['probation', 'transfer', 'resignation'])('restores %s filters after real detail unmount, isolates other sections and accounts', async section => {
  const path = `/hr-approvals/${section}`;
  const view = render(rememberedPage(path));
  await screen.findByRole('cell', { name: '仅观察' });
  fireEvent.change(screen.getByLabelText('搜索审批'), { target: { value: 'Synthetic employee' } });
  fireEvent.keyDown(screen.getByLabelText('搜索审批'), { key: 'Enter' });
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '飞书审批状态' }));
  fireEvent.click(await screen.findByText('已通过', { selector: '.ant-select-item-option-content' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: 'ERP同步状态' }));
  fireEvent.click(await screen.findByText('已接收', { selector: '.ant-select-item-option-content' }));
  fillDateInput(screen.getByLabelText('接收日期起'), '2026-10-12');
  fillDateInput(screen.getByLabelText('接收日期止'), '2026-10-13');
  fireEvent.click(screen.getByTitle('2'));
  const query = { q: 'Synthetic employee', feishu_status: 'APPROVED', erp_status: 'RECEIVED', received_from: '2026-10-12', received_to: '2026-10-13', offset: 20, limit: 20 };
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ params: { query: expect.objectContaining(query) } })));
  view.rerender(rememberedPage('/hr-approvals/instance-A'));
  await screen.findByRole('heading', { name: '事件时间线' });
  expect(screen.queryByLabelText('搜索审批')).not.toBeInTheDocument();
  view.rerender(rememberedPage(path));
  await screen.findByRole('cell', { name: '仅观察' });
  expect(screen.getByLabelText('搜索审批')).toHaveValue('Synthetic employee');
  expect(screen.getByLabelText('接收日期起')).toHaveValue('2026-10-12');
  expect(screen.getByLabelText('接收日期止')).toHaveValue('2026-10-13');
  expect(screen.getByTitle('2')).toHaveClass('ant-pagination-item-active');
  expect(screen.getByRole('combobox', { name: '飞书审批状态' }).closest('.ant-select')).toHaveTextContent('已通过');
  expect(screen.getByRole('combobox', { name: 'ERP同步状态' }).closest('.ant-select')).toHaveTextContent('已接收');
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
  await screen.findByRole('cell', { name: '仅观察' });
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
  await screen.findByRole('cell', { name: '仅观察' });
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
