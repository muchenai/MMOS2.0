import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { OutputPersonTypeSettings } from './OutputPersonTypeSettings';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ConfigProvider } from 'antd';

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const fail = (status: number, detail: string) => ({ error: { detail }, response: new Response(null, { status }) });
const row = { id: 1, code: 'EXTERNAL_1', billing_key: '方案一', name: '新方案名称', aliases: ['方案一'], enabled: true, notes: '备注', version: 3, updated_by_name: '合成管理员', updated_at: '2026-11-04T01:00:00Z' };
const list = { items: [row], total: 1, revision: 8, can_manage: true };
const preview = { id: 'a6aa582e-8bf2-4abd-a666-4ae93fc50c88', project_id: 3, project_name: '合成项目', registry_version: 8, total_count: 4, changed_count: 2, conflict_count: 1, unchanged_count: 1, affected_report_count: 6, items: [{ fact_id: 5, person_name: '合成待核对', work_date: '2026-10-01', source_type: '未知', before_kind: 'unknown', after_kind: 'unknown', type_name: '', reason: 'TYPE_UNRESOLVED', can_apply: false }], items_truncated: true, status: 'PREVIEWED', expires_at: '2099-11-04T01:30:00Z' };
beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith('reclassification-projects') ? { items: [{ id: 3, name: '合成项目', code: 'SYNTH-3' }], total: 1 } : list)));
  post.mockResolvedValue(ok(preview)); patch.mockResolvedValue(ok(row));
});
function mount(allowManage = true) { return render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><OutputPersonTypeSettings allowManage={allowManage} /></ConfigProvider></AppProviders>); }
async function edit() { fireEvent.click(await screen.findByRole('button', { name: '编辑新方案名称' })); return within(screen.getByRole('dialog')); }
async function selectProject() {
  fireEvent.click(await screen.findByRole('button', { name: '更新历史产出分类' }));
  fireEvent.mouseDown(await screen.findByLabelText('选择项目'));
  fireEvent.click(await screen.findByText('SYNTH-3 · 合成项目', { selector: '.ant-select-item-option-content' }));
}
async function fetchPreview() { await selectProject(); fireEvent.click(screen.getByRole('button', { name: '生成预览' })); await screen.findByText('合成待核对'); }

it('hides internal system codes and mutation controls from readers', async () => {
  mount(false); await screen.findByText('新方案名称');
  expect(screen.queryByText('EXTERNAL_1')).not.toBeInTheDocument();
  expect(screen.queryByText('系统编码')).not.toBeInTheDocument();
  expect(screen.queryByText('字典版本 8')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '新增类型' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '更新历史产出分类' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '编辑新方案名称' })).not.toBeInTheDocument();
});
it('requires backend management eligibility even when explicit capability is present', async () => {
  get.mockResolvedValue(ok({ ...list, can_manage: false })); mount(); await screen.findByText('新方案名称');
  expect(screen.queryByRole('button', { name: '新增类型' })).not.toBeInTheDocument();
});
it('submits row and registry CAS once and preserves edits on conflict without changing billing identity', async () => {
  patch.mockResolvedValue(fail(409, '字典已变更')); mount(); const dialog = await edit();
  fireEvent.change(dialog.getByLabelText('类型名称'), { target: { value: '再次改名' } });
  const save = dialog.getByRole('button', { name: '保存类型' }); fireEvent.click(save); fireEvent.click(save);
  await screen.findByText('字典已变更'); expect(patch).toHaveBeenCalledTimes(1);
  expect(screen.getByText('类型已更新。请记录修改，关闭窗口并刷新后重试。')).toBeInTheDocument();
  expect(patch.mock.calls[0][1]).toMatchObject({ params: { path: { type_id: 1 } }, body: { name: '再次改名', aliases: ['方案一'], enabled: true, notes: '备注', registry_version: 8, version: 3 } });
  expect(dialog.getByLabelText('类型名称')).toHaveValue('再次改名'); expect(patch.mock.calls[0][1].body).not.toHaveProperty('billing_key');
});
it.each([422, 500])('retains input after %s and does not fabricate a successful save', async status => {
  patch.mockResolvedValue(fail(status, '保存未完成')); mount(); const dialog = await edit();
  fireEvent.change(dialog.getByLabelText('备注'), { target: { value: '保留草稿' } }); fireEvent.click(dialog.getByRole('button', { name: '保存类型' }));
  await screen.findByText('保存未完成'); expect(dialog.getByLabelText('备注')).toHaveValue('保留草稿');
});
it('offers placeholders and cancels creation without saving, preserving edits until discarded', async () => {
  mount();
  const add = await screen.findByRole('button', { name: '新增类型' });
  fireEvent.click(add);
  const editor = within(screen.getByRole('dialog'));
  expect(editor.getByLabelText('类型名称')).toHaveAttribute('placeholder', '请输入类型名称');
  await waitFor(() => expect(editor.getByText('请输入别名')).toBeVisible());
  expect(editor.getByLabelText('备注')).toHaveAttribute('placeholder', '请输入备注');
  fireEvent.click(editor.getByRole('button', { name: /取\s*消/ }));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

  fireEvent.click(add);
  const input = screen.getByLabelText('类型名称');
  fireEvent.change(input, { target: { value: '待核对类型' } });
  fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
  fireEvent.click(await screen.findByRole('button', { name: '继续编辑' }));
  expect(input).toHaveValue('待核对类型');
  fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
  fireEvent.click(await screen.findByRole('button', { name: '放弃修改' }));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});
