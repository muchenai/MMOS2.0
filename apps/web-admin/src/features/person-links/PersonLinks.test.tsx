import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import type { Schema } from '../projects/api';
import { PersonIdentityPanel } from './PersonIdentityPanel';
import { PersonLinkPreview } from './PersonLinkPreview';
import { MappingEditor } from '../organization-sync/MappingEditor';
import { MasterDataPage } from '../projects/MasterDataPage';
import { PersonDetailPage } from '../hr/PersonDetailPage';
import { PersonLinkBatch } from './PersonLinkBatch';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const caps = { ...EMPTY_CAPABILITIES, operations: { 'hr.view_people': true, 'hr.edit_person': true, 'integration.view_sync': true, 'integration.preview_sync': true, 'integration.manage_mapping': true } };
const state: Schema['PersonLinkStateOut'] = { state: 'UNLINKED', verified_at: null, reason: '尚未关联', technical: null };
const directory: Schema['PersonnelDirectoryEntry'] = { person_id: 12, name: '合成员工', employee_no: 'E012', person_type: 'INTERNAL', status: 'ACTIVE', employment_status: 'EMPLOYED', probation_status: 'UNKNOWN', conversion_date: null, organization_id: null, position_id: null, manager_id: null, position_name: null, current_company: null, current_department: null, current_position: null, assignment_version: 0, assignment_status: 'NO_CURRENT_ASSIGNMENT', assignment_issue: null };
const person: Schema['PersonLinkPersonOut'] = { person: directory, person_id: 12, name: '合成员工', employee_no: 'E012', company_id: 1, links: { login: state, hr: { ...state, state: 'LINKED' } }, login_access: 'NOT_PROVISIONED', can_preview: true, can_confirm: true };
const batch: Schema['PersonLinkBatchOut'] = { id: 42, company_id: 1, count: 2, profiles: ['login'], status: 'READY', version: 3, expires_at: '2099-10-19T10:00:00Z', error_code: '', selected_item_ids: [] };
const candidate: Schema['PersonLinkCandidateOut'] = { name: '飞书合成员工', employee_no: 'E012', technical: { app_id: 'app-test', tenant_key: 'tenant-test', open_id: 'ou-test', user_id: 'u-test', union_id: null }, department_labels: ['研发'], status: 'ACTIVE' };
const item: Schema['PersonLinkItemOut'] = { id: 61, person_id: 12, classification: 'READY', error_code: '', execution_status: 'PENDING', checked_at: null, display_refresh_status: 'NOT_REQUESTED', profiles: { login: { classification: 'READY', error_code: '', candidate, checked_at: null, retryable: false } } };
const blocked: Schema['PersonLinkItemOut'] = { ...item, id: 62, person_id: 13, classification: 'BLOCKED', error_code: 'MISSING_EMPLOYEE_NO', profiles: { login: { classification: 'BLOCKED', error_code: 'MISSING_EMPLOYEE_NO', candidate: null, checked_at: null, retryable: false } } };
function preview(ids = [12, 13], onClose = vi.fn(), onApplied = vi.fn()) { return render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><PersonLinkPreview personIds={ids} people={ids.map(id => ({ ...person, person_id: id }))} capabilities={caps} onClose={onClose} onApplied={onApplied} /></AppProviders></ConfigProvider>); }
beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string, options: { params?: { path?: { person_id?: number } } }) => Promise.resolve(ok(path.endsWith('/items') ? { count: 2, items: [item, blocked] } : path.endsWith('/history') ? { count: 0, items: [] } : path.includes('/previews/') ? batch : { ...person, person_id: options?.params?.path?.person_id ?? 12 })));
  post.mockResolvedValue(ok(batch));
});
it('keeps HR identity linked independently from login provisioning and handles null employee numbers', async () => {
  get.mockResolvedValue(ok({ ...person, employee_no: null, person: { ...directory, employee_no: null } }));
  render(<AppProviders><PersonIdentityPanel personId={12} capabilities={caps} /></AppProviders>);
  expect(await screen.findByText('人事审批身份')).toBeVisible();
  expect(screen.getByText('未开通')).toBeVisible();
  expect(screen.getByText('已关联')).toBeVisible();
  expect(screen.queryByRole('button', { name: '开通登录' })).not.toBeInTheDocument();
});
it('requires both current capability and server confirmation eligibility', async () => {
  render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><PersonLinkPreview personIds={[12]} people={[{ ...person, can_confirm: false }]} capabilities={caps} onClose={vi.fn()} onApplied={vi.fn()} /></AppProviders></ConfigProvider>);
  fireEvent.click(await screen.findByRole('button', { name: '生成预检' }));
  expect(await screen.findByRole('checkbox', { name: '选择人员 12' })).toBeDisabled();
});
it('does not select a person without a local employee number even for a stale ready result', async () => {
  render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><PersonLinkPreview personIds={[12]} people={[{ ...person, employee_no: null }]} capabilities={caps} onClose={vi.fn()} onApplied={vi.fn()} /></AppProviders></ConfigProvider>);
  fireEvent.click(await screen.findByRole('button', { name: '生成预检' }));
  expect(await screen.findByRole('checkbox', { name: '选择人员 12' })).toBeDisabled();
});
it('blocks more than 100 people before reading protected data', async () => {
  preview(Array.from({ length: 101 }, (_, index) => index + 1));
  await waitFor(() => expect(screen.getByText(/每批最多 100 人/)).toBeVisible());
  expect(get).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});
