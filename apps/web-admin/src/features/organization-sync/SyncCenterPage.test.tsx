import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import type { Schema } from '../projects/api';
import { SyncCenterPage } from './SyncCenterPage';
import { SyncBatchDetail } from './SyncBatchDetail';

const { get, post, patch, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PATCH: patch, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const config: Schema['SyncConfigurationOut'] = { id: 1, version: 2, company_id: 1, company_name: '测试公司', tenant_key: 'test', tenant_name: '测试飞书', authority_mode: 'INITIALIZING', read_enabled: true, writeback_enabled: false, approval_enabled: false, can_request_preview: true, can_manage_mapping: true, can_confirm_import: true, can_provision_accounts: false };
const batch: Schema['DirectoryBatchOut'] = { id: 3, status: 'PREVIEW', mode: 'INITIAL', tenant_key: 'test', requested_by_id: 1, confirmed_by_id: null, confirmed_at: null, error_code: '', created_at: '2026-10-12T00:00:00Z', scope: {}, summary: { READY: 1 }, departments: [], items: [], schema_version: 2, config_id: 1, version: 4, config_version: 2, preview_digest: 'a'.repeat(64), direction: 'INBOUND', restricted: false, read_only: true };
const item: Schema['SyncItemOut'] = { id: 5, batch_id: 3, entity_kind: 'PERSON', item_key: 'PERSON:test', target_id: null, target_name: null, employee_no: null, external_id: 'ou-test', action: 'IMPORT', status: 'READY', classification: 'NEW', decision: '', version: 1, expected_version: null, attempt_count: 0, error_code: '', created_at: batch.created_at, updated_at: batch.created_at, proposed_values: { name: '合成员工', employee_no: 'E001', department_id: 2, position_id: 4 }, before_values: {} };
const capabilities = { ...EMPTY_CAPABILITIES, operations: { 'integration.view_sync': true, 'integration.manage_mapping': true, 'integration.preview_sync': true, 'integration.confirm_import': true } };
function page() { return render(<AppProviders><SyncCenterPage capabilities={capabilities} navigate={vi.fn()} /></AppProviders>); }
async function resume(action = '继续处理') {
  fireEvent.click(await screen.findByRole('button', { name: '同步记录' }));
  fireEvent.click(await screen.findByRole('button', { name: action }));
}
async function open() { await resume(); await screen.findByText('合成员工'); }

beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [batch] : path.endsWith('/items') ? { items: [item], total: 1 } : path.includes('/mappings/') ? { items: [], total: 0 } : batch)));
  post.mockResolvedValue(ok(batch));
});

it('keeps details mounted during slow polling and stops once preview is ready', async () => {
  let reads = 0;
  let finish!: (value: ReturnType<typeof ok>) => void;
  const pending = new Promise<ReturnType<typeof ok>>(resolve => { finish = resolve; });
  const running = { ...batch, status: 'READING' };
  get.mockImplementation((path: string) => {
    if (path.endsWith('/configs')) return Promise.resolve(ok([config]));
    if (path.endsWith('/batches')) return Promise.resolve(ok([running]));
    if (path.endsWith('/items')) return Promise.resolve(ok({ items: [item], total: 1 }));
    reads++;
    return reads === 1 ? Promise.resolve(ok({ ...running })) : pending;
  });
  page(); await open();
  const search = screen.getByRole('searchbox', { name: '搜索目录明细' });
  fireEvent.change(search, { target: { value: '保留输入' } });
  try {
    await waitFor(() => expect(reads).toBe(2), { timeout: 4000 });
    expect(screen.getByText('合成员工')).toBeInTheDocument();
    expect(search).toBeInTheDocument();
    expect(search).toHaveValue('保留输入');
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 2200)); });
    expect(reads).toBe(2);
    await act(async () => { finish(ok({ ...batch, version: 5 })); });
    await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/items'))).toHaveLength(2));
    expect(screen.getByRole('searchbox', { name: '搜索目录明细' })).toBe(search);
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 2200)); });
    expect(reads).toBe(2);
  } finally { finish(ok({ ...batch, version: 5 })); }
});

