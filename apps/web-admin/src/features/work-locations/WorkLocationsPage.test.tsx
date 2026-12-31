import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { WorkLocationsPage } from './WorkLocationsPage';

const { get, post, put, remove } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), remove: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PUT: put, DELETE: remove } }));
const row = { id: 1, code: 'LOC-1', name: '线上', address: '无', status: 'IN_USE', validity_mode: 'ALWAYS_ENABLED', valid_from: null, valid_until: null, version: 2, selectable: true, source_code: '', source_changed_location: '' };
const ok = (data: unknown) => ({ data, response: new Response() });
const capabilities = { ...EMPTY_CAPABILITIES, permissions_mode: 'GRANULAR' as const, operations: { 'organization.view_work_locations': true, 'organization.create_work_location': true, 'organization.edit_work_location': true } };

beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue(ok({ items: [row], business_day: '2026-11-09' }));
  post.mockResolvedValue(ok(row));
  put.mockResolvedValue(ok(row));
});

it('does not request data without read permission', () => {
  render(<AppProviders><WorkLocationsPage capabilities={EMPTY_CAPABILITIES} /></AppProviders>);
  expect(screen.getByText('无工作地点查看权限')).toBeVisible();
  expect(get).not.toHaveBeenCalled();
});

it('shows actual location status and hides editing for a reader', async () => {
  render(<AppProviders><WorkLocationsPage capabilities={{ ...capabilities, operations: { 'organization.view_work_locations': true } }} /></AppProviders>);
  expect(await screen.findByText('线上')).toBeVisible();
  expect(screen.getByText('可选')).toBeVisible();
  expect(screen.queryByRole('button', { name: /^编\s*辑$/ })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '新增地点' })).not.toBeInTheDocument();
});

it('submits the existing version and explicit configuration through the generated route', async () => {
  render(<AppProviders><WorkLocationsPage capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: /^编\s*辑$/ }));
  const dialog = screen.getByRole('dialog');
  fireEvent.change(within(dialog).getByRole('textbox', { name: '工作地点名称' }), { target: { value: '驻场' } });
  fireEvent.click(within(dialog).getByRole('button', { name: /^保\s*存$/ }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/organization/work-locations/{location_id}', { params: { path: { location_id: 1 } }, body: { name: '驻场', address: '无', status: 'IN_USE', validity_mode: 'ALWAYS_ENABLED', valid_from: null, valid_until: null, expected_version: 2 } }));
});

it('keeps the form and input on a version conflict', async () => {
  put.mockResolvedValue({ error: { detail: '地点已更新，请重新加载后编辑' }, response: new Response(null, { status: 409 }) });
  render(<AppProviders><WorkLocationsPage capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: /^编\s*辑$/ }));
  const dialog = screen.getByRole('dialog');
  fireEvent.change(within(dialog).getByRole('textbox', { name: '工作地点名称' }), { target: { value: '保留输入' } });
  fireEvent.click(within(dialog).getByRole('button', { name: /^保\s*存$/ }));
  // jsdom cannot complete the modal entrance animation; Playwright checks visibility.
  await screen.findByText('地点已更新，请重新加载后编辑');
  expect(within(dialog).getByText('地点已更新，请重新加载后编辑')).toBeInTheDocument();
  expect(within(dialog).getByRole('textbox', { name: '工作地点名称' })).toHaveValue('保留输入');
});


it('keeps the trusted list after refresh failure and clears it after permission denial', async () => {
  render(<AppProviders><WorkLocationsPage capabilities={capabilities} /></AppProviders>);
  expect(await screen.findByText('线上')).toBeInTheDocument();
  get.mockRejectedValueOnce(new Error('temporary network failure'));
  fireEvent.click(screen.getByRole('button', { name: '刷新列表' }));
  expect(await screen.findByText('地点更新失败，保留上次读取结果')).toBeInTheDocument();
  expect(screen.getByText('线上')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /^编\s*辑$/ })).toBeDisabled();
  get.mockResolvedValueOnce({ error: { detail: '无权查看' }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole('button', { name: /^重\s*试$/ }));
  await waitFor(() => expect(screen.queryByText('线上')).not.toBeInTheDocument());
});

