import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { ProjectIncentivePlans } from './ProjectIncentivePlans';
import ProjectGroupSettings from '../project-groups/ProjectGroupSettings';
import { legacyCapabilities } from '../../test/fixtures';

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PATCH: patch }, AUTH_EXPIRED_EVENT: 'erp:auth-expired' }));
const ok = (data: unknown) => ({ data, response: new Response() });
const denied = () => ({ error: { detail: '权限已撤销' }, response: new Response(null, { status: 403 }) });
const plan = { id: 31, project_id: 7, source_project_name: '合成项目', serial_number: 'JL-031', execution_date: '2026-11-01', approved_at: '2026-11-02T10:00:00Z', applicant_name: '合成申请人', source_status: 'APPROVED', is_current: true, association_status: 'LINKED', version: 2, created_at: '2026-11-02T10:01:00Z', updated_at: '2026-11-02T10:01:00Z', sync_status: 'SUCCEEDED', sync_reason: '' };
const source = { id: 4, company_id: 2, company_name: '合成公司', app_id: 'synthetic-project-app', tenant_key: 'synthetic-tenant', tenant_name: '合成飞书企业', approval_code: '3F3054C4-7F77-4C43-BA19-7D9C83726514', generation: 1, enabled: false, activated_at: null, poll_cursor: null, last_poll_at: null, last_error: '', live_verified: false };
const job = { id: 11, source_id: 4, source_company_name: '合成公司', source_tenant_key: 'synthetic-tenant', source_tenant_name: '合成飞书企业', instance_code: 'synthetic-instance', serial_number: '', source_project_name: '', state: 'FAILED', source_status: 'APPROVED', attempt_count: 3, error_code: 'DOWNLOAD_FAILED', updated_at: '2026-11-02T10:01:00Z' };
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => {
    if (path.endsWith('/options')) return ok({ companies: [{ id: 2, name: '合成公司' }], tenant_keys: ['synthetic-tenant'], tenants: [{ tenant_key: 'synthetic-tenant', name: '合成飞书企业' }] });
    if (path.endsWith('/sources')) return ok([source]);
    if (path.endsWith('/jobs')) return ok({ items: [job], total: 1 });
    if (path.endsWith('/unmatched')) return ok({ items: [{ ...plan, project_id: null, association_status: 'UNMATCHED' }], total: 1 });
    if (path.endsWith('/{plan_id}')) return ok({ ...plan, attachments: [], history: [], can_link: false });
    return ok({ items: [plan], total: 1 });
  });
});

it('creates a source from allowed company without exposing single raw tenant_key or internal company IDs', async () => {
  get.mockImplementation(async (path: string) => path.endsWith('/options') ? ok({ companies: [{ id: 2, name: '合成公司' }], tenant_keys: ['synthetic-tenant'], tenants: [{ tenant_key: 'synthetic-tenant', name: '合成飞书企业' }] }) : path.endsWith('/sources') ? ok([]) : ok({ items: [], total: 0 }));
  post.mockResolvedValue(ok(source));
  showSettings('integration.manage_project_incentive_sync');
  fireEvent.click(await screen.findByRole('button', { name: '添加公司' }));
  expect(await screen.findByText('合成公司')).toBeVisible();
  expect(screen.queryByText('synthetic-tenant')).not.toBeInTheDocument();
  expect(screen.getByRole('combobox', { name: '公司' })).toBeVisible();
  expect(screen.queryByRole('spinbutton')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('从何时起同步'), { target: { value: '2026-11-01T08:00' } });
  fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0]).toEqual(['/api/v1/integrations/project-incentives/sources', { body: { company_id: 2, tenant_key: 'synthetic-tenant', activated_at: new Date('2026-11-01T08:00').toISOString() } }]);
});