it('does not reload items when polling returns a new object with the same batch version', async () => {
  const running = { ...batch, status: 'RUNNING' };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [running] : path.endsWith('/items') ? { items: [item], total: 1 } : { ...running })));
  page(); await open();
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/{batch_id}'))).toHaveLength(2), { timeout: 4000 });
  expect(screen.getByText('合成员工')).toBeInTheDocument();
  expect(get.mock.calls.filter(([path]) => path.endsWith('/items'))).toHaveLength(1);
});

it('keeps the current items page but invalidates import preparation after a new batch version', async () => {
  let current = { ...batch };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [current] : path.endsWith('/items') ? { items: [item], total: 45 } : { ...current })));
  post.mockResolvedValue(ok({ batch_id: 3, version: 4, preview_digest: batch.preview_digest, can_confirm: true, blocked_reasons: [] }));
  page(); await open();
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/items$/), expect.objectContaining({ params: { path: { batch_id: 3 }, query: { limit: 20, offset: 20, q: '' } }, signal: expect.any(AbortSignal) })));
  fireEvent.click(screen.getByRole('button', { name: '导入检查' }));
  expect(await screen.findByRole('button', { name: '确认导入' })).toBeEnabled();
  current = { ...batch, version: 5 };
  fireEvent.click(screen.getByRole('button', { name: '检查状态' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: '确认导入' })).not.toBeInTheDocument());
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/items')).length).toBeGreaterThanOrEqual(3));
  expect(get.mock.calls.filter(([path]) => path.endsWith('/items')).at(-1)?.[1].params.query.offset).toBe(20);
  expect(post).toHaveBeenCalledTimes(1);
});

it('never offers old-version item decisions while new-version items are loading', async () => {
  let finish!: (value: ReturnType<typeof ok>) => void;
  const pending = new Promise<ReturnType<typeof ok>>(resolve => { finish = resolve; });
  const renderDetail = (version: number) => <AppProviders><SyncBatchDetail batch={{ ...batch, version }} config={config} capabilities={capabilities} retry={vi.fn()} onClose={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} navigate={vi.fn()} /></AppProviders>;
  const view = render(renderDetail(4));
  await screen.findByText('合成员工');
  get.mockReturnValue(pending);
  view.rerender(renderDetail(5));
  expect(screen.queryByRole('button', { name: '接受变更' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '导入检查' })).toBeDisabled();
  await act(async () => { finish(ok({ items: [{ ...item, version: 2 }], total: 1 })); });
  expect(await screen.findByRole('button', { name: '接受变更' })).toBeEnabled();
});

it('explicit status checks refresh item progress even when the batch version is unchanged', async () => {
  const retry = vi.fn();
  render(<AppProviders><SyncBatchDetail batch={{ ...batch, status: 'RUNNING' }} config={config} capabilities={capabilities} retry={retry} onClose={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('合成员工');
  get.mockResolvedValue(ok({ items: [{ ...item, target_name: '已更新明细', status: 'SUCCEEDED', version: 2 }], total: 1 }));
  fireEvent.click(screen.getByRole('button', { name: '检查状态' }));
  expect(await screen.findByText('已更新明细')).toBeInTheDocument();
  expect(retry).toHaveBeenCalledOnce();
});

it('clears independent account confirmation evidence on batch refresh', async () => {
  let current = { ...batch, status: 'SUCCEEDED' };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [{ ...config, can_provision_accounts: true }] : path.endsWith('/batches') ? [current] : path.endsWith('/items') ? { items: [{ ...item, target_id: 7, target_name: '合成员工', employee_no: 'E007', status: 'SUCCEEDED' }], total: 1 } : { ...current })));
  post.mockResolvedValue(ok({ can_confirm: true, preview_digest: 'b'.repeat(64), items: [] }));
  render(<AppProviders><SyncCenterPage capabilities={{ ...capabilities, operations: { ...capabilities.operations, 'iam.provision_directory_accounts': true } }} navigate={vi.fn()} /></AppProviders>);
  await resume('查看结果');
  const select = await screen.findByRole('combobox', { name: '选择开通账号人员' });
  await waitFor(() => expect(select).toBeEnabled());
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText('合成员工 · E007', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(screen.getByRole('button', { name: '预览账号' }));
  expect(await screen.findByRole('button', { name: '确认开通' })).toBeEnabled();
  current = { ...current, version: 5 };
  fireEvent.click(screen.getByRole('button', { name: '检查状态' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: '确认开通' })).not.toBeInTheDocument());
  expect(post).toHaveBeenCalledTimes(1);
});