it('requires latest data and explicit review before retrying a conflicted draft', async () => {
  put.mockResolvedValueOnce({ error: { detail: '地点已更新，请重新加载后编辑' }, response: new Response(null, { status: 409 }) });
  render(<AppProviders><WorkLocationsPage capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: /^编\s*辑$/ }));
  const dialog = screen.getByRole('dialog');
  fireEvent.change(within(dialog).getByRole('textbox', { name: '工作地点名称' }), { target: { value: '我的草稿' } });
  fireEvent.click(within(dialog).getByRole('button', { name: /^保\s*存$/ }));
  await screen.findByText('地点已更新，请重新加载后编辑');
  expect(within(dialog).getByRole('button', { name: /^保\s*存$/ })).toBeDisabled();
  get.mockResolvedValueOnce(ok({ items: [{ ...row, name: '其他人的修改', version: 3 }], business_day: '2026-11-09' }));
  fireEvent.click(within(dialog).getByRole('button', { name: '读取最新资料' }));
  await screen.findByText('名称：其他人的修改');
  expect(within(dialog).getByRole('textbox', { name: '工作地点名称' })).toHaveValue('我的草稿');
  expect(within(dialog).getByRole('button', { name: /^保\s*存$/ })).toBeDisabled();
  fireEvent.click(within(dialog).getByRole('checkbox', { name: '我已核对最新资料，确认保存当前表单' }));
  fireEvent.click(within(dialog).getByRole('button', { name: /^保\s*存$/ }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(2));
  expect(put.mock.calls[1][1].body).toMatchObject({ name: '我的草稿', expected_version: 3 });
});

it('does not enable conflict retry when reading latest data fails', async () => {
  put.mockResolvedValue({ error: { detail: '版本冲突' }, response: new Response(null, { status: 409 }) });
  render(<AppProviders><WorkLocationsPage capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: /^编\s*辑$/ }));
  const dialog = screen.getByRole('dialog');
  fireEvent.click(within(dialog).getByRole('button', { name: /^保\s*存$/ }));
  await screen.findByText('版本冲突');
  get.mockRejectedValueOnce(new Error('无法读取最新资料'));
  fireEvent.click(within(dialog).getByRole('button', { name: '读取最新资料' }));
  await screen.findByText('无法读取最新资料');
  expect(within(dialog).getByRole('button', { name: /^保\s*存$/ })).toBeDisabled();
  expect(put).toHaveBeenCalledTimes(1);
});


it('retries a network failure with the reviewed version instead of the opening version', async () => {
  put.mockResolvedValueOnce({ error: { detail: '地点已更新，请重新加载后编辑' }, response: new Response(null, { status: 409 }) });
  put.mockRejectedValueOnce(new Error('本次保存结果未确认，请重试'));
  render(<AppProviders><WorkLocationsPage capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: /^编\s*辑$/ }));
  const dialog = screen.getByRole('dialog');
  fireEvent.change(within(dialog).getByRole('textbox', { name: '工作地点名称' }), { target: { value: '保留草稿' } });
  fireEvent.click(within(dialog).getByRole('button', { name: /^保存$/ }));
  await screen.findByText('地点已更新，请重新加载后编辑');
  get.mockResolvedValueOnce(ok({ items: [{ ...row, version: 3 }], business_day: '2026-11-09' }));
  fireEvent.click(within(dialog).getByRole('button', { name: '读取最新资料' }));
  await screen.findByText('最新资料');
  fireEvent.click(within(dialog).getByRole('checkbox', { name: '我已核对最新资料，确认保存当前表单' }));
  fireEvent.click(within(dialog).getByRole('button', { name: /^保存$/ }));
  await screen.findByText('本次保存结果未确认，请重试');
  expect(within(dialog).getByRole('textbox', { name: '工作地点名称' })).toHaveValue('保留草稿');
  fireEvent.click(within(dialog).getByRole('button', { name: /^保存$/ }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(3));
  expect(put.mock.calls[1][1].body.expected_version).toBe(3);
  expect(put.mock.calls[2][1].body.expected_version).toBe(3);
});


it('requires confirmation before deleting and sends the displayed version', async () => {
  get.mockResolvedValueOnce(ok({ items: [row], business_day: '2026-11-10' }));
  remove.mockResolvedValue(ok({ deleted: true }));
  render(<AppProviders><WorkLocationsPage capabilities={{ ...capabilities, operations: { ...capabilities.operations, 'organization.delete_work_location': true } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: /^删\s*除$/ }));
  expect(within(screen.getByRole('dialog')).getByText(/删除后将从工作地点列表中移除，且不能恢复/)).toBeInTheDocument();
  expect(remove).not.toHaveBeenCalled();
  get.mockResolvedValue(ok({ items: [], business_day: '2026-11-10' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '确认删除' }));
  await waitFor(() => expect(remove).toHaveBeenCalledWith('/api/v1/organization/work-locations/{location_id}', { params: { path: { location_id: 1 } }, body: { expected_version: 2 } }));
  await waitFor(() => expect(screen.queryByText('线上')).not.toBeInTheDocument());
});