it('creates with the captured registry version and never triggers a reclassification automatically', async () => {
  post.mockResolvedValue(ok(row)); mount(); fireEvent.click(await screen.findByRole('button', { name: '新增类型' }));
  fireEvent.change(screen.getByLabelText('类型名称'), { target: { value: '新增类型甲' } }); fireEvent.click(screen.getByRole('button', { name: '保存类型' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1)); expect(post.mock.calls[0][1].body).toMatchObject({ name: '新增类型甲', registry_version: 8 });
  await screen.findByText(/历史记录不会自动变更/); expect(post.mock.calls[0][0]).toMatch(/output-person-types$/);
});
it('uses server search/status and pagination and keeps load failure empty', async () => {
  mount(false); await screen.findByText('新方案名称');
  fireEvent.change(screen.getByLabelText('搜索类型或别名'), { target: { value: '方案' } });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { search: '方案', status: '', offset: 0, limit: 20 } } })));
  get.mockResolvedValue(fail(500, '列表加载失败')); fireEvent.change(screen.getByLabelText('搜索类型或别名'), { target: { value: '错误' } });
  await screen.findByText('列表加载失败'); expect(screen.queryByText('新方案名称')).not.toBeInTheDocument();
});
it('closes editor and prevents late mutation success after permission revocation', async () => {
  let resolve!: (value: unknown) => void; patch.mockImplementation(() => new Promise(next => { resolve = next; }));
  mount(); const dialog = await edit(); fireEvent.click(dialog.getByRole('button', { name: '保存类型' })); await waitFor(() => expect(patch).toHaveBeenCalled());
  get.mockResolvedValue(ok({ ...list, can_manage: false })); act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  await act(async () => resolve(ok(row))); expect(screen.queryByText(/类型已保存/)).not.toBeInTheDocument();
});
it('uses one authorized project and dates, shows exact impact and requires explicit confirmation', async () => {
  mount(); await selectProject();
  fireEvent.change(screen.getByLabelText('开始日期'), { target: { value: '2026-10-01' } }); fireEvent.keyDown(screen.getByLabelText('开始日期'), { key: 'Enter' }); fireEvent.blur(screen.getByLabelText('开始日期'));
  fireEvent.click(screen.getByRole('button', { name: '生成预览' })); await screen.findByText('合成待核对');
  expect(post.mock.calls[0][1].body).toMatchObject({ project_id: 3, date_from: '2026-10-01' });
  await waitFor(() => {
    expect(screen.getByText('受影响周报 6')).toBeVisible();
    expect(screen.getByText('冲突 1')).toBeVisible();
    expect(screen.getByText('类型未识别')).toBeVisible();
  });
  expect(screen.getByText('确认后将重新计算 6 份受影响周报，原计算结果会保留供追溯。不会修改飞书源表、人员主库或人工关联的外部人员。')).toBeInTheDocument();
  const confirm = screen.getByRole('button', { name: '确认更新' }); expect(confirm).toBeDisabled(); expect(post).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('checkbox')); post.mockResolvedValue(ok({ id: preview.id, status: 'APPLIED', updated_count: 2, conflict_count: 1, affected_report_count: 6 }));
  fireEvent.click(confirm); fireEvent.click(confirm); await screen.findByText(/已更新 2 条/);
  expect(post).toHaveBeenCalledTimes(2); expect(post.mock.calls[1][1]).toMatchObject({ params: { path: { preview_id: preview.id } }, body: { idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/) } });
});
it('reuses confirmation key on network retry and invalidates a stale preview on 409', async () => {
  mount(); await fetchPreview(); fireEvent.click(screen.getByRole('checkbox'));
  post.mockResolvedValue(fail(500, '确认网络失败')); fireEvent.click(screen.getByRole('button', { name: '确认更新' })); await screen.findByText('确认网络失败');
  const first = post.mock.calls[1][1].body; fireEvent.click(screen.getByRole('button', { name: '确认更新' })); await waitFor(() => expect(post).toHaveBeenCalledTimes(3));
  expect(post.mock.calls[2][1].body).toEqual(first); await waitFor(() => expect(screen.getByRole('button', { name: '确认更新' })).not.toHaveClass('ant-btn-loading'));
  post.mockResolvedValue(fail(409, '来源已变更')); fireEvent.click(screen.getByRole('button', { name: '确认更新' })); await screen.findByText(/来源已变更/);
  expect(screen.queryByText('合成待核对')).not.toBeInTheDocument(); expect(screen.queryByRole('button', { name: '确认更新' })).not.toBeInTheDocument();
  expect(screen.getByRole('combobox', { name: '选择项目' }).closest('.ant-select')).toHaveTextContent('SYNTH-3 · 合成项目');
});
it('does not confirm expired previews', async () => {
  post.mockResolvedValue(ok({ ...preview, expires_at: '2020-01-01T00:00:00Z' })); mount(); await fetchPreview(); fireEvent.click(screen.getByRole('checkbox'));
  expect(screen.getByRole('button', { name: '确认更新' })).toBeDisabled(); await waitFor(() => expect(screen.getByText(/预览已过期/)).toBeVisible());
});
it('clears preview details on 403 without exposing them after permission events', async () => {
  mount(); await fetchPreview(); fireEvent.click(screen.getByRole('checkbox')); post.mockResolvedValue(fail(403, '权限已收回')); get.mockResolvedValue(fail(403, '权限已收回'));
  fireEvent.click(screen.getByRole('button', { name: '确认更新' })); await screen.findByText('当前无权访问或记录不存在，已清除页面资料。');
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument(); expect(screen.queryByText('合成待核对')).not.toBeInTheDocument();
});
it('requests status and the next server page explicitly', async () => {
  get.mockResolvedValue(ok({ ...list, total: 41 })); mount(false); await screen.findByText('新方案名称');
  fireEvent.mouseDown(screen.getByLabelText('类型状态')); fireEvent.click(await screen.findByText('停用', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { search: '', status: 'disabled', offset: 0, limit: 20 } } })));
  fireEvent.click(await screen.findByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { search: '', status: 'disabled', offset: 20, limit: 20 } } })));
});
it('ignores late preview responses after a permission event', async () => {
  let resolve!: (value: unknown) => void; post.mockImplementation(() => new Promise(next => { resolve = next; }));
  mount(); await selectProject(); fireEvent.click(screen.getByRole('button', { name: '生成预览' })); await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  get.mockResolvedValue(ok({ ...list, can_manage: false })); act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  await act(async () => resolve(ok(preview))); expect(screen.queryByText('合成待核对')).not.toBeInTheDocument();
});
it('clears the editor on a 401 mutation result', async () => {
  patch.mockResolvedValue(fail(401, '登录失效')); mount(); const dialog = await edit(); fireEvent.click(dialog.getByRole('button', { name: '保存类型' }));
  await screen.findByText('登录已失效，请重新登录。完成登录后再打开此页面。'); expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});