it('opens approval configuration without directory reads for a configure-only operator', async () => {
  get.mockResolvedValue(ok({ items: [] }));
  const onlyConfigure = { ...EMPTY_CAPABILITIES, operations: { 'integration.configure_hr_approvals': true } };
  render(<AppProviders><SyncCenterPage capabilities={onlyConfigure} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByLabelText('人事审批自动生效')).toBeInTheDocument();
  expect(await screen.findByText('暂无可配置的 HR 审批公司')).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/approval-execution/configurations', expect.anything());
  expect(get.mock.calls.some(([path]) => path.includes('/directory/') || path.endsWith('/configs'))).toBe(false);
});

it('uses the unified center and never displays legacy JSON snapshots', async () => {
  page();
  expect(await screen.findByLabelText('飞书同步中心')).toBeInTheDocument();
  await open();
  expect(screen.getByText('E001')).toBeInTheDocument();
  expect(screen.queryByText(/自动建立飞书登录关联/)).not.toBeInTheDocument();
  expect(document.querySelector('pre')).toBeNull();
  expect(screen.queryByRole('button', { name: /刷新/ })).not.toBeInTheDocument();
});

it('shows the ordered workflow and keeps configuration outside the steps', async () => {
  page();
  for (const title of ['选择来源', '核对差异', '导入资料', '开通账号']) expect(screen.getByText(title)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '确认导入' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '预览账号' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '配置' }));
  expect(await screen.findByRole('tab', { name: '审批映射' })).toBeInTheDocument();
});

it('generates a preview with selected configuration version and idempotency key', async () => {
  page();
  fireEvent.click(await screen.findByRole('button', { name: '生成预览' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/integrations/feishu/directory/batches', expect.objectContaining({ body: { config_id: 1, config_version: 2, idempotency_key: expect.any(String) } })));
});

it('opens batch details and requests a preview on LAN HTTP without randomUUID', async () => {
  const webCrypto = globalThis.crypto;
  vi.stubGlobal('crypto', { getRandomValues: webCrypto.getRandomValues.bind(webCrypto) });
  try {
    page();
    await open();
    fireEvent.click(screen.getByRole('button', { name: '返回来源' }));
    fireEvent.click(screen.getByRole('button', { name: '生成预览' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/api/v1/integrations/feishu/directory/batches',
      expect.objectContaining({ body: expect.objectContaining({ idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/) }) }),
    ));
  } finally {
    vi.unstubAllGlobals();
  }
});

it('requires server preflight before confirming an import', async () => {
  post.mockResolvedValue(ok({ batch_id: 3, version: 4, preview_digest: batch.preview_digest, preparation_passed: true, execution_enabled: true, can_confirm: false, blocked_reasons: ['decisions_incomplete'] }));
  page(); await open();
  expect(screen.queryByRole('button', { name: '确认导入' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '导入检查' }));
  expect(await screen.findByText('还有变更待核对')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '确认导入' })).toBeDisabled();
});

it('clears confirmation evidence after conflict and does not retry automatically', async () => {
  post.mockResolvedValue({ error: { detail: '预览基础已变化' }, response: new Response('', { status: 409 }) });
  page(); await open();
  fireEvent.click(screen.getByRole('button', { name: '导入检查' }));
  expect(await screen.findByText(/请重新生成预览/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '确认导入' })).not.toBeInTheDocument();
  expect(post).toHaveBeenCalledTimes(1);
});

it('uses backend paging instead of exposing all personnel at once', async () => {
  get.mockImplementation((path: string, init?: { params?: { query?: { offset?: number } } }) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [batch] : path.endsWith('/items') ? { items: [{ ...item, proposed_values: { name: init?.params?.query?.offset ? '后页员工' : '首页员工', employee_no: 'E001' } }], total: 45 } : batch)));
  page(); await resume();
  await screen.findByText('首页员工');
  fireEvent.click(screen.getByTitle('3'));
  expect(await screen.findByText('后页员工')).toBeInTheDocument();
  expect(screen.queryByText('首页员工')).not.toBeInTheDocument();
});