it('defaults only missing profiles and disables error categories from selection', async () => {
  preview();
  expect(await screen.findByRole('checkbox', { name: '通讯录身份' })).toBeChecked();
  expect(screen.getByRole('checkbox', { name: '人事审批身份' })).not.toBeChecked();
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  await waitFor(() => expect(screen.getByText('飞书合成员工')).toBeVisible());
  expect(screen.getByRole('checkbox', { name: '选择人员 13' })).toBeDisabled();
  expect(screen.getByRole('checkbox', { name: '选择人员 12' })).not.toBeChecked();
  expect(screen.getByRole('button', { name: '确认关联（0）' })).toBeDisabled();
});
it('shows a non-blocking name-difference hint only when candidate name differs from local name', async () => {
  const first = preview([12]);
  await screen.findByRole('checkbox', { name: '通讯录身份' });
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  expect(await screen.findByText('飞书姓名与本地不一致，请核对工号后确认')).toBeVisible();
  const choice = screen.getByRole('checkbox', { name: '选择人员 12' });
  expect(choice).toBeEnabled();
  fireEvent.click(choice);
  expect(screen.getByRole('button', { name: '确认关联（1）' })).toBeEnabled();
  first.unmount();

  get.mockResolvedValue(ok({ count: 1, items: [{ ...item, profiles: { login: { ...item.profiles.login, candidate: { ...candidate, name: person.name } } } }] }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><PersonLinkBatch initial={batch} people={[person]} capabilities={caps} onApplied={vi.fn()} onRecheck={vi.fn()} onClose={vi.fn()} /></AppProviders></ConfigProvider>);
  await screen.findByRole('checkbox', { name: '选择人员 12' });
  expect(screen.queryByText('飞书姓名与本地不一致，请核对工号后确认')).not.toBeInTheDocument();
});
it('confirms explicit item selection once and blocks duplicate confirmation while running', async () => {
  preview(); await screen.findByRole('checkbox', { name: '通讯录身份' });
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  const choice = await screen.findByRole('checkbox', { name: '选择人员 12' });
  choice.focus(); fireEvent.click(choice);
  post.mockImplementation(() => new Promise(() => {}));
  const confirm = screen.getByRole('button', { name: '确认关联（1）' });
  fireEvent.click(confirm); fireEvent.click(confirm);
  expect(confirm).toBeDisabled();
  expect(post).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/person-links/previews/{batch_id}/confirm', expect.objectContaining({ body: expect.objectContaining({ item_ids: [61], version: 3 }) }));
  expect(post).toHaveBeenCalledTimes(2);
});
it.each([401, 403, 404])('clears all candidates after confirmation returns %s and ignores pending responses', async status => {
  preview(); await screen.findByRole('checkbox', { name: '通讯录身份' });
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: '选择人员 12' }));
  post.mockResolvedValue({ error: { detail: 'denied' }, response: new Response('', { status }) });
  fireEvent.click(screen.getByRole('button', { name: '确认关联（1）' }));
  await waitFor(() => expect(screen.queryByText('飞书合成员工')).not.toBeInTheDocument());
  expect(screen.queryByRole('checkbox', { name: '选择人员 12' })).not.toBeInTheDocument();
});
it('discards a late preview after permissions change', async () => {
  preview(); await screen.findByRole('checkbox', { name: '通讯录身份' });
  let resolve: (value: ReturnType<typeof ok>) => void = () => {};
  post.mockImplementation(() => new Promise(done => { resolve = done; }));
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await act(async () => resolve(ok(batch)));
  expect(screen.queryByText('飞书合成员工')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /确认关联/ })).not.toBeInTheDocument();
});
it('cancels without any writes', async () => {
  const close = vi.fn(); preview([12], close);
  await screen.findByRole('checkbox', { name: '通讯录身份' });
  fireEvent.click(screen.getByRole('button', { name: /取\s*消/ })); expect(close).toHaveBeenCalledOnce(); expect(post).not.toHaveBeenCalled();
});
it('shows restricted login access without disclosing technical identity or enabling provisioning', async () => {
  get.mockResolvedValue(ok({ ...person, login_access: 'RESTRICTED' }));
  render(<AppProviders><PersonIdentityPanel personId={12} capabilities={caps} /></AppProviders>);
  expect(await screen.findByText('无权查看')).toBeVisible();
  expect(screen.queryByText('ou-test')).not.toBeInTheDocument();
});
it('renders partial failures separately from approval display refresh and supports rechecking', async () => {
  preview(); await screen.findByRole('checkbox', { name: '通讯录身份' });
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: '选择人员 12' }));
  const partial = { ...batch, status: 'PARTIAL', selected_item_ids: [61] };
  post.mockResolvedValue(ok(partial));
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/items') ? { count: 2, items: [{ ...item, execution_status: 'APPLIED', display_refresh_status: 'NOT_REQUESTED' }, { ...blocked, execution_status: 'FAILED' }] } : partial)));
  fireEvent.click(screen.getByRole('button', { name: '确认关联（1）' }));
  await waitFor(() => expect(screen.getByText('部分完成')).toBeVisible());
  expect((await screen.findAllByText('审批展示刷新：未请求')).length).toBeGreaterThan(0);
  expect(screen.getByRole('button', { name: '重新预检' })).toBeEnabled();
});
it('allows explicit unchanged verification without automatic selection', async () => {
  preview(); await screen.findByRole('checkbox', { name: '通讯录身份' });
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/items') ? { count: 1, items: [{ ...item, classification: 'UNCHANGED' }] } : batch)));
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  const choice = await screen.findByRole('checkbox', { name: '选择人员 12' });
  expect(choice).toBeEnabled();
  expect(choice).not.toBeChecked();
  expect(screen.getByRole('button', { name: '确认核验（0）' })).toBeDisabled();
  fireEvent.click(choice);
  fireEvent.click(screen.getByRole('button', { name: '确认核验（1）' }));
  expect(post).toHaveBeenLastCalledWith('/api/v1/integrations/feishu/person-links/previews/{batch_id}/confirm', expect.objectContaining({ body: expect.objectContaining({ item_ids: [61] }) }));
});

