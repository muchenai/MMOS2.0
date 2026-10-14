import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { outputNoticeFixture } from '../../test/outputFixtures';
import { OutputNotices } from './OutputNotices';
const { notices, readNotice } = vi.hoisted(() => ({ notices: vi.fn(), readNotice: vi.fn() }));
vi.mock('../output/api', () => ({ outputApi: { notices, readNotice } }));
it('shows safe terminal notice fields and persists recipient read state, retaining ordinary mark failure', async () => {
  const notice = outputNoticeFixture;
  notices.mockResolvedValue({ count: 1, unread_count: 1, items: [notice] });
  readNotice.mockRejectedValueOnce(Error('offline')).mockImplementationOnce(async () => { notices.mockResolvedValue({ count: 1, unread_count: 0, items: [{ ...notice, read_at: '2026-10-14T11:00:00+08:00' }] }); });
  render(<OutputNotices navigate={vi.fn()} />);
  await screen.findByText('部分完成'); fireEvent.click(screen.getByRole('button', { name: '标记已读' })); await screen.findByText('标记已读未完成，请重试。');
  fireEvent.click(screen.getByRole('button', { name: '标记已读' })); await waitFor(() => expect(screen.queryByRole('button', { name: '标记已读' })).not.toBeInTheDocument());
  expect(await screen.findByText('已读')).toBeInTheDocument(); expect(screen.queryByText('试标成本')).not.toBeInTheDocument();
});

it('keeps reviewer-only notices readable without inaccessible task-detail navigation', async () => {
  notices.mockResolvedValue({ count: 1, unread_count: 1, items: [outputNoticeFixture] });
  render(<OutputNotices navigate={vi.fn()} />);
  await screen.findByText('部分完成');
  expect(screen.queryByRole('button', { name: '查看任务' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '标记已读' })).toBeInTheDocument();
});

it('offers task details when the current functional output read capability is available', async () => {
  notices.mockResolvedValue({ count: 1, unread_count: 1, items: [outputNoticeFixture] });
  const navigate = vi.fn(); render(<OutputNotices navigate={navigate} canViewTasks />);
  fireEvent.click(await screen.findByRole('button', { name: '查看任务' }));
  expect(navigate).toHaveBeenCalledWith('/outputs/jobs/3');
});

it('hides a task outside row scope despite global view access and permits mark-read', async () => {
  const notice = { ...outputNoticeFixture, can_view_task: false };
  notices.mockResolvedValue({ count: 1, unread_count: 1, items: [notice] });
  readNotice.mockImplementationOnce(async () => {
    notices.mockResolvedValue({ count: 1, unread_count: 0, items: [{ ...notice, read_at: '2026-10-14T11:00:00+08:00' }] });
  });
  render(<OutputNotices navigate={vi.fn()} canViewTasks />);
  await screen.findByText('部分完成');
  expect(screen.queryByRole('button', { name: '查看任务' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '标记已读' }));
  expect(await screen.findByText('已读')).toBeInTheDocument();
});