it('does not expose import or account actions to read-only users', async () => {
  render(<AppProviders><SyncCenterPage capabilities={{ ...EMPTY_CAPABILITIES, operations: { 'integration.view_sync': true } }} navigate={vi.fn()} /></AppProviders>);
  await open();
  expect(screen.queryByRole('button', { name: '导入检查' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '确认开通' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '接受变更' })).not.toBeInTheDocument();
});

it('clears batch detail when a scoped item request is denied', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/items') ? { error: { detail: 'revoked' }, response: new Response('', { status: 403 }) } : ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [batch] : batch)));
  page();
  await resume();
  await screen.findByText(/当前无权访问或记录不存在/);
  await waitFor(() => expect(screen.queryByRole('region', { name: '同步流程' })).not.toBeInTheDocument());
});

it('shows typed before and proposed values for an explicitly reviewed change', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [batch] : path.endsWith('/items') ? { items: [{ ...item, before_values: { name: '旧姓名' }, proposed_values: { name: '新姓名' } }], total: 1 } : batch)));
  page(); await resume();
  fireEvent.click(await screen.findByRole('button', { name: '展开行' }));
  expect(await screen.findByText('旧姓名')).toBeInTheDocument();
  expect(await screen.findAllByText('新姓名')).not.toHaveLength(0);
});

it('disables preparation while a decision is still being saved', async () => {
  let complete: ((value: ReturnType<typeof ok>) => void) | undefined;
  patch.mockImplementation(() => new Promise(resolve => { complete = resolve; }));
  page(); await open(); fireEvent.click(screen.getByRole('button', { name: '接受变更' }));
  try {
    expect(screen.getByRole('button', { name: /导入检查/ })).toBeDisabled();
  } finally {
    complete?.(ok({ batch_id: 3, version: 4, preview_digest: batch.preview_digest, item }));
    await waitFor(() => expect(screen.getByLabelText('飞书同步中心')).toBeInTheDocument());
  }
});

it('reloads configuration and batch list when a polled import finishes', async () => {
  let current = { ...batch, status: 'RUNNING' };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [current] : path.endsWith('/items') ? { items: [], total: 0 } : current)));
  page(); await resume();
  await screen.findAllByText('导入中');
  const before = get.mock.calls.filter(([path]) => path.endsWith('/configs')).length;
  current = { ...batch, version: 5, status: 'SUCCEEDED' };
  await screen.findAllByText('全部成功', {}, { timeout: 4000 });
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/configs')).length).toBeGreaterThan(before));
  expect(screen.queryByText('导入中')).not.toBeInTheDocument();
});

it('opens approval option mappings and saves explicit target with current versions', async () => {
  const mapping = { id: 8, kind: 'departments', target_id: 2, target_name: '目标部门', employee_no: null, external_value: '审批部门原文', external_value_type: 'APPROVAL_TEXT', version: 3, config_version: 2 };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [batch] : path.includes('/approval-mappings/') ? { items: [mapping], total: 1 } : path === '/api/v1/organization/departments' ? [{ organization_id: 2, organization_name: '目标部门', status: 'ACTIVE', version: 4 }] : batch)));
  put.mockResolvedValue(ok({ ...mapping, version: 4 }));
  page();
  fireEvent.click(await screen.findByRole('button', { name: '配置' }));
  fireEvent.click(await screen.findByRole('tab', { name: '审批映射' }));
  expect(await screen.findByRole('columnheader', { name: '审批选项原文' })).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: '主库目标' })).toBeInTheDocument();
  expect(screen.getByRole('columnheader', { name: '映射版本' })).toBeInTheDocument();
  expect(screen.queryByRole('columnheader', { name: '员工编号' })).not.toBeInTheDocument();
  fireEvent.click(await screen.findByRole('button', { name: '编辑映射' }));
  expect(await screen.findByLabelText('审批选项原文')).toBeDisabled();
  const save = screen.getByRole('button', { name: '保存明确映射' });
  await waitFor(() => expect(save).toBeEnabled());
  fireEvent.click(save);
  await waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/integrations/feishu/configs/{config_id}/approval-mappings/{kind}', expect.objectContaining({ params: { path: { config_id: 1, kind: 'departments' } }, body: { config_version: 2, target_version: 4, target_id: 2, external_value: '审批部门原文', expected_version: 3 } })));
});

