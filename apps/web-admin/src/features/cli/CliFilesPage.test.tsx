import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { CliFilesPage } from './CliFilesPage';
import { scopeLabels } from './presentation';

const api = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: api }));
const row = { file_id: 42, project_id: 7, original_name: '验收截图.png', size: 1024,
  purpose: 'EVIDENCE', content_type: 'image/png', status: 'CANDIDATE', ready_at: '2026-11-10T10:00:00Z', confirmed_at: null, error_code: '' };
const result = (data: unknown) => ({ data, response: { ok: true } });
beforeEach(() => { vi.resetAllMocks(); api.GET.mockResolvedValue(result({ items: [row] })); });
it('blocks actions while the initial Session list is loading', () => {
  api.GET.mockReturnValue(new Promise(() => {}));
  render(<CliFilesPage />);
  expect(screen.getByRole('button', { name: /刷\s*新/ })).toBeDisabled();
  expect(api.POST).not.toHaveBeenCalled();
});
it('labels the upload capability in Chinese', () => {
  expect(scopeLabels['file:write']).toBe('上传项目受控文件');
});
it('loads only the Session-owned list and requires confirmation which can be cancelled', async () => {
  render(<CliFilesPage />);
  expect(await screen.findByText('验收截图.png')).toBeInTheDocument();
  expect(screen.getByText(/验收依据截图/)).toBeInTheDocument();
  expect(api.GET).toHaveBeenCalledWith('/api/v1/integrations/cli-files', expect.anything());
  fireEvent.click(screen.getByRole('button', { name: '清理 验收截图.png' }));
  expect(screen.getByRole('dialog')).toHaveTextContent('验收截图.png');
  fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
  expect(api.POST).not.toHaveBeenCalled();
});
it('uses the backend status after explicit confirmation and refreshes', async () => {
  api.POST.mockResolvedValue(result({ file_id: 42, status: 'REQUESTED' }));
  api.GET.mockResolvedValueOnce(result({ items: [row] })).mockResolvedValue(result({ items: [{ ...row, status: 'DELETED' }] }));
  render(<CliFilesPage />);
  fireEvent.click(await screen.findByRole('button', { name: '清理 验收截图.png' }));
  fireEvent.click(screen.getByRole('button', { name: '确认删除' }));
  expect(await screen.findByText('已请求删除')).toBeInTheDocument();
  expect(screen.queryByText('已删除')).not.toBeInTheDocument();
  expect(api.POST).toHaveBeenCalledWith('/api/v1/integrations/cli-files/{file_id}/confirm', { params: { path: { file_id: 42 } } });
  fireEvent.click(screen.getByRole('button', { name: /刷\s*新/ }));
  expect(await screen.findByText('已删除')).toBeInTheDocument();
});
it('shows confirmation and worker failures without claiming deletion', async () => {
  api.POST.mockResolvedValue({ response: { ok: false }, error: { error: { code: 'FORBIDDEN' } } });
  render(<CliFilesPage />);
  fireEvent.click(await screen.findByRole('button', { name: '清理 验收截图.png' }));
  fireEvent.click(screen.getByRole('button', { name: '确认删除' }));
  expect(await screen.findByText(/确认失败：当前无权执行此操作/)).toBeInTheDocument();
  expect(screen.queryByText(/FORBIDDEN|REQUEST_FAILED/)).not.toBeInTheDocument();
  expect(screen.queryByText('已删除')).not.toBeInTheDocument();
});
it('renders a failed worker result and disables further confirmation', async () => {
  api.GET.mockResolvedValue(result({ items: [{ ...row, status: 'DELETE_FAILED', error_code: 'STORAGE_DELETE_FAILED' }] }));
  render(<CliFilesPage />);
  expect(await screen.findByText('删除失败')).toBeInTheDocument();
  expect(screen.getByText('存储删除失败，请稍后刷新核实后台重试结果。')).toBeInTheDocument();
  expect(screen.getByText('STORAGE_DELETE_FAILED')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '清理 验收截图.png' })).toBeDisabled();
});
it('shows loading and a recoverable load failure', async () => {
  api.GET.mockRejectedValue(new Error('offline'));
  render(<CliFilesPage />);
  expect(await screen.findByText('无法读取本人 CLI 文件，请重试。')).toBeInTheDocument();
  api.GET.mockResolvedValue(result({ items: [] }));
  fireEvent.click(screen.getByRole('button', { name: /刷\s*新/ }));
  await waitFor(() => expect(screen.getByText('暂无可清理的本人 CLI 文件。')).toBeInTheDocument());
});