it('hides technical sections when the server strips optional evidence even for global managers', async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...item, profiles: { login: { ...item.profiles.login, candidate: { name: '普通候选', employee_no: 'E012', department_labels: [], status: 'ACTIVE', technical: null } } } }] }));
  render(<AppProviders><PersonLinkBatch initial={batch} people={[person]} capabilities={caps} onApplied={vi.fn()} onRecheck={vi.fn()} onClose={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('普通候选')).toBeVisible();
  expect(screen.queryByText('技术信息')).not.toBeInTheDocument();
});

it('explains confirmation expiry codes without echoing the backend code', async () => {
  preview(); await screen.findByRole('checkbox', { name: '通讯录身份' });
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: '选择人员 12' }));
  post.mockResolvedValue({ error: { detail: 'PREVIEW_EXPIRED' }, response: new Response('', { status: 409 }) });
  fireEvent.click(screen.getByRole('button', { name: '确认关联（1）' }));
  expect(await screen.findByText(/预检已过期，请重新预检/)).toBeVisible();
  expect(screen.queryByText(/PREVIEW_EXPIRED/)).not.toBeInTheDocument();
});

it('routes the legacy person mapping entry into verified preview without raw identity input', async () => {
  const config: Schema['SyncConfigurationOut'] = { id: 1, version: 1, company_id: 1, company_name: '测试公司', tenant_key: 'test', tenant_name: '测试飞书', authority_mode: 'ERP', read_enabled: true, writeback_enabled: false, approval_enabled: false, can_request_preview: true, can_manage_mapping: true, can_confirm_import: true, can_provision_accounts: false };
  get.mockResolvedValue(ok({ total: 0, items: [] }));
  render(<AppProviders><MappingEditor config={config} enabled onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const link = await screen.findByRole('link', { name: '前往人员关联预检' });
  expect(link).toHaveAttribute('href', '/people?identity_links=1');
  expect(screen.queryByRole('button', { name: '新建明确映射' })).not.toBeInTheDocument();
  expect(screen.queryByLabelText('飞书 open_id')).not.toBeInTheDocument();
});
it('preserves the HR-only list and never requests integration data without permission', async () => {
  get.mockResolvedValue(ok({ count: 1, items: [directory] }));
  render(<AppProviders><MasterDataPage kind="people" capabilities={{ ...EMPTY_CAPABILITIES, operations: { 'hr.view_people': true } }} /></AppProviders>);
  expect(await screen.findByRole('cell', { name: '合成员工' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /维护工具/ })).not.toBeInTheDocument();
  expect(screen.queryByText('身份批量关联')).not.toBeInTheDocument();
  expect(get.mock.calls.every(([path]) => path === '/api/v1/hr/people')).toBe(true);
});
it('switches explicitly to scoped link pagination, preserves HR columns and only selects the current page', async () => {
  get.mockImplementation((path: string, options: { params?: { query?: { offset?: number } } }) => Promise.resolve(ok(path.includes('/person-links/') ? { count: 21, items: [{ ...person, person_id: options.params?.query?.offset ? 13 : 12, person: { ...directory, person_id: options.params?.query?.offset ? 13 : 12 } }] } : { count: 1, items: [directory] })));
  render(<AppProviders><MasterDataPage kind="people" capabilities={caps} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: /维护工具/ }));
  fireEvent.click(await screen.findByText('身份批量关联'));
  expect(await screen.findByText(/仅显示同时具备人员、集成读取权限的人员/)).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: '公司职位' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('checkbox', { name: '选择人员 12' }));
  expect(screen.getByRole('button', { name: '预检已选人员（1/100）' })).toBeEnabled();
  fireEvent.click(screen.getByTitle('2'));
  expect(await screen.findByRole('checkbox', { name: '选择人员 13' })).not.toBeChecked();
  expect(screen.getByRole('button', { name: '预检已选人员（0/100）' })).toBeDisabled();
  expect(get.mock.calls.filter(([path]) => path.includes('/person-links/')).length).toBe(2);
  expect(get.mock.calls.some(([path]) => path.endsWith('/people/{person_id}'))).toBe(false);
});
it('refreshes approval display after applying and keeps batch results reviewable', async () => {
  const detail: Schema['PersonDetail'] = { can_edit_monthly_cost_label: false, ...directory, workExperienceSummary: null, employment_type: '', job_level: '', hire_date: null, created_at: '2026-10-19T00:00:00Z', benefits: null, projects: [] };
  let applied = false;
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/items') ? { count: 1, items: [{ ...item, execution_status: applied ? 'APPLIED' : 'PENDING', display_refresh_status: applied ? 'FAILED' : 'NOT_REQUESTED' }] } : path.endsWith('/approvals') ? { count: 0, items: [], summary: {}, statistics: { pending: 0, approved: 0, waiting: 0, needs_attention: 0, observed: 0 } } : path.includes('/person-links/') ? person : detail)));
  render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><PersonDetailPage id={12} capabilities={{ ...caps, operations: { ...caps.operations, 'integration.view_approval_events': true } }} navigate={vi.fn()} /></AppProviders></ConfigProvider>);
  fireEvent.click(await screen.findByRole('tab', { name: '关联审批' }));
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith('/approvals'))).toBe(true));
  fireEvent.click(screen.getByRole('tab', { name: '来源与身份' }));
  fireEvent.click(await screen.findByRole('tab', { name: '身份与登录' }));
  fireEvent.click(await screen.findByRole('button', { name: '核验关联' }));
  fireEvent.click(await screen.findByRole('button', { name: '生成预检' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: '选择人员 12' }));
  applied = true;
  post.mockResolvedValue(ok({ ...batch, status: 'SUCCEEDED', selected_item_ids: [61] }));
  fireEvent.click(screen.getByRole('button', { name: '确认关联（1）' }));
  expect(await screen.findByText('审批展示刷新：刷新失败（关联结果不变）')).toBeVisible();
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/approvals')).length).toBeGreaterThan(1));
});
it('invalidates an existing selection when fresh server eligibility is removed', async () => {
  const props = { initial: batch, people: [person], capabilities: caps, onApplied: vi.fn(), onRecheck: vi.fn(), onClose: vi.fn() };
  const view = render(<AppProviders><PersonLinkBatch {...props} /></AppProviders>);
  fireEvent.click(await screen.findByRole('checkbox', { name: '选择人员 12' }));
  expect(screen.getByRole('button', { name: '确认关联（1）' })).toBeEnabled();
  view.rerender(<AppProviders><PersonLinkBatch {...props} people={[{ ...person, can_confirm: false }]} /></AppProviders>);
  expect(screen.getByRole('button', { name: '确认关联（1）' })).toBeDisabled();
});
it('wraps plain Tab within the preview while skipping disabled controls and leaving browser shortcuts alone', async () => {
  preview();
  const cancel = await screen.findByRole('button', { name: /取\s*消/ });
  const close = screen.getByRole('button', { name: '关闭' });
  cancel.focus();
  fireEvent.keyDown(cancel, { key: 'Tab' });
  expect(document.activeElement).toBe(close);
  fireEvent.keyDown(close, { key: 'Tab', shiftKey: true });
  expect(document.activeElement).toBe(cancel);
  fireEvent.keyDown(cancel, { key: 'Tab', ctrlKey: true });
  expect(document.activeElement).toBe(cancel);
  fireEvent.click(screen.getByRole('checkbox', { name: '通讯录身份' }));
  expect(screen.getByRole('button', { name: '生成预检' })).toBeDisabled();
  close.focus(); fireEvent.keyDown(close, { key: 'Tab', shiftKey: true });
  expect(document.activeElement).toBe(cancel);
  fireEvent.click(screen.getByRole('checkbox', { name: '通讯录身份' }));
  fireEvent.click(screen.getByRole('button', { name: '生成预检' }));
  await screen.findByRole('checkbox', { name: '选择人员 12' });
  expect(screen.queryByRole('button', { name: '生成预检' })).not.toBeInTheDocument();
  const nextCancel = screen.getByRole('button', { name: /取\s*消/ });
  nextCancel.focus(); fireEvent.keyDown(nextCancel, { key: 'Tab' });
  expect(document.activeElement).toBe(close);
});