it('does not allow source creation when no permitted company or tenant is available', async () => {
  get.mockImplementation(async (path: string) => path.endsWith('/options') ? ok({ companies: [], tenant_keys: [], tenants: [] }) : path.endsWith('/sources') ? ok([]) : ok({ items: [], total: 0 }));
  showSettings('integration.manage_project_incentive_sync');
  fireEvent.click(await screen.findByRole('button', { name: '添加公司' }));
  expect(await screen.findByText('暂无可添加的公司或飞书企业，请联系管理员开通')).toBeVisible();
  expect(screen.queryByRole('button', { name: '保存设置' })).not.toBeInTheDocument();
});
function showPlans(projectId = 7) { return render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectIncentivePlans projectId={projectId} onDenied={vi.fn()} /></ConfigProvider>); }
function showSettings(code: string) { return render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectGroupSettings capabilities={{ ...legacyCapabilities, operations: { [code]: true } }} /></ConfigProvider>); }

it('shows read-only attachment groups and rejects an external download URL', async () => {
  get.mockImplementation(async (path: string) => path.endsWith('/{plan_id}') ? ok({ ...plan, attachments: [
    { id: 8, group: 'rules', name: '合成细则.pdf', size: 120, status: 'READY', download_url: '/api/v1/integrations/project-incentives/plans/31/attachments/8' },
    { id: 9, group: 'rules', name: '不可信链接.pdf', size: 120, status: 'READY', download_url: 'https://external.example/private.pdf' },
  ], history: [], can_link: false }) : ok({ items: [plan], total: 1 }));
  showPlans();
  fireEvent.click(await screen.findByRole('button', { name: 'JL-031' }));
  expect(await screen.findByRole('button', { name: '合成细则.pdf' })).toBeVisible();
  expect(screen.queryByRole('button', { name: '不可信链接.pdf' })).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: '不可信链接.pdf' })).not.toBeInTheDocument();
  expect(screen.getByRole('region', { name: '理论利润率测算表' })).toHaveTextContent('敏感附件权限');
  expect(screen.getByRole('region', { name: '补充附件' })).toHaveTextContent('敏感附件权限');
});

it.each([
  ['https://applink.feishu.cn/client/mini_program/open?mode=appCenter&appId=cli_9cb844403dbb9108&path=pc%2Fpages%2Fin-process%2Findex%3FinstanceId%3D12345678-1234-1234-1234-123456789012', true],
  ['https://applink.feishu.cn.attacker.example/client/mini_program/open', false],
  ['https://applink.feishu.cn/client/mini_program/open?mode=appCenter&appId=evil&path=other', false],
  [null, false],
])('only shows the server-authorized official source entry %s', async (source_entry_url, allowed) => {
  get.mockImplementation(async (path: string) => path.endsWith('/{plan_id}') ? ok({ ...plan, source_entry_url, attachments: [], history: [], can_link: false }) : ok({ items: [plan], total: 1 }));
  showPlans();
  fireEvent.click(await screen.findByRole('button', { name: 'JL-031' }));
  await screen.findByText('合成申请人');
  if (allowed) expect(screen.getByRole('link', { name: '在飞书查看审批' })).toHaveAttribute('href', source_entry_url);
  else expect(screen.queryByRole('link', { name: '在飞书查看审批' })).not.toBeInTheDocument();
});

it('requires an explicit collection start time before saving source configuration', async () => {
  showSettings('integration.manage_project_incentive_sync');
  fireEvent.click(await screen.findByRole('button', { name: '保存设置' }));
  expect(await screen.findByText('请选择同步起始时间')).toBeVisible();
  expect(patch).not.toHaveBeenCalled();
});