it('closes an editor immediately when its explicit capability prop is revoked', async () => {
  const view = mount(); await edit(); view.rerender(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><OutputPersonTypeSettings allowManage={false} /></ConfigProvider></AppProviders>);
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument(); expect(screen.queryByRole('button', { name: '新增类型' })).not.toBeInTheDocument();
});
it('shows only duplicate-name reason without stale-version guidance on 409 name conflict', async () => {
  post.mockResolvedValue(fail(409, '名称或别名已被其他类型使用；历史别名不可转移'));
  mount();
  fireEvent.click(await screen.findByRole('button', { name: '新增类型' }));
  fireEvent.change(screen.getByLabelText('类型名称'), { target: { value: '兼职' } });
  fireEvent.click(screen.getByRole('button', { name: '保存类型' }));
  expect(await screen.findByText('名称或别名已被其他类型使用；历史别名不可转移')).toBeInTheDocument();
  expect(screen.queryByText('类型已更新。请记录修改，关闭窗口并刷新后重试。')).not.toBeInTheDocument();
});
it('maps empty and unauthenticated system updated_by_name to 系统预置 while preserving real names and minute timestamps', async () => {
  get.mockResolvedValue(ok({
    ...list,
    total: 3,
    items: [
      { ...row, id: 1, code: 'SEED_EMPTY', name: '空更新人', updated_by_name: '', updated_at: '2026-11-04T01:05:00Z' },
      { ...row, id: 2, code: 'SEED_SYS', name: '未认证种子', updated_by_name: '系统/未认证', updated_at: '2026-11-04T02:10:00Z' },
      { ...row, id: 3, code: 'REAL_USER', name: '真人修改', updated_by_name: '合成管理员', updated_at: '2026-11-04T03:15:00Z' },
    ],
  }));
  mount(false);
  expect(await screen.findByText('空更新人')).toBeInTheDocument();
  expect(screen.getAllByText('系统预置')).toHaveLength(2);
  expect(screen.queryByText('系统/未认证')).not.toBeInTheDocument();
  expect(screen.getByText('合成管理员')).toBeInTheDocument();
  expect(screen.getAllByText(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/)).toHaveLength(3);
});
