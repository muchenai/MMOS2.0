import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { FoundationEditor, StructureDeleteDialog } from './FoundationEditor';
import { InitialDepartmentsDialog } from './InitialDepartmentsDialog';

const { get, post, put, remove } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), remove: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PUT: put, DELETE: remove } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const denied = (detail: string) => ({ error: { detail }, response: new Response(null, { status: 409 }) });
const callbacks = { onClose: vi.fn(), onSaved: vi.fn(), onDenied: vi.fn() };
const row = { organization_id: 2, organization_code: 'D2', organization_name: '开发部', organization_type: 'DEPARTMENT', parent_id: 1, company_id: 1, company_name: '测试公司', status: 'ACTIVE' as const, version: 3, sort_order: 2, remarks: '旧备注', manager_user_id: null };

beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/department-options') ? [{ id: 1, name: '测试公司', company_id: 1, kind: 'COMPANY', version: 0 }] : [])));
});

it('keeps department input and the opening version after a conflict', async () => {
  put.mockResolvedValue(denied('资料已更新，请重新加载后编辑'));
  render(<AppProviders><FoundationEditor {...callbacks} kind="department" department={row} canSetStatus={false} /></AppProviders>);
  fireEvent.change(await screen.findByRole('textbox', { name: '备注' }), { target: { value: '我的备注草稿' } });
  await waitFor(() => expect(screen.getByRole('button', { name: /^保\s*存$/ })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: /^保\s*存$/ }));
  await screen.findByText('资料已更新，请重新加载后编辑');
  expect(screen.getByRole('textbox', { name: '备注' })).toHaveValue('我的备注草稿');
  expect(put).toHaveBeenCalledWith('/api/v1/organization/structure/departments/{object_id}', expect.objectContaining({ body: expect.objectContaining({ expected_version: 3, remarks: '我的备注草稿', manager_user_id: null }) }));
  expect(callbacks.onSaved).not.toHaveBeenCalled();
});

it('reuses the creation request number after a failed department save', async () => {
  post.mockRejectedValue(new Error('网络暂不可用'));
  render(<AppProviders><FoundationEditor {...callbacks} kind="department" canSetStatus={false} /></AppProviders>);
  fireEvent.change(await screen.findByRole('textbox', { name: '部门名称' }), { target: { value: '新部门' } });
  fireEvent.click(screen.getByRole('button', { name: /^保\s*存$/ }));
  await screen.findByText('网络暂不可用');
  fireEvent.click(screen.getByRole('button', { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[0][1].body.idempotency_key).toBe(post.mock.calls[1][1].body.idempotency_key);
});

it('does not clear a configured manager when manager choices fail to load', async () => {
  get.mockRejectedValue(new Error('manager read failed'));
  render(<AppProviders><FoundationEditor {...callbacks} kind="department" department={{ ...row, manager_user_id: 7 }} canSetStatus={false} /></AppProviders>);
  await screen.findByText('经理选项读取失败，请重试后保存');
  expect(screen.getByRole('button', { name: /^保\s*存$/ })).toBeDisabled();
  expect(put).not.toHaveBeenCalled();
});

it('does not turn the selected department into a move when editing an unassigned position', async () => {
  put.mockResolvedValue(ok({}));
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/department-options')
    ? [{ id: 1, name: '测试公司', company_id: 1, kind: 'COMPANY', version: 0 }, { id: 2, name: '开发部', company_id: 1, kind: 'DEPARTMENT', version: 0 }]
    : [])));
  render(<AppProviders><FoundationEditor {...callbacks} kind="position" selectedDepartment={2} position={{
    position_id: 9, position_code: 'P9', position_name: '工程师', position_type: 'REGULAR', organization_id: null, company_id: 1,
    company_name: '测试公司', department_id: null, department_name: null, default_manager_id: null,
    validity_mode: 'ALWAYS_ENABLED', valid_from: null, valid_until: null, status: 'ACTIVE', version: 4,
    key_position_type: '', bonus_level: '',
  }} canSetStatus={false} /></AppProviders>);
  await waitFor(() => expect(screen.getByRole('button', { name: /^保\s*存$/ })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: /^保\s*存$/ }));
  await waitFor(() => expect(put).not.toHaveBeenCalled());
  expect(callbacks.onSaved).not.toHaveBeenCalled();
});

