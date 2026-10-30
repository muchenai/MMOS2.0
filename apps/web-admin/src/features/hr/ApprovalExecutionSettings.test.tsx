import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ApprovalExecutionSettings } from './ApprovalExecutionSettings';

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const config = { config_id: 1, config_version: 1, company_name: '测试公司', version: 1, enabled: false, enabled_types: ['POSITION_TRANSFER'], started_at: null, valid_until: '2026-12-31T16:00:00Z', runtime_enabled: true, can_manage: true, last_scan_at: null, last_scan_error: '', department_mapping_count: 2, position_mapping_count: 3 };
const capabilities = { ...EMPTY_CAPABILITIES, operations: { 'integration.configure_hr_approvals': true } };
function page() { return render(<AppProviders><ApprovalExecutionSettings capabilities={capabilities} /></AppProviders>); }
beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/preflight') ? { can_enable: true, checks: [{ code: 'mapping', label: '目标映射', ok: true, blocking: true, detail: '部门和职位映射可用' }] } : { items: [config] })));
  put.mockResolvedValue(ok({ ...config, enabled: true, started_at: '2026-10-19T03:00:00Z', version: 2 }));
});
it('requires preflight and explicit confirmation, sends an idempotent command without a client cutoff', async () => {
  page();
  expect(await screen.findByText('测试公司')).toBeInTheDocument();
  expect(screen.queryByLabelText('启用起点')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '开启自动生效' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: '运行预检' }));
  await screen.findByText('部门和职位映射可用');
  fireEvent.click(screen.getByRole('button', { name: '开启自动生效' }));
  expect(put).not.toHaveBeenCalled();
  const dialog = await screen.findByRole('dialog');
  fireEvent.click(within(dialog).getByRole('button', { name: '确认开启' }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  const body = put.mock.calls[0][1].body;
  expect(body).toEqual({ version: 1, enabled: true, enabled_types: ['POSITION_TRANSFER'], valid_until: config.valid_until, idempotency_key: expect.any(String) });
  expect(body).not.toHaveProperty('started_at');
});
it('preserves draft settings on conflict', async () => {
  put.mockResolvedValue({ error: { detail: '版本已更新' }, response: new Response('', { status: 409 }) });
  page(); await screen.findByText('测试公司');
  fireEvent.click(screen.getByRole('checkbox', { name: '转正' }));
  fireEvent.click(screen.getByRole('button', { name: '保存配置' }));
  await screen.findByText(/版本已更新/);
  expect(screen.getByRole('checkbox', { name: '转正' })).toBeChecked();
  expect(screen.getByText('测试公司')).toBeInTheDocument();
});
it('clears pending confirmations and ignores a late preflight response after revocation', async () => {
  let resolve: (value: unknown) => void = () => {};
  page(); await screen.findByText('测试公司');
  get.mockImplementation((path: string) => path.endsWith('/preflight') ? new Promise(done => { resolve = done; }) : Promise.resolve({ error: { detail: 'revoked' }, response: new Response('', { status: 403 }) }));
  fireEvent.click(screen.getByRole('button', { name: '运行预检' }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText(/已清除页面资料/);
  await act(async () => resolve(ok({ can_enable: true, checks: [] })));
  expect(screen.queryByText('测试公司')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '开启自动生效' })).not.toBeInTheDocument();
  expect(put).not.toHaveBeenCalled();
});
it('does not request configuration without the explicit new capability', () => {
  render(<AppProviders><ApprovalExecutionSettings capabilities={EMPTY_CAPABILITIES} /></AppProviders>);
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByRole('button', { name: '保存配置' })).not.toBeInTheDocument();
});

it('shows the immutable server cutoff and pauses only after confirmation, preserving saved authority settings', async () => {
  const active = { ...config, enabled: true, started_at: '2026-10-19T03:00:47.123Z' };
  get.mockResolvedValue(ok({ items: [active] }));
  page();
  expect(await screen.findByText('2026-10-19 11:00:47.123')).toBeInTheDocument();
  expect(screen.queryByLabelText('启用起点')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('checkbox', { name: '转正' }));
  fireEvent.click(screen.getByRole('button', { name: '暂停自动生效' }));
  expect(put).not.toHaveBeenCalled();
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '确认暂停' }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put.mock.calls[0][1].body).toMatchObject({ enabled: false, enabled_types: config.enabled_types, valid_until: config.valid_until });
});