it('requires a ready preview before confirming a historical import and invalidates it when the range changes', async () => {
  const preview = { id: 6, source_id: 4, generation: 1, start_at: '2026-10-01T00:00:00Z', end_at: '2026-10-03T00:00:00Z', state: 'PENDING', error_code: '', expires_at: new Date(Date.now() + 3600000).toISOString(), confirmed_at: null, instance_count: 0, warning: '仅查询，不自动同步' };
  let ready = false;
  get.mockImplementation(async (path: string) => {
    if (path.endsWith('/sources')) return ok([{ ...source, enabled: true, live_verified: true }]);
    if (path.endsWith('/backfills/{preview_id}')) return ok({ ...preview, state: ready ? 'READY' : 'PENDING', instance_count: ready ? 3 : 0 });
    return ok({ items: [], total: 0 });
  });
  post.mockResolvedValue(ok(preview));
  showSettings('integration.manage_project_incentive_sync');
  fireEvent.click(await screen.findByRole('button', { name: '补同步历史审批' }));
  fireEvent.change(screen.getByLabelText('开始时间'), { target: { value: '2026-10-01T08:00' } });
  fireEvent.change(screen.getByLabelText('结束时间'), { target: { value: '2026-10-03T08:00' } });
  fireEvent.click(screen.getByRole('button', { name: '查询数量' }));
  expect(await screen.findByText('正在查询可同步的审批数量…')).toBeVisible();
  expect(screen.queryByRole('button', { name: '开始同步（3 条）' })).not.toBeInTheDocument();
  ready = true;
  fireEvent.click(screen.getByRole('button', { name: '刷新状态' }));
  expect(await screen.findByRole('button', { name: '开始同步（3 条）' })).toBeEnabled();
  fireEvent.change(screen.getByLabelText('结束时间'), { target: { value: '2026-10-04T08:00' } });
  expect(screen.queryByRole('button', { name: '开始同步（3 条）' })).not.toBeInTheDocument();
  expect(post.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false);
});

it.each([true, false])('confirms historical collection only when the verified source is enabled: %s', async enabled => {
  const preview = { id: 6, source_id: 4, generation: 1, start_at: '2026-10-01T00:00:00Z', end_at: '2026-10-03T00:00:00Z', state: 'READY', error_code: '', expires_at: new Date(Date.now() + 3600000).toISOString(), confirmed_at: null, instance_count: 3, warning: '' };
  let confirmed = false;
  get.mockImplementation(async (path: string) => path.endsWith('/sources') ? ok([{ ...source, enabled, live_verified: true }]) : path.endsWith('/backfills/{preview_id}') ? ok({ ...preview, state: confirmed ? 'CONFIRMED' : 'READY' }) : ok({ items: [], total: 0 }));
  post.mockImplementation(async (path: string) => { if (path.endsWith('/confirm')) confirmed = true; return ok(preview); });
  showSettings('integration.manage_project_incentive_sync');
  fireEvent.click(await screen.findByRole('button', { name: '补同步历史审批' }));
  fireEvent.change(screen.getByLabelText('开始时间'), { target: { value: '2026-10-01T08:00' } });
  fireEvent.change(screen.getByLabelText('结束时间'), { target: { value: '2026-10-03T08:00' } });
  fireEvent.click(screen.getByRole('button', { name: '查询数量' }));
  const button = await screen.findByRole('button', { name: '开始同步（3 条）' });
  if (!enabled) { expect(button).toBeDisabled(); expect(confirmed).toBe(false); return; }
  expect(confirmed).toBe(false);
  fireEvent.click(button);
  expect(await screen.findByText('已开始同步，请在下方「同步记录」中查看结果')).toBeVisible();
  expect(post.mock.calls[1]).toEqual(['/api/v1/integrations/project-incentives/backfills/{preview_id}/confirm', { params: { path: { preview_id: 6 } }, body: { request_id: expect.any(String) } }]);
});