it('requires confirmation and keeps the record when deletion is rejected', async () => {
  remove.mockResolvedValue(denied('仍有人员关联'));
  render(<AppProviders><StructureDeleteDialog {...callbacks} kind="department" id={2} name="开发部" version={3} /></AppProviders>);
  expect(screen.getByText('即将删除部门“开发部”。')).toBeInTheDocument();
  expect(screen.getByText(/删除后将从组织列表中移除，且不能恢复/)).toBeInTheDocument();
  expect(screen.queryByText(/请改用「启停部门」/)).not.toBeInTheDocument();
  expect(remove).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '确认删除' }));
  await screen.findByText('仍有人员关联');
  expect(remove).toHaveBeenCalledWith('/api/v1/organization/structure/departments/{object_id}', { params: { path: { object_id: 2 } }, body: { expected_version: 3 } });
  expect(callbacks.onSaved).not.toHaveBeenCalled();
  await waitFor(() => expect(screen.getByText('确认删除').closest('button')).toBeDisabled());
});

it('points editors who can stop the record to the status action before deleting', () => {
  render(<AppProviders><StructureDeleteDialog {...callbacks} kind="position" id={5} name="工程师" version={1} canSetStatus /></AppProviders>);
  expect(screen.getByText('即将删除职位“工程师”。')).toBeInTheDocument();
  expect(screen.getByText(/删除后将从组织列表中移除，且不能恢复.*只是暂停使用，请改用「启停职位」/)).toBeInTheDocument();
  expect(remove).not.toHaveBeenCalled();
});

it('blocks initialization when an old same-name department needs review', async () => {
  post.mockResolvedValue(ok({ fingerprint: 'a'.repeat(64), applied: false, items: [{ name: '总经办', parent_name: null, action: 'REVIEW_REQUIRED' }] }));
  render(<AppProviders><InitialDepartmentsDialog {...callbacks} /></AppProviders>);
  await screen.findByText('存在冲突，需核对');
  expect(screen.getByRole('button', { name: '确认建立' })).toBeDisabled();
  expect(post).toHaveBeenCalledTimes(1);
  expect(post.mock.calls[0][1].body.apply).toBe(false);
});

it('submits the reviewed initialization fingerprint only after confirmation', async () => {
  post.mockResolvedValue(ok({ fingerprint: 'b'.repeat(64), applied: false, items: [{ name: '总经办', parent_name: null, action: 'CREATE' }] }));
  render(<AppProviders><InitialDepartmentsDialog {...callbacks} /></AppProviders>);
  await screen.findByText('总经办');
  expect(post).toHaveBeenCalledTimes(1);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '确认建立' }));
  await waitFor(() => expect(callbacks.onSaved).toHaveBeenCalled());
  expect(post).toHaveBeenLastCalledWith('/api/v1/organization/structure/department-initialization', { body: { company_id: 1, apply: true, fingerprint: 'b'.repeat(64) } });
});