it.each(['preview', 'confirm'] as const)('keeps replacement dialog and scoped selection when a closed %s POST is denied late', async phase => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/items') ? { count: 2, items: [item, blocked] } : path.includes('/person-links/') ? { count: 1, items: [person] } : { count: 1, items: [directory] })));
  let denyOld: () => void = () => {};
  const oldResponse = new Promise(resolve => { denyOld = () => resolve({ error: { detail: 'old request denied' }, response: new Response('', { status: 404 }) }); });
  render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><MasterDataPage kind="people" capabilities={caps} /></AppProviders></ConfigProvider>);
  fireEvent.click(await screen.findByRole('button', { name: /维护工具/ }));
  fireEvent.click(await screen.findByText('身份批量关联'));
  fireEvent.click(await screen.findByRole('checkbox', { name: '选择人员 12' }));
  fireEvent.click(screen.getByRole('button', { name: '预检已选人员（1/100）' }));
  if (phase === 'preview') post.mockReturnValueOnce(oldResponse);
  fireEvent.click(await screen.findByRole('button', { name: '生成预检' }));
  if (phase === 'confirm') {
    const oldDialog = await screen.findByRole('dialog');
    fireEvent.click(await within(oldDialog).findByRole('checkbox', { name: '选择人员 12' }));
    post.mockReturnValueOnce(oldResponse);
    fireEvent.click(screen.getByRole('button', { name: '确认关联（1）' }));
  }
  fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole('button', { name: '预检已选人员（1/100）' }));
  fireEvent.click(await screen.findByRole('button', { name: '生成预检' }));
  const nextDialog = await screen.findByRole('dialog');
  fireEvent.click(await within(nextDialog).findByRole('checkbox', { name: '选择人员 12' }));
  await act(async () => denyOld());
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  expect(within(nextDialog).getByText('飞书合成员工')).toBeInTheDocument();
  expect(within(nextDialog).getByRole('button', { name: '确认关联（1）' })).toBeEnabled();
  expect(screen.getByRole('button', { name: '预检已选人员（1/100）' })).toBeInTheDocument();
});