it('does not allow read-only users to create approval mappings', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [batch] : { items: [], total: 0 })));
  render(<AppProviders><SyncCenterPage capabilities={{ ...EMPTY_CAPABILITIES, operations: { 'integration.view_sync': true } }} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '配置' }));
  fireEvent.click(await screen.findByRole('tab', { name: '审批映射' }));
  expect(screen.getByRole('tab', { name: '审批映射' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.queryByRole('button', { name: '新建明确映射' })).not.toBeInTheDocument();
});

it('opens independent account preview from a successful batch without import actions', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [{ ...config, can_provision_accounts: true }] : path.endsWith('/batches') ? [{ ...batch, status: 'SUCCEEDED' }] : path.endsWith('/items') ? { items: [{ ...item, target_id: 7, target_name: '合成员工', employee_no: 'E007', status: 'SUCCEEDED' }], total: 1 } : { ...batch, status: 'SUCCEEDED' })));
  render(<AppProviders><SyncCenterPage capabilities={{ ...capabilities, operations: { ...capabilities.operations, 'iam.provision_directory_accounts': true } }} navigate={vi.fn()} /></AppProviders>);
  await resume('查看结果');
  expect(await screen.findByRole('button', { name: '预览账号' })).toBeDisabled();
  expect(screen.getByRole('combobox', { name: '选择开通账号人员' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: '导入检查' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '确认导入' })).not.toBeInTheDocument();
});

it('discards an open mapping editor when the mapping read permission is revoked', async () => {
  let revoked = false;
  get.mockImplementation((path: string) => Promise.resolve(path.includes('/mappings/') && revoked ? { error: { detail: 'revoked' }, response: new Response('', { status: 403 }) } : ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [batch] : path.includes('/mappings/') ? { items: [{ id: 8, kind: 'persons', target_id: 7, target_name: '合成员工', employee_no: 'E007', external_value: 'ou-protected', external_value_type: 'OPEN_ID', version: 1, config_version: 2 }], total: 1 } : { items: [], count: 0 })));
  page(); fireEvent.click(await screen.findByRole('button', { name: '配置' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '映射类型' }));
  fireEvent.click(await screen.findByText('部门映射'));
  fireEvent.click(await screen.findByRole('button', { name: '编辑映射' }));
  expect(await screen.findByLabelText('飞书 open_department_id')).toHaveValue('ou-protected');
  revoked = true;
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText(/已清除页面资料/);
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(screen.queryByText('ou-protected')).not.toBeInTheDocument();
});

it('opens a partial failure on failed items and blocks account selection for an authorized operator', async () => {
  const partial = { ...batch, status: 'PARTIAL_FAILED', summary: { FAILED: 2, SUCCEEDED: 21 } };
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith('/configs') ? [{ ...config, can_provision_accounts: true }] :
    path.endsWith('/batches') ? [partial] : path.endsWith('/items') ? { items: [{ ...item, status: 'FAILED' }], total: 2 } : partial,
  )));
  render(<AppProviders><SyncCenterPage capabilities={{ ...capabilities, operations: { ...capabilities.operations, 'iam.provision_directory_accounts': true } }} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '同步记录' }));
  expect(await screen.findByText('23')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看结果' }));
  expect(await screen.findByText('导入失败')).toBeInTheDocument();
  expect(get.mock.calls.filter(([path]) => path.endsWith('/items')).at(-1)?.[1].params.query.status).toBe('FAILED');
  expect(screen.queryByRole('combobox', { name: '选择开通账号人员' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('radio', { name: '全部' }));
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/items')).at(-1)?.[1].params.query.status).toBeUndefined());
  expect(post).not.toHaveBeenCalled();
});

it('requires an explicit source when several configurations exist', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config, { ...config, id: 2, tenant_name: '第二通讯录' }] : [])));
  page();
  expect(await screen.findByRole('button', { name: '生成预览' })).toBeDisabled();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '同步来源' }));
  fireEvent.click(await screen.findByText('测试公司 · 第二通讯录', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(screen.getByRole('button', { name: '生成预览' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringMatching(/batches$/), expect.objectContaining({ body: expect.objectContaining({ config_id: 2 }) })));
});

it('exposes work-locations mapping on approval sync configs and translates item error codes into Chinese', async () => {
  const approvalCfg = { ...config, approval_enabled: true };
  const erroredItem = { ...item, status: 'FAILED', error_code: 'primary_department_ambiguous' };
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith('/configs') ? [approvalCfg] :
    path.endsWith('/batches') ? [batch] :
    path.endsWith('/items') ? { items: [erroredItem], total: 1 } :
    path.includes('/mappings/') ? { items: [], total: 0 } :
    batch,
  )));
  page();
  fireEvent.click(await screen.findByRole('button', { name: '配置' }));
  fireEvent.click(await screen.findByRole('tab', { name: '审批映射' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '映射类型' }));
  expect(await screen.findByText('工作地点映射')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '同步记录' }));
  fireEvent.click(await screen.findByRole('button', { name: '继续处理' }));
  expect(await screen.findByText('飞书主部门归属不唯一')).toBeInTheDocument();
  expect(screen.queryByText('primary_department_ambiguous')).not.toBeInTheDocument();
});