it('does not offer deletion to an editor without delete permission', async () => {
  render(<AppProviders><WorkLocationsPage capabilities={capabilities} /></AppProviders>);
  await screen.findByText('线上');
  expect(screen.queryByRole('button', { name: /^删\s*除$/ })).not.toBeInTheDocument();
});

it('uses 请选择 validation prompts for status, mode, and validity dates when adding a location', async () => {
  render(<AppProviders><WorkLocationsPage capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '新增地点' }));
  const dialog = screen.getByRole('dialog');
  const saveBtn = within(dialog).getByRole('button', { name: /^保\s*存$/ });
  const cancelBtn = within(dialog).getByRole('button', { name: /^取\s*消$/ });
  // REG-L05: 取消在左、保存在右，且补齐 placeholder
  expect(cancelBtn.compareDocumentPosition(saveBtn) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(dialog).getByPlaceholderText('请输入工作地点名称')).toBeInTheDocument();
  expect(within(dialog).getByPlaceholderText('选填，请输入详细地址')).toBeInTheDocument();
  fireEvent.click(saveBtn);
  expect(await within(dialog).findByText('请选择状态', { selector: '.ant-form-item-explain-error' })).toBeInTheDocument();
  expect(within(dialog).getByText('请选择有效性模式', { selector: '.ant-form-item-explain-error' })).toBeInTheDocument();

  fireEvent.mouseDown(within(dialog).getByRole('combobox', { name: '有效性模式' }));
  fireEvent.click(await screen.findByText('时间段', { selector: '.ant-select-item-option-content' }));
  expect(await within(dialog).findByText('启用时间')).toBeInTheDocument();
  fireEvent.click(saveBtn);
  expect(await within(dialog).findByText('请选择启用时间', { selector: '.ant-form-item-explain-error' })).toBeInTheDocument();
  expect(within(dialog).getByText('请选择截止日期', { selector: '.ant-form-item-explain-error' })).toBeInTheDocument();
  expect(within(dialog).queryByText(/请输入状态|请输入有效性模式|请输入启用时间|请输入截止日期/)).not.toBeInTheDocument();
});

it('filters work locations by status and selectable flag and resets cleanly', async () => {
  get.mockResolvedValue({
    data: {
      items: [
        { id: 1, code: 'WL1', name: '金山职场', address: 'A', status: 'IN_USE', validity_mode: 'ALWAYS_ENABLED', valid_from: null, valid_until: null, selectable: true, source_code: '', source_changed_location: '', version: 1 },
        { id: 2, code: 'WL2', name: '筹备职场', address: 'B', status: 'PREPARING', validity_mode: 'ALWAYS_DISABLED', valid_from: null, valid_until: null, selectable: false, source_code: '', source_changed_location: '', version: 1 },
      ],
    },
    response: new Response(),
  });
  render(<AppProviders><WorkLocationsPage capabilities={{ ...EMPTY_CAPABILITIES, operations: { 'organization.view_work_locations': true } }} /></AppProviders>);
  expect(await screen.findByText('金山职场')).toBeInTheDocument();
  expect(screen.getByText('筹备职场')).toBeInTheDocument();

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选工作地点状态' }));
  fireEvent.click(await screen.findByText('筹备', { selector: '.ant-select-item-option-content' }));
  expect(screen.queryByText('金山职场')).not.toBeInTheDocument();
  expect(screen.getByText('筹备职场')).toBeInTheDocument();

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选当前可选' }));
  fireEvent.click(await screen.findByText('可选', { selector: '.ant-select-item-option-content' }));
  expect(screen.queryByText('筹备职场')).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: /重\s*置/ }));
  expect(screen.getByText('金山职场')).toBeInTheDocument();
  expect(screen.getByText('筹备职场')).toBeInTheDocument();

  // L-05: live search on input change without requiring Enter
  fireEvent.change(screen.getByRole('textbox', { name: '搜索工作地点' }), {
    target: { value: '筹备' },
  });
  expect(screen.queryByText('金山职场')).not.toBeInTheDocument();
  expect(screen.getByText('筹备职场')).toBeInTheDocument();
});