it('associates only a selected scoped project and refreshes the version after conflict', async () => {
  let version = 2;
  get.mockImplementation(async (path: string) => {
    if (path.endsWith('/{plan_id}')) return ok({ ...plan, project_id: null, version, attachments: [], history: [], can_link: true });
    if (path.endsWith('/association-options')) return ok({ items: [{ id: 9, project_code: 'P-009', project_name: '核验后的项目' }], total: 1 });
    return ok({ items: [{ ...plan, project_id: null, association_status: 'UNMATCHED' }], total: 1 });
  });
  post.mockResolvedValueOnce({ error: { detail: '方案版本已变化' }, response: new Response(null, { status: 409 }) });
  post.mockResolvedValue(ok(plan));
  showSettings('annotation.link_project_incentive_plans');
  fireEvent.click(await screen.findByRole('button', { name: '匹配项目' }));
  expect(await screen.findByRole('button', { name: '确认匹配' })).toBeDisabled();
  fireEvent.click(await screen.findByRole('button', { name: '选择此项目' }));
  fireEvent.click(screen.getByRole('button', { name: '确认匹配' }));
  await screen.findByText('方案版本已变化');
  expect(post.mock.calls[0][1].body).toEqual({ project_id: 9, version: 2, request_id: expect.any(String) });
  version = 3;
  fireEvent.click(screen.getByRole('button', { name: '重新加载最新状态' }));
  fireEvent.click(await screen.findByRole('button', { name: '选择此项目' }));
  fireEvent.click(screen.getByRole('button', { name: '确认匹配' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.version).toBe(3);
  expect(post.mock.calls[1][1].body.request_id).not.toBe(post.mock.calls[0][1].body.request_id);
  expect(get.mock.calls.every(([path]) => path.includes('/incentive-plans/'))).toBe(true);
});

it('clears open detail on permission changes and ignores a stale detail response', async () => {
  let finish!: (value: unknown) => void;
  get.mockImplementation(async (path: string) => path.endsWith('/{plan_id}') ? new Promise(resolve => { finish = resolve; }) : ok({ items: [plan], total: 1 }));
  showPlans();
  fireEvent.click(await screen.findByRole('button', { name: 'JL-031' }));
  await waitFor(() => expect(finish).toBeDefined());
  get.mockResolvedValue(denied());
  act(() => window.dispatchEvent(new Event('erp:permissions-changed')));
  expect(await screen.findByText('暂无激励方案查看权限')).toBeVisible();
  await act(async () => finish(ok({ ...plan, applicant_name: '过期敏感信息', attachments: [], history: [], can_link: false })));
  expect(screen.queryByText('过期敏感信息')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'JL-031' })).not.toBeInTheDocument();
});

it('uses server paging and does not restore an older project response', async () => {
  let finish!: (value: unknown) => void;
  get.mockImplementation(async (_path: string, options: { params: { path: { project_id: number }; query: { offset: number } } }) => {
    if (options.params.path.project_id === 8) return ok({ items: [{ ...plan, id: 81, serial_number: '新项目方案' }], total: 1 });
    if (options.params.query.offset === 20) return new Promise(resolve => { finish = resolve; });
    return ok({ items: [plan], total: 21 });
  });
  const view = showPlans();
  await screen.findByRole('button', { name: 'JL-031' });
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(finish).toBeDefined());
  expect(screen.queryByRole('button', { name: 'JL-031' })).not.toBeInTheDocument();
  view.rerender(<ProjectIncentivePlans key={8} projectId={8} onDenied={vi.fn()} />);
  expect(await screen.findByRole('button', { name: '新项目方案' })).toBeVisible();
  await act(async () => finish(ok({ items: [{ ...plan, serial_number: '过期第二页' }], total: 21 })));
  expect(screen.queryByText('过期第二页')).not.toBeInTheDocument();
});