it('saves confirmed key position and bonus choices with the existing position version', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith('/department-options') ? [
      { id: 1, name: '测试公司', company_id: 1, kind: 'COMPANY', version: 0 },
      { id: 2, name: '开发部', company_id: 1, kind: 'DEPARTMENT', version: 0 },
    ] : path.endsWith('/position-configuration-options') ? { key_position_type: ['来源关键岗'], bonus_level: ['来源奖金级别'] } : [],
  )));
  put.mockResolvedValue(ok({}));
  render(<AppProviders><FoundationEditor {...callbacks} kind="position" canSetStatus={false} position={{
    position_id: 9, position_code: 'P9', position_name: '工程师', position_type: 'REGULAR', organization_id: 2,
    company_id: 1, company_name: '测试公司', department_id: 2, department_name: '开发部', default_manager_id: null,
    validity_mode: 'ALWAYS_ENABLED', valid_from: null, valid_until: null, status: 'ACTIVE', version: 4,
    key_position_type: '', bonus_level: '',
  }} /></AppProviders>);
  await waitFor(() => expect(screen.getByRole('combobox', { name: '关键岗位类型' })).not.toBeDisabled());
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '关键岗位类型' }));
  fireEvent.click(await screen.findByText('来源关键岗', { selector: '.ant-select-item-option-content' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '奖金级别' }));
  fireEvent.click(await screen.findByText('来源奖金级别', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(screen.getByRole('button', { name: /^保\s*存$/ }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/organization/structure/positions/{object_id}', expect.objectContaining({
    params: { path: { object_id: 9 } }, body: expect.objectContaining({ expected_version: 4, key_position_type: '来源关键岗', bonus_level: '来源奖金级别' }),
  })));
});

it('shows 请选择 validation messages for select fields when creating a position with empty inputs', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith('/department-options') ? [
      { id: 1, name: '测试公司', company_id: 1, kind: 'COMPANY', version: 0 },
      { id: 2, name: '开发部', company_id: 1, kind: 'DEPARTMENT', version: 0 },
    ] : [],
  )));
  render(<AppProviders><FoundationEditor {...callbacks} kind="position" canSetStatus={false} /></AppProviders>);
  const saveBtn = await screen.findByRole('button', { name: /^保\s*存$/ });
  const cancelBtn = screen.getByRole('button', { name: /^取\s*消$/ });
  // REG-L05: 取消在左、保存在右
  expect(cancelBtn.compareDocumentPosition(saveBtn) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByPlaceholderText('请输入职位名称')).toBeInTheDocument();
  fireEvent.click(saveBtn);
  expect(await screen.findByText('请输入职位名称', { selector: '.ant-form-item-explain-error' })).toBeInTheDocument();
  expect(screen.getByText('请选择所属部门', { selector: '.ant-form-item-explain-error' })).toBeInTheDocument();
  expect(screen.getByText('请选择有效性模式', { selector: '.ant-form-item-explain-error' })).toBeInTheDocument();
  expect(screen.queryByText('请输入所属部门')).not.toBeInTheDocument();
  expect(screen.queryByText('请输入有效性模式')).not.toBeInTheDocument();
});

it('debounces manager search by 300ms, passes selected_user_id, and keeps Save enabled while loading', async () => {
  let resolvePendingManagers: (value: unknown) => void = () => undefined;
  get.mockImplementation((path: string) => {
    if (path.endsWith('/manager-options')) {
      return new Promise(resolve => { resolvePendingManagers = resolve; });
    }
    return Promise.resolve(ok([]));
  });
  render(<AppProviders><FoundationEditor {...callbacks} kind="department" department={{ ...row, manager_user_id: 77 }} canSetStatus={false} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    '/api/v1/organization/structure/manager-options',
    expect.objectContaining({ params: { query: expect.objectContaining({ selected_user_id: 77, company_id: 1, department_id: 2 }) } }),
  ));
  expect(screen.getByRole('button', { name: /^保\s*存$/ })).toBeEnabled();
  resolvePendingManagers(ok([{ person_id: 50, employee_no: 'E050', name: '张经理', user_id: 77 }]));

  const select = await screen.findByRole('combobox', { name: '部门经理账号' });
  const callsBeforeSearch = get.mock.calls.length;
  fireEvent.change(select, { target: { value: '张' } });
  fireEvent.change(select, { target: { value: '张经' } });
  expect(get).toHaveBeenCalledTimes(callsBeforeSearch);

  await waitFor(() => expect(get).toHaveBeenCalledTimes(callsBeforeSearch + 1), { timeout: 2000 });
  expect(get.mock.lastCall?.[1].params.query.search).toBe('张经');
});