it('ignores a late denied GET after switching to the current person', async () => {
  let denyOld: () => void = () => {};
  get.mockReturnValueOnce(new Promise(resolve => { denyOld = () => resolve({ error: { detail: 'old read denied' }, response: new Response('', { status: 403 }) }); }));
  get.mockResolvedValue(ok({ ...person, person_id: 13, links: { ...person.links, hr: { ...person.links.hr, reason: '当前人员身份' } } }));
  const view = render(<AppProviders><PersonIdentityPanel personId={12} capabilities={caps} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledOnce());
  view.rerender(<AppProviders><PersonIdentityPanel personId={13} capabilities={caps} /></AppProviders>);
  expect(await screen.findByText('当前人员身份')).toBeInTheDocument();
  await act(async () => denyOld());
  expect(screen.getByText('当前人员身份')).toBeInTheDocument();
  expect(screen.queryByText(/已清除页面资料/)).not.toBeInTheDocument();
});

it('translates person_identity_link actions and results to Chinese in link history records', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/history') ? {
    count: 4,
    items: [
      { id: 1, action: 'person_identity_link.previewed', created_at: '2026-12-24T08:00:00Z', summary: { batch: 10, item: 1, person: 12, profile: ['login', 'hr'], config: [1], version: 1, result: 'READY', error_code: '' } },
      { id: 2, action: 'person_identity_link.confirmed', created_at: '2026-12-24T08:01:00Z', summary: { batch: 10, item: 1, person: 12, profile: ['login'], config: [1], version: 2, result: 'CONFIRMED', error_code: '' } },
      { id: 3, action: 'person_identity_link.applied', created_at: '2026-12-24T08:02:00Z', summary: { batch: 10, item: 1, person: 12, profile: ['login'], config: [1], version: 2, result: 'APPLIED', error_code: '' } },
      { id: 4, action: 'person_identity_link.failed', created_at: '2026-12-24T08:03:00Z', summary: { batch: 11, item: 2, person: 12, profile: ['hr'], config: [2], version: 1, result: 'FAILED', error_code: 'APP_NOT_VISIBLE' } },
    ],
  } : person)));
  render(<AppProviders><PersonIdentityPanel personId={12} capabilities={caps} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看关联记录' }));
  expect(await screen.findByText('生成身份关联预检')).toBeInTheDocument();
  expect(screen.getByText('确认身份关联')).toBeInTheDocument();
  expect(screen.getByText('执行身份关联')).toBeInTheDocument();
  expect(screen.getByText('身份关联失败')).toBeInTheDocument();
  expect(screen.getByText('可关联')).toBeInTheDocument();
  expect(screen.getByText('已确认，等待执行')).toBeInTheDocument();
  expect(screen.getAllByText('已关联').length).toBeGreaterThanOrEqual(2);
  expect(screen.getByText(/当前应用未找到该人员或不可见/)).toBeInTheDocument();
  expect(screen.queryByText(/person_identity_link\./)).not.toBeInTheDocument();
});