it('filters directory sync batches by status and created date range', async () => {
  page();
  fireEvent.click(await screen.findByRole('button', { name: '同步记录' }));
  fireEvent.mouseDown(await screen.findByRole('combobox', { name: '筛选同步状态' }));
  fireEvent.click(await screen.findByText('全部成功', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/integrations/feishu/directory/batches',
    expect.objectContaining({ params: { query: expect.objectContaining({ status: 'SUCCEEDED', offset: 0 }) } }),
  ));
  const startInput = screen.getByPlaceholderText('同步日期起');
  const endInput = screen.getByPlaceholderText('同步日期止');
  fireEvent.mouseDown(startInput);
  fireEvent.change(startInput, { target: { value: '2026-12-01' } });
  fireEvent.keyDown(startInput, { key: 'Enter', code: 'Enter' });
  fireEvent.mouseDown(endInput);
  fireEvent.change(endInput, { target: { value: '2026-12-08' } });
  fireEvent.keyDown(endInput, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/integrations/feishu/directory/batches',
    expect.objectContaining({
      params: { query: expect.objectContaining({ status: 'SUCCEEDED', created_from: '2026-12-01', created_to: '2026-12-08', offset: 0 }) },
    }),
  ));
  fireEvent.click(screen.getByRole('button', { name: /重\s*置/ }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/integrations/feishu/directory/batches',
    expect.objectContaining({ params: { query: { limit: 20, offset: 0, q: '' } } }),
  ));
});

