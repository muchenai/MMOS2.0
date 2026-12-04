import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { outputJobFixture } from '../../test/outputFixtures';
import { OutputSyncForm } from './OutputSyncForm';
import { ApiError, type Schema } from '../projects/api';
const { sync } = vi.hoisted(() => ({ sync: vi.fn() }));
vi.mock('./api', async original => ({ ...await original<object>(), outputApi: { sync } }));
const project: Schema['OutputProjectDetail'] = { project_id: 12, project_code: 'P12', project_name: '测试产出', can_view_output: true, can_sync: true, can_bypass_backfill: false, source_status: 'CONFIGURED', source_version: 2, logical_source_id: 'source1', today: '2026-10-14', recent_date_from: '2026-09-30', active_job: null };
beforeEach(() => { vi.clearAllMocks(); });
function show() { const accepted = vi.fn(); render(<AppProviders><OutputSyncForm project={project} onAccepted={accepted} onDenied={vi.fn()} onRefresh={vi.fn()} /></AppProviders>); return accepted; }
it('uses server Shanghai recent window and explains old date review', () => { show(); expect(screen.getByLabelText('开始日期')).toHaveValue('2026-09-30'); fireEvent.change(screen.getByLabelText('开始日期'), { target: { value: '2026-09-29' } }); expect(screen.getByText(/需要 PMO 审核/)).toBeInTheDocument(); });
it('rejects reversed and future dates before submission', async () => { show(); fireEvent.change(screen.getByLabelText('结束日期'), { target: { value: '2026-10-15' } }); fireEvent.click(screen.getByRole('button', { name: '开始同步' })); await screen.findByText('不能选择未来日期'); expect(sync).not.toHaveBeenCalled(); fireEvent.change(screen.getByLabelText('结束日期'), { target: { value: '2026-09-29' } }); fireEvent.click(screen.getByRole('button', { name: '开始同步' })); await screen.findByText('结束日期不能早于开始日期'); });
it('retains inputs and UUID intent after ordinary failure, uses LAN safe randomness and locks duplicate requests', async () => { vi.spyOn(crypto, 'randomUUID').mockImplementation(() => { throw Error('secure context unavailable'); }); let reject!: (reason: Error) => void; sync.mockImplementationOnce(() => new Promise((_, no) => { reject = no; })).mockResolvedValue({ ...outputJobFixture, status: 'QUEUED' }); const accepted = show(); const button = screen.getByRole('button', { name: '开始同步' }); fireEvent.click(button); fireEvent.click(button); await waitFor(() => expect(sync).toHaveBeenCalledTimes(1)); expect(screen.getByLabelText('开始日期')).toBeDisabled(); reject(Error('网络不可用')); await screen.findByText(/同步未完成/); expect(screen.getByLabelText('开始日期')).toHaveValue('2026-09-30'); fireEvent.click(screen.getByRole('button', { name: '开始同步' })); await waitFor(() => expect(accepted).toHaveBeenCalledTimes(1)); const first = sync.mock.calls[0][1]; expect(first.idempotency_key).toMatch(/^[0-9a-f]{32}$/); expect(sync.mock.calls[1][1]).toEqual(first); });

it('ignores an accepted response after permissions are revoked', async () => {
  let resolve!: (value: unknown) => void;
  sync.mockImplementation(() => new Promise(yes => { resolve = yes; }));
  const accepted = show();
  fireEvent.click(screen.getByRole('button', { name: '开始同步' }));
  await waitFor(() => expect(sync).toHaveBeenCalled());
  window.dispatchEvent(new Event('erp:permissions-changed'));
  resolve({ ...outputJobFixture, status: 'QUEUED' });
  await waitFor(() => expect(screen.getByLabelText('开始日期')).not.toBeDisabled());
  expect(accepted).not.toHaveBeenCalled();
});
it('regenerates intent when a failed request is changed', async () => {
  sync.mockRejectedValue(Error('offline')); show();
  fireEvent.click(screen.getByRole('button', { name: '开始同步' }));
  await screen.findByText(/同步未完成/);
  fireEvent.change(screen.getByLabelText('同步说明'), { target: { value: '第二次意图' } });
  fireEvent.click(screen.getByRole('button', { name: '开始同步' }));
  await waitFor(() => expect(sync).toHaveBeenCalledTimes(2));
  expect(sync.mock.calls[0][1].idempotency_key).not.toEqual(sync.mock.calls[1][1].idempotency_key);
});
it('surfaces server business error messages and shows refresh action on 409', async () => {
  const refresh = vi.fn();
  sync.mockRejectedValueOnce(new ApiError(409, '产出配置已更新，请刷新重试'))
    .mockRejectedValueOnce(new ApiError(422, '同步开始日期不能早于映射配置生效日期'));
  render(<AppProviders><OutputSyncForm project={project} onAccepted={vi.fn()} onDenied={vi.fn()} onRefresh={refresh} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '开始同步' }));
  await screen.findByText('产出配置已更新，请刷新重试');
  fireEvent.click(screen.getByRole('button', { name: '刷新状态' }));
  expect(refresh).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: '开始同步' }));
  await screen.findByText('同步开始日期不能早于映射配置生效日期');
  expect(screen.queryByRole('button', { name: '刷新状态' })).not.toBeInTheDocument();
});
