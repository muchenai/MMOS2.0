import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { App } from 'antd';
import ProjectGroupSettings from './ProjectGroupSettings';
import { ProjectGroupResult } from './ProjectGroupResult';
import { legacyCapabilities } from '../../test/fixtures';
const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const automaticMembers = [
  { code: 'pm', label: '责任 PM', description: '立项申请指定的项目经理（子项目为子项目责任 PM）；自动入群并设为群主', group_role: 'OWNER', required: true },
  { code: 'pa', label: 'PA', description: '立项申请填写的 PA（支持多人），未填时不拉入', group_role: 'MEMBER', required: false },
  { code: 'qa_lead', label: 'QA 负责人', description: '立项申请填写的 QA 负责人（支持多人），未填时不拉入', group_role: 'MEMBER', required: false },
  { code: 'deputy_pm', label: '代理 PM', description: '立项申请填写的代理 PM，未填时不拉入', group_role: 'MEMBER', required: false },
  { code: 'mentor_pm', label: '带教 PM', description: '立项申请填写的带教 PM，未填时不拉入', group_role: 'MEMBER', required: false },
  { code: 'initiator', label: '立项发起人', description: '提交该次立项申请的操作人，与项目角色重复时自动去重', group_role: 'MEMBER', required: true },
  { code: 'bot', label: '项目应用机器人', description: '负责创建并核验项目群的应用机器人，自动入群', group_role: 'BOT', required: true },
];
const config = { sync_config_id: 8, company_id: 2, company_name: '合成公司', tenant_name: '合成租户', app_id: 'synthetic', version: 3, enabled: true, person_ids: [7], people: [{ id: 7, label: '合成CEO' }], department_ids: [9], departments: [{ id: 9, label: '合成PMO部门' }], automatic_members: automaticMembers, execution_enabled: false };
const caps = { ...legacyCapabilities, operations: { 'integration.configure_project_groups': true } };
beforeEach(() => { get.mockReset(); put.mockReset(); get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/options') ? { people: [{ id: 7, label: '合成CEO' }], departments: [{ id: 9, label: '合成PMO部门' }] } : [config]))); put.mockResolvedValue(ok({ ...config, version: 4 })); });
it('opens only the readonly type tab for an output viewer', async () => {
  get.mockResolvedValue(ok({ items: [], total: 0, revision: 1, can_manage: false }));
  render(<App><ProjectGroupSettings capabilities={{ ...caps, operations: { 'annotation.view_project_output': true } }} /></App>);
  expect(await screen.findByRole('tab', { name: '产出人员类型' })).toBeVisible();
  expect(screen.queryByRole('tab', { name: '自动建群' })).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '立项审批' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '新增类型' })).not.toBeInTheDocument();
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/output-person-types', expect.any(Object)));
});
it('loads minimal contexts, keeps current labels and submits versioned choices only once', async () => {
  render(<App><ProjectGroupSettings capabilities={caps} /></App>);
  await screen.findByText('合成CEO');
  expect(screen.getByText('合成PMO部门')).toBeVisible();
  expect(screen.getByText(/当前暂不执行自动建群/)).toBeVisible();
  const save = screen.getByRole('button', { name: '保存配置' });
  fireEvent.click(save); fireEvent.click(save);
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put.mock.calls[0][1].body).toMatchObject({ version: 3, enabled: true, person_ids: [7], department_ids: [9], idempotency_key: expect.any(String) });
  expect(get.mock.calls.every(([path]) => path.includes('/project-groups/'))).toBe(true);
});
it('saves on LAN HTTP without randomUUID and reuses a retry key only for unchanged choices', async () => {
  const webCrypto = globalThis.crypto;
  vi.stubGlobal('crypto', { getRandomValues: webCrypto.getRandomValues.bind(webCrypto) });
  put.mockResolvedValue({ error: { detail: '网络中断' }, response: new Response('', { status: 500 }) });
  try {
    render(<App><ProjectGroupSettings capabilities={caps} /></App>);
    await screen.findByText('合成CEO');
    const save = screen.getByRole('button', { name: '保存配置' });
    fireEvent.click(save); fireEvent.click(save);
    await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
    await screen.findByText('网络中断');
    const first = put.mock.calls[0][1].body;
    expect(first.idempotency_key).toMatch(/^[0-9a-f]{32}$/);
    expect(screen.queryByText(/randomUUID/)).not.toBeInTheDocument();
    await waitFor(() => expect(save).not.toHaveClass('ant-btn-loading'));
    fireEvent.click(save);
    await waitFor(() => expect(put).toHaveBeenCalledTimes(2));
    expect(put.mock.calls[1][1].body).toEqual(first);
    await screen.findByText('网络中断');
    await waitFor(() => expect(save).not.toHaveClass('ant-btn-loading'));
    fireEvent.click(screen.getByRole('switch', { name: '启用自动建群' }));
    fireEvent.click(save);
    await waitFor(() => expect(put).toHaveBeenCalledTimes(3));
    expect(put.mock.calls[2][1].body.enabled).toBe(false);
    expect(put.mock.calls[2][1].body.idempotency_key).not.toBe(first.idempotency_key);
  } finally {
    vi.unstubAllGlobals();
  }
});
it.each([409, 422, 500])('retains choices on %s and gives conflict guidance', async status => {
  put.mockResolvedValue({ error: { detail: '合成校验提示' }, response: new Response('', { status }) });
  render(<App><ProjectGroupSettings capabilities={caps} /></App>);
  await screen.findByText('合成CEO'); fireEvent.click(screen.getByRole('button', { name: '保存配置' }));
  await screen.findByText('合成校验提示');
  expect(screen.getByText('合成CEO')).toBeVisible();
});
it('clears configuration and ignores a late save after authorization changes', async () => {
  let done!: (value: unknown) => void;
  put.mockImplementation(() => new Promise(resolve => { done = resolve; }));
  render(<App><ProjectGroupSettings capabilities={caps} /></App>);
  await screen.findByText('合成CEO'); fireEvent.click(screen.getByRole('button', { name: '保存配置' }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  get.mockImplementation(() => new Promise(() => {}));
  act(() => window.dispatchEvent(new Event('erp:permissions-changed')));
  expect(screen.queryByText('合成CEO')).not.toBeInTheDocument();
  await act(async () => done(ok({ ...config, version: 4 })));
  expect(screen.queryByText('配置已保存')).not.toBeInTheDocument();
});
it('requires the explicit operation without requesting HR or sync reads', () => {
  render(<ProjectGroupSettings capabilities={{ ...caps, operations: {} }} />);
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByRole('button', { name: '保存配置' })).not.toBeInTheDocument();
});
it('clears a failed authorization read and discards late project data after revocation', async () => {
  let finish!: (value: unknown) => void;
  get.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const denied = vi.fn();
  render(<ProjectGroupResult projectId={5} onDenied={denied} />);
  get.mockResolvedValue({ error: { detail: 'revoked' }, response: new Response('', { status: 403 }) });
  act(() => window.dispatchEvent(new Event('erp:permissions-changed')));
  await waitFor(() => expect(denied).toHaveBeenCalledTimes(1));
  await act(async () => finish(ok({ request_id: 'old', state: 'SUCCEEDED', group_name: '不应恢复的群名', chat_id: 'oc_old', reason: '', member_count: 1, verified_member_count: 1 })));
  expect(screen.queryByText('不应恢复的群名')).not.toBeInTheDocument();
});
it('labels a failed result query as refresh only, without an ambiguous retry action', async () => {
  get.mockResolvedValue({ error: { detail: '结果查询暂不可用' }, response: new Response('', { status: 500 }) });
  render(<ProjectGroupResult projectId={5} onDenied={vi.fn()} />);
  await screen.findByText('结果查询暂不可用');
  expect(screen.getAllByRole('button')).toHaveLength(1);
  expect(screen.queryByRole('button', { name: /重试|创建/ })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '刷新建群结果' })).toBeVisible();
});
it('deduplicates an ambiguous save retry with the same idempotency key and preserves changed input', async () => {
  put.mockResolvedValueOnce({ error: { detail: '网络中断' }, response: new Response('', { status: 500 }) });
  render(<App><ProjectGroupSettings capabilities={caps} /></App>);
  await screen.findByText('合成CEO');
  fireEvent.click(screen.getByRole('switch', { name: '启用自动建群' }));
  fireEvent.click(screen.getByRole('button', { name: '保存配置' }));
  await screen.findByText('网络中断');
  expect(screen.getByRole('switch', { name: '启用自动建群' })).not.toBeChecked();
  await waitFor(() => expect(screen.getByRole('button', { name: '保存配置' })).not.toHaveClass('ant-btn-loading'));
  fireEvent.click(screen.getByRole('button', { name: '保存配置' }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(2));
  expect(put.mock.calls[0][1].body.enabled).toBe(false);
  expect(put.mock.calls[1][1].body.idempotency_key).toBe(put.mock.calls[0][1].body.idempotency_key);
});
it.each([[null, '未触发自动建群'], ['PENDING', '等待建群'], ['RUNNING', '正在建群'], ['SUCCEEDED', '建群成功'], ['FAILED', '建群失败'], ['UNKNOWN', '结果待核实']])('shows %s from state even with a null request ID and offers read-only refresh', async (state, label) => {
  get.mockResolvedValue(ok({ request_id: null, state, group_name: '完整客户 · 完整项目名称 · SYNTH-001', chat_id: state === 'UNKNOWN' ? 'oc_observed' : state === 'SUCCEEDED' ? 'oc_verified' : '', reason: state === 'FAILED' ? '自动建群配置未启用' : '', member_count: 4, verified_member_count: 0, excluded_member_count: state === 'SUCCEEDED' ? 1 : 0, owner_name: state === 'SUCCEEDED' ? '合成PM' : '' }));
  render(<ProjectGroupResult projectId={5} onDenied={vi.fn()} />);
  await screen.findByText(label!);
  if (state) expect(screen.getByText('完整客户 · 完整项目名称 · SYNTH-001')).toBeVisible();
  if (state === 'UNKNOWN') { expect(screen.getByText(/可能已创建/)).toBeVisible(); expect(screen.getByText('oc_observed')).toBeVisible(); }
  if (state === 'SUCCEEDED') {
    expect(screen.getByRole('link', { name: '打开项目群' })).toHaveAttribute('href', 'https://applink.feishu.cn/client/chat/open?openChatId=oc_verified');
    expect(screen.getByText('合成PM（责任 PM）')).toBeVisible();
    expect(screen.getByText(/已按飞书状态排除 1 名/)).toBeVisible();
  } else {
    expect(screen.queryByText(/责任 PM/)).not.toBeInTheDocument();
  }
  if (state === 'FAILED') expect(screen.getByText('自动建群配置未启用')).toBeVisible();
  expect(screen.queryByRole('button', { name: /重试|创建/ })).not.toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole('button', { name: '刷新建群结果' })).not.toHaveClass('ant-btn-loading'));
  fireEvent.click(screen.getByRole('button', { name: '刷新建群结果' }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(put).not.toHaveBeenCalled();
});

it('supports several people and departments, preserves searched labels while searching other entries', async () => {
  get.mockImplementation((path: string, args: { params?: { query?: { search?: string } } }) => Promise.resolve(ok(path.endsWith('/options')
    ? { people: args.params?.query?.search ? [{ id: 8, label: '张三 · E008' }] : [{ id: 7, label: '合成CEO' }], departments: [{ id: 9, label: '合成PMO部门' }, { id: 10, label: '交付中心' }] } : [config])));
  put.mockResolvedValue({ error: { detail: '保留选项' }, response: new Response('', { status: 500 }) });
  render(<App><ProjectGroupSettings capabilities={caps} /></App>);
  const people = await screen.findByRole('combobox', { name: '额外加入的人员' });
  fireEvent.mouseDown(people);
  fireEvent.change(people, { target: { value: '张三' } });
  fireEvent.click(await screen.findByText('张三 · E008', { selector: '.ant-select-item-option-content' }));
  fireEvent.keyDown(people, { key: 'Escape' });
  const departments = screen.getByRole('combobox', { name: '额外加入的部门' });
  fireEvent.mouseDown(departments);
  fireEvent.click(await screen.findByText('交付中心', { selector: '.ant-select-item-option-content' }));
  fireEvent.keyDown(departments, { key: 'Escape' });
  fireEvent.click(screen.getByRole('button', { name: '保存配置' }));
  await waitFor(() => expect(put.mock.calls[0][1].body).toMatchObject({ person_ids: [7, 8], department_ids: [9, 10] }));
  expect(screen.getByText('张三 · E008', { selector: '.ant-select-selection-item-content' })).toBeVisible();
});

it('allows both extra selections to be empty while enabled', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/options') ? { people: [], departments: [] } : [{ ...config, tenant_name: '', person_ids: [], department_ids: [], people: [], departments: [] }])));
  render(<App><ProjectGroupSettings capabilities={caps} /></App>);
  fireEvent.click(await screen.findByRole('button', { name: '保存配置' }));
  expect(screen.getByText('合成公司')).toBeVisible();
  expect(screen.queryByText(/合成公司 \//)).not.toBeInTheDocument();
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put.mock.calls[0][1].body).toMatchObject({ enabled: true, person_ids: [], department_ids: [] });
});

it('displays all automatic group member roles and PM ownership notice', async () => {
  render(<App><ProjectGroupSettings capabilities={caps} /></App>);
  const region = await screen.findByRole('region', { name: '默认自动拉入人员' });
  expect(region).toBeVisible();
  for (const text of ['责任 PM', '自动设为群主', 'PA', 'QA 负责人', '代理 PM', '带教 PM', '立项发起人', '项目应用机器人']) {
    expect(region).toHaveTextContent(text);
  }
  expect(region).toHaveTextContent('手填的“客户经理”不自动入群');
});