it('prioritizes link status columns on first screen with widened widths and non-overlapping scroll layout in batch link mode', async () => {
  const fullPerson: Schema['PersonLinkPersonOut'] = {
    ...person,
    employee_no: 'MCE000000000069',
    person: {
      ...directory,
      employee_no: 'MCE000000000069',
      current_company: { id: 1, name: '重庆沐辰人工智能科技有限公司', code: 'MC' },
      current_department: { id: 2, name: '数据标注交付中心', code: 'D2' },
      current_position: { id: 3, name: '高级标注项目经理', code: 'P3' },
      position_name: '高级标注项目经理',
    },
  };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes('/person-links/')
    ? { count: 1, items: [fullPerson] }
    : { count: 1, items: [fullPerson.person] })));
  const { container } = render(<AppProviders><MasterDataPage kind="people" capabilities={caps} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: /维护工具/ }));
  fireEvent.click(await screen.findByText('身份批量关联'));
  expect(await screen.findByRole('columnheader', { name: '通讯录关联状态' })).toBeInTheDocument();

  const headers = screen.getAllByRole('columnheader').map(node => node.textContent?.trim() ?? '');
  const nonEmptyHeaders = headers.filter(Boolean);
  expect(nonEmptyHeaders.slice(0, 5)).toEqual(['姓名', '工号', '通讯录关联状态', '审批关联状态', '登录访问']);
  expect(nonEmptyHeaders.slice(-2)).toEqual(['档案状态', '操作']);
  expect(screen.getByText('MCE000000000069')).toBeInTheDocument();
  expect(screen.getByText('重庆沐辰人工智能科技有限公司')).toBeInTheDocument();
  expect(screen.getByText('高级标注项目经理')).toBeInTheDocument();
  expect(screen.getByText('未关联')).toBeInTheDocument();
  expect(screen.getByText('已关联')).toBeInTheDocument();

  const tableWrapper = container.querySelector('.master-people-identity-table');
  expect(tableWrapper).not.toBeNull();
  const tableEl = tableWrapper!.querySelector('table') as HTMLTableElement | null;
  expect(tableEl).not.toBeNull();
  const cols = Array.from(tableEl!.querySelectorAll('colgroup col')).map(col => Number.parseInt((col as HTMLElement).style.width || '0', 10));
  expect(cols.every(width => width > 0)).toBe(true);
  const totalColWidth = cols.reduce((sum, w) => sum + w, 0);
  const tableWidth = Number.parseInt(tableEl!.style.width || '0', 10);
  expect(tableWidth).toBeGreaterThanOrEqual(totalColWidth);
  // checkbox(48) + 姓名(120) + 工号(200) + 通讯录关联状态(144) + 审批关联状态(140) = 652px, fits comfortably on first screen.
  const firstScreenWidth = cols.slice(0, 5).reduce((sum, w) => sum + w, 0);
  expect(firstScreenWidth).toBeLessThanOrEqual(700);
});