it('allows retry-only settings without reading source configuration and supports filtering incomplete jobs', async () => {
  showSettings('integration.retry_project_incentive_sync');
  expect(await screen.findByRole('tab', { name: '激励方案同步' })).toBeVisible();
  expect(await screen.findByText('synthetic-instance')).toBeVisible();
  expect(screen.getByRole('button', { name: '重新同步' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: '保存设置' })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith('/sources'))).toBe(false);
  fireEvent.click(screen.getByRole('switch', { name: '仅看异常或处理中' }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/integrations/project-incentives/jobs', expect.objectContaining({ params: { query: { offset: 0, limit: 20, only_incomplete: true } } })));
});

it('keeps activation disabled until live validation and hides technical app_id, approval_code, tenant_key and attempt_count', async () => {
  showSettings('integration.manage_project_incentive_sync');
  expect(await screen.findAllByText('合成公司 / 合成飞书企业')).toHaveLength(2);
  expect(screen.queryByText('synthetic-project-app')).not.toBeInTheDocument();
  expect(screen.queryByText(source.approval_code)).not.toBeInTheDocument();
  expect(screen.queryByText(/synthetic-tenant/)).not.toBeInTheDocument();
  expect(screen.queryByText('尝试次数')).not.toBeInTheDocument();
  expect(screen.queryByText(/公司 #2/)).not.toBeInTheDocument();
  expect(screen.getByRole('switch', { name: '自动同步' })).toBeDisabled();
  expect(screen.getByText(/首次开启前需由管理员完成飞书附件联通确认/)).toBeVisible();
});

it('reuses retry identity after an uncertain response and ignores completion after permission loss', async () => {
  post.mockResolvedValue({ error: { detail: '网络中断' }, response: new Response(null, { status: 500 }) });
  showSettings('integration.retry_project_incentive_sync');
  fireEvent.click(await screen.findByRole('button', { name: '重新同步' }));
  await screen.findByText('网络中断');
  let finish!: (value: unknown) => void;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  fireEvent.click(screen.getByRole('button', { name: '重新同步' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual(post.mock.calls[0][1].body);
  get.mockResolvedValue(denied());
  act(() => window.dispatchEvent(new Event('erp:permissions-changed')));
  await act(async () => finish(ok({ ...job, state: 'PENDING' })));
  expect(screen.queryByText('synthetic-instance')).not.toBeInTheDocument();
  expect(screen.queryByText(/已重新提交同步/)).not.toBeInTheDocument();
});


it.each([
  [false, 'APPROVED', 'READY'],
  [true, 'REJECTED', 'READY'],
  [true, 'APPROVED', 'FAILED'],
])('does not expose attachment preview when availability is revoked: %s %s %s', async (is_current, source_status, status) => {
  get.mockImplementation(async (path: string) => path.endsWith('/{plan_id}') ? ok({ ...plan, is_current, source_status, attachments: [
    { id: 8, group: 'rules', name: '合成细则.pdf', size: 120, status, download_url: '/api/v1/integrations/project-incentives/plans/31/attachments/8' },
  ], history: [], can_link: false }) : ok({ items: [plan], total: 1 }));
  showPlans();
  fireEvent.click(await screen.findByRole('button', { name: 'JL-031' }));
  expect(await screen.findByText('合成细则.pdf（暂不可下载）')).toBeVisible();
  expect(screen.queryByRole('button', { name: '合成细则.pdf' })).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: '合成细则.pdf' })).not.toBeInTheDocument();
});


it('uses the plan attachment identity and displays a fresh authorization denial in the viewer', async () => {
  get.mockImplementation(async (path: string) => {
    if (path.endsWith('/info')) return denied();
    if (path.endsWith('/{plan_id}')) return ok({ ...plan, attachments: [
      { id: 8, group: 'rules', name: '合成细则.pdf', size: 120, status: 'READY', download_url: '/api/v1/integrations/project-incentives/plans/31/attachments/8' },
    ], history: [], can_link: false });
    return ok({ items: [plan], total: 1 });
  });
  showPlans();
  fireEvent.click(await screen.findByRole('button', { name: 'JL-031' }));
  fireEvent.click(await screen.findByRole('button', { name: '合成细则.pdf' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('当前无权查看此文件。');
  expect(get).toHaveBeenCalledWith('/api/v1/integrations/project-incentives/plans/{plan_id}/attachments/{attachment_id}/info', expect.objectContaining({ params: { path: { plan_id: 31, attachment_id: 8 } } }));
  expect(screen.queryByRole('link', { name: '下载原文件' })).not.toBeInTheDocument();
});
