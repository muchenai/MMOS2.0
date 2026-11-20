// 保留原七项回归意图，改用新结构化协议；不测试已退役的 JSON 编辑/无参数确认。
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { SyncCenterPage } from '../organization-sync/SyncCenterPage';
import { EMPTY_CAPABILITIES } from './permissions';

const { get, post, patch, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PATCH: patch, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const config = { id: 1, version: 2, company_id: 1, company_name: '测试公司', tenant_key: 'test', tenant_name: '测试飞书', authority_mode: 'ERP', read_enabled: true, writeback_enabled: false, approval_enabled: false, can_request_preview: true, can_manage_mapping: true, can_confirm_import: true, can_provision_accounts: true };
const batch = { id: 3, status: 'PREVIEW', mode: 'DIFF', tenant_key: 'test', requested_by_id: 1, confirmed_by_id: null, confirmed_at: null, error_code: '', created_at: '2026-10-12T00:00:00Z', scope: {}, summary: { READY: 1 }, departments: [], items: [], schema_version: 2, config_id: 1, version: 4, config_version: 2, preview_digest: 'a'.repeat(64), direction: 'INBOUND', restricted: false, read_only: true };
const item = { id: 5, batch_id: 3, entity_kind: 'PERSON', item_key: 'PERSON:test', target_id: 9, target_name: '张三', employee_no: 'E 1', external_id: 'ou-test', action: 'IMPORT', status: 'READY', classification: 'CHANGED', decision: '', version: 1, expected_version: 0, attempt_count: 0, error_code: '', created_at: batch.created_at, updated_at: batch.created_at, proposed_values: { name: '张三', employee_no: 'E 1' }, before_values: {} };
const caps = { ...EMPTY_CAPABILITIES, operations: { 'integration.view_sync': true, 'integration.manage_mapping': true, 'integration.confirm_import': true, 'integration.preview_sync': true, 'iam.provision_directory_accounts': true } };
let currentBatch = batch;
let currentItem = item;
beforeEach(() => {
  vi.clearAllMocks(); currentBatch = batch; currentItem = item;
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [currentBatch] : path.endsWith('/items') ? { items: [currentItem], total: 1 } : path.includes('/mappings/') ? { items: [], total: 0 } : path.endsWith('/people') ? { items: [{ person_id: 9, name: '张三', employee_no: 'E 1', status: 'ACTIVE', assignment_version: 0 }], count: 1 } : currentBatch)));
  post.mockResolvedValue(ok(currentBatch));
});
function page(navigate = vi.fn()) { return render(<AppProviders><SyncCenterPage capabilities={caps} navigate={navigate} /></AppProviders>); }
async function resume(action = '继续处理') {
  fireEvent.click(await screen.findByRole('button', { name: '同步记录' }));
  fireEvent.click(await screen.findByRole('button', { name: action }));
}
async function open() { await resume(); await screen.findByText('张三'); }

it('shows differences without claiming that opening a batch has imported them', async () => {
  page(); await open();
  expect(await screen.findByText('待确认')).toBeInTheDocument();
  expect(screen.queryByText(/账号同步完成/)).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it('opens the corresponding personnel maintenance page from a difference', async () => {
  const navigate = vi.fn(); page(navigate); await open();
  fireEvent.click(screen.getByRole('button', { name: '维护主库' }));
  expect(navigate).toHaveBeenCalledWith('/people?search=E%201');
});
it('does not issue a bodyless preview request when reading is unavailable', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [{ ...config, read_enabled: false, can_request_preview: false }] : [batch])));
  page(); expect(await screen.findByRole('button', { name: '生成预览' })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});
it('requires a separate account preview before account confirmation', async () => {
  currentBatch = { ...batch, status: 'SUCCEEDED' }; currentItem = { ...item, status: 'SUCCEEDED' };
  page();
  await resume('查看结果');
  expect(await screen.findByRole('button', { name: '暂不开通' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '确认开通' })).not.toBeInTheDocument();
  expect(await screen.findByRole('button', { name: '预览账号' })).toBeDisabled();
});
it('pages server personnel results without a refresh control', async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('/configs') ? [config] : path.endsWith('/batches') ? [batch] : path.endsWith('/items') ? { items: [item], total: 45 } : batch)));
  page(); await open(); fireEvent.click(screen.getByTitle('3'));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/integrations/feishu/directory/batches/{batch_id}/items', expect.objectContaining({ params: { path: { batch_id: 3 }, query: { limit: 20, offset: 40, q: '' } } })));
  expect(screen.queryByRole('button', { name: /刷新/ })).not.toBeInTheDocument();
});
it('routes personnel into verified linking and keeps department mappings in their own form', async () => {
  page(); await open(); fireEvent.click(screen.getByRole('button', { name: '配置' }));
  expect(await screen.findByRole('link', { name: '前往人员关联预检' })).toHaveAttribute('href', '/people?identity_links=1');
  expect(screen.queryByRole('button', { name: '新建明确映射' })).not.toBeInTheDocument();
  expect(screen.queryByRole('textbox', { name: '飞书 open_id' })).not.toBeInTheDocument();
  const realGet = get.getMockImplementation()!;
  get.mockImplementation((path: string) => path === '/api/v1/organization/departments' ? Promise.resolve(ok([])) : realGet(path));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '映射类型' }));
  fireEvent.click(screen.getByText('部门映射', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(await screen.findByRole('button', { name: '新建明确映射' }));
  expect(await screen.findByRole('combobox', { name: '主库对象' })).toBeInTheDocument();
  expect(screen.getByRole('textbox', { name: '飞书 open_department_id' })).toBeInTheDocument();
  expect(screen.queryByRole('textbox', { name: '新职位名称' })).not.toBeInTheDocument();
});
it('decides by item ID, version and preview digest without raw personnel choices', async () => {
  patch.mockImplementation(() => { currentBatch = { ...batch, version: 5 }; currentItem = { ...item, decision: 'APPLY', version: 2 }; return Promise.resolve(ok({ batch_id: 3, version: 5, preview_digest: 'b'.repeat(64), item: currentItem })); });
  page(); await open(); fireEvent.click(screen.getByRole('button', { name: '接受变更' }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/v1/integrations/feishu/directory/batches/{batch_id}/items/{item_id}/decision', expect.objectContaining({ params: { path: { batch_id: 3, item_id: 5 } }, body: { expected_version: 4, item_version: 1, preview_digest: 'a'.repeat(64), decision: 'APPLY' } })));
  await waitFor(() => expect(screen.queryByRole('button', { name: '接受变更' })).not.toBeInTheDocument());
});