it('blocks duplicate activation while a confirmation request is pending', async () => {
  put.mockImplementation(() => new Promise(() => {}));
  page(); await screen.findByText('测试公司');
  fireEvent.click(screen.getByRole('button', { name: '运行预检' }));
  await screen.findByText('部门和职位映射可用');
  fireEvent.click(screen.getByRole('button', { name: '开启自动生效' }));
  const confirm = within(await screen.findByRole('dialog')).getByRole('button', { name: '确认开启' });
  fireEvent.click(confirm); fireEvent.click(confirm);
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
});

it('keeps activation blocked when preflight reports an invalid mapping', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/preflight') ? { can_enable: false, checks: [{ code: 'mapping', label: '目标映射', ok: false, blocking: true, detail: '缺少目标职位映射' }] } : { items: [config] })));
  page(); await screen.findByText('测试公司');
  fireEvent.click(screen.getByRole('button', { name: '运行预检' }));
  await screen.findByText('缺少目标职位映射');
  expect(screen.getByRole('button', { name: '开启自动生效' })).toBeDisabled();
  expect(put).not.toHaveBeenCalled();
});

it('preflights draft selected types without requiring unrelated transfer mappings', async () => {
  page(); await screen.findByText('测试公司');
  fireEvent.click(screen.getByRole('checkbox', { name: '岗位变动' }));
  fireEvent.click(screen.getByRole('checkbox', { name: '转正' }));
  fireEvent.click(screen.getByRole('button', { name: '运行预检' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/preflight', expect.objectContaining({ params: { path: { config_id: 1 }, query: { enabled_types: 'PROBATION_CONVERSION' } } })));
  expect(screen.getByRole('button', { name: '开启自动生效' })).toBeDisabled();
});

it('opens explicit mappings only with mapping and organization capabilities and scopes targets to the company config', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/targets/{kind}') ? { items: [{ id: 2, name: '公司内部门', version: 4 }], total: 1 } : path.endsWith('/approval-mappings/{kind}') ? { items: [], total: 0 } : { items: [config] })));
  render(<AppProviders><ApprovalExecutionSettings capabilities={{ ...capabilities, operations: { ...capabilities.operations, 'integration.view_sync': true, 'integration.manage_mapping': true, 'organization.view_departments': true, 'organization.edit_department': true } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '新建明确映射' }));
  expect(await screen.findByLabelText('审批选项原文')).toBeInTheDocument();
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/approval-execution/configurations/{config_id}/targets/{kind}', expect.objectContaining({ params: { path: { config_id: 1, kind: 'departments' }, query: { q: '', offset: 0, limit: 20 } } })));
  expect(get.mock.calls.every(([path]) => !path.startsWith('/api/v1/organization'))).toBe(true);
  fireEvent.change(screen.getByLabelText('审批选项原文'), { target: { value: '飞书部门选项' } });
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '本公司主库目标' }));
  fireEvent.click(await screen.findByText('公司内部门'));
  fireEvent.click(screen.getByRole('button', { name: '保存明确映射' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/integrations/feishu/configs/{config_id}/approval-mappings/{kind}', expect.objectContaining({ params: { path: { config_id: 1, kind: 'departments' } }, body: { config_version: 1, target_id: 2, target_version: 4, external_value: '飞书部门选项', expected_version: null } })));
});

it('hides mapping writes when the organization edit permission is missing', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/approval-mappings/{kind}') ? { items: [], total: 0 } : { items: [config] })));
  render(<AppProviders><ApprovalExecutionSettings capabilities={{ ...capabilities, operations: { ...capabilities.operations, 'integration.view_sync': true, 'integration.manage_mapping': true, 'organization.view_departments': true } }} /></AppProviders>);
  await screen.findByRole('columnheader', { name: '审批选项原文' });
  expect(screen.queryByRole('button', { name: '新建明确映射' })).not.toBeInTheDocument();
});