it('hides tenant_key hash, masks OpenID in mappings, shows specific conflict reasons & scoped expanded fields, removes duplicate approval mapping section, and sets sync records title (R27-01/02/03/05/#27)', async () => {
  const hashedConfig: Schema['SyncConfigurationOut'] = {
    ...config,
    company_name: '重庆沐晨科技',
    tenant_key: '1521a2b18088975d',
    tenant_name: '',
    approval_enabled: true,
  };
  const deptConflict: Schema['SyncItemOut'] = {
    id: 88,
    batch_id: 3,
    entity_kind: 'DEPARTMENT',
    item_key: 'DEPARTMENT:salary',
    target_id: null,
    target_name: null,
    employee_no: null,
    external_id: 'od-dept-1',
    action: 'KEEP',
    status: 'CONFLICT',
    classification: 'CONFLICT',
    decision: '',
    version: 1,
    expected_version: null,
    attempt_count: 0,
    error_code: 'parent_mapping_required',
    created_at: batch.created_at,
    updated_at: batch.created_at,
    before_values: { name: null, employee_no: null, department_id: null, position_id: null, parent_id: null },
    proposed_values: { name: '薪酬部', employee_no: null, department_id: null, position_id: null, parent_id: null },
    before_display: { department_name: null, position_name: null, parent_name: null },
    proposed_display: { department_name: null, position_name: null, parent_name: null },
  };
  const conflictBatch = { ...batch, tenant_key: '1521a2b18088975d', summary: { CONFLICT: 1 } };
  const openIdMapping = {
    id: 19,
    kind: 'persons',
    target_id: 7,
    target_name: '张三',
    employee_no: 'MCE0001',
    external_value: 'ou_314c0571b041e51a144bf6ddefea2cc0',
    external_value_type: 'OPEN_ID',
    version: 1,
    config_version: 2,
  };
  get.mockImplementation((path: string) => {
    if (path.endsWith('/configs')) return Promise.resolve(ok([hashedConfig]));
    if (path.endsWith('/batches')) return Promise.resolve(ok([conflictBatch]));
    if (path.endsWith('/items')) return Promise.resolve(ok({ items: [deptConflict], total: 1 }));
    if (path.includes('/mappings/')) return Promise.resolve(ok({ items: [openIdMapping], total: 1 }));
    if (path.endsWith('/approval-execution/configurations')) {
      return Promise.resolve(ok({
        items: [{
          config_id: 1,
          config_version: 2,
          company_name: '重庆沐晨科技',
          version: 1,
          enabled: false,
          enabled_types: ['POSITION_TRANSFER'],
          started_at: null,
          valid_until: null,
          runtime_enabled: true,
          can_manage: true,
          last_scan_at: null,
          last_scan_error: '',
          department_mapping_count: 2,
          position_mapping_count: 3,
        }],
      }));
    }
    if (path.includes('/execution-jobs')) return Promise.resolve(ok({ items: [], total: 0 }));
    return Promise.resolve(ok(conflictBatch));
  });

  render(
    <AppProviders>
      <SyncCenterPage
        capabilities={{
          ...capabilities,
          operations: {
            ...capabilities.operations,
            'integration.configure_hr_approvals': true,
            'organization.view_departments': true,
            'organization.edit_department': true,
          },
        }}
        navigate={vi.fn()}
      />
    </AppProviders>,
  );

  // R27-01: 首页不暴露 16 位哈希
  expect(await screen.findByText('重庆沐晨科技 · 飞书花名册')).toBeInTheDocument();
  expect(screen.queryByText(/1521a2b18088975d/)).not.toBeInTheDocument();

  // R27-02: 同步记录补齐页面标题与 URL section=records
  fireEvent.click(screen.getByRole('button', { name: '同步记录' }));
  expect(await screen.findByRole('heading', { name: '同步记录' })).toBeInTheDocument();
  expect(window.location.search).toContain('section=records');

  // R27-03 & R27-05: 核对差异主表与展开行透出具体原因，隐藏内部 ID 与无关员工字段
  fireEvent.click(screen.getByRole('button', { name: '继续处理' }));
  expect(await screen.findByText('上级部门待关联')).toBeInTheDocument();
  expect(screen.getByText('涉及字段：上级部门')).toBeInTheDocument();
  expect(screen.queryByText('同步校验未通过，待核对')).not.toBeInTheDocument();
  expect(screen.queryByText(/1521a2b18088975d/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: '展开行' }));
  expect(await screen.findByText('校验未通过：上级部门待关联')).toBeInTheDocument();
  expect(screen.getByText('原部门名称')).toBeInTheDocument();
  expect(screen.getByText('拟变更上级部门')).toBeInTheDocument();
  expect(screen.queryByText('原部门 ID')).not.toBeInTheDocument();
  expect(screen.queryByText('原职位 ID')).not.toBeInTheDocument();
  expect(screen.queryByText('原员工编号')).not.toBeInTheDocument();

  // #27 目录映射: OpenID 脱敏，且配置页隐藏 tenant_key；人事审批自动生效移除重复映射区块并支持快捷跳转
  fireEvent.click(screen.getByRole('button', { name: '配置' }));
  expect(await screen.findByText('ou_314c***2cc0')).toBeInTheDocument();
  expect(screen.queryByText('ou_314c0571b041e51a144bf6ddefea2cc0')).not.toBeInTheDocument();
  expect(screen.queryByText(/1521a2b18088975d/)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('tab', { name: '人事审批自动生效' }));
  expect(await screen.findByText('审批选项映射请前往「审批映射」页签统一维护')).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: '审批选项映射' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '前往审批映射' }));
  expect(await screen.findByRole('tab', { name: '审批映射' })).toHaveAttribute('aria-selected', 'true');
});
