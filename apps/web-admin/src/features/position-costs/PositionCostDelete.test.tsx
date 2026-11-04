import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { PositionCostDelete } from './PositionCostDelete';
const { preview, apply, list } = vi.hoisted(() => ({ preview: vi.fn(), apply: vi.fn(), list: vi.fn() }));
vi.mock('./api', () => ({ positionCostApi: { preview, apply, list } }));
it('keeps the idempotency key for an uncertain retry and does not call a saved pending change complete', async () => {
  preview.mockResolvedValue({ commands: [], digest: 'digest', groups: [{ position_id: 1, before: [], after: [], intervals: [], error: null }] });
  apply.mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce({ groups: [{ position_id: 1, status: 'APPLIED', recalculation_status: 'PENDING' }] });
  const saved = vi.fn();
  render(<AppProviders><PositionCostDelete command={{ position_id: 1, month: '2026-10', operation: 'DELETE', expected_version: 2 }} onClose={vi.fn()} onSaved={saved} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '预览影响' }));
  await waitFor(() => expect(screen.getByText('确认删除').closest('button')!).toBeEnabled());
  fireEvent.click(screen.getByText('确认删除').closest('button')!);
  await waitFor(() => expect(apply).toHaveBeenCalledTimes(1));
  expect(await screen.findByText('network')).toBeInTheDocument();
  fireEvent.click(screen.getByText('确认删除').closest('button')!);
  await waitFor(() => expect(saved).toHaveBeenCalledTimes(1));
  expect(screen.getByText(/等待重算/)).toBeInTheDocument();
  expect(apply.mock.calls[0][0].idempotency_key).toEqual(apply.mock.calls[1][0].idempotency_key);
});


it('requires a fresh preview after a 409 conflict', async () => {
  const { ApiError } = await import('../projects/api');
  preview.mockReset().mockResolvedValue({ commands: [], digest: 'old', groups: [{ position_id: 1, before: [], after: [], intervals: [], error: null }] });
  apply.mockReset().mockRejectedValue(new ApiError(409, 'stale'));
  render(<AppProviders><PositionCostDelete command={{ position_id: 1, month: '2026-10', operation: 'DELETE', expected_version: 2 }} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '预览影响' }));
  await waitFor(() => expect(screen.getByText('确认删除').closest('button')!).toBeEnabled());
  fireEvent.click(screen.getByText('确认删除').closest('button')!);
  expect(await screen.findByText('数据已变更，请重新预览。')).toBeInTheDocument();
  expect(screen.getByText('确认删除').closest('button')!).toBeDisabled();
});


it('refreshes the explicit version after conflict before re-previewing deletion', async () => {
  const { ApiError } = await import('../projects/api');
  vi.clearAllMocks();
  preview.mockResolvedValue({ commands: [], digest: 'digest', groups: [{ position_id: 1, before: [], after: [], intervals: [], error: null }] });
  apply.mockReset().mockRejectedValueOnce(new ApiError(409, 'stale')).mockResolvedValueOnce({ groups: [{ position_id: 1, status: 'APPLIED', recalculation_status: 'PENDING' }] });
  list.mockResolvedValue({ items: [{ position_id: 1, effective_month: '2026-10', version: 4, is_carried: false }], total: 1, offset: 0, limit: 100, mode: 'history', month: '2026-10' });
  render(<AppProviders><PositionCostDelete command={{ position_id: 1, month: '2026-10', operation: 'DELETE', expected_version: 2 }} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByText('预览影响')); await waitFor(() => expect(screen.getByText('确认删除').closest('button')).toBeEnabled());
  fireEvent.click(screen.getByText('确认删除')); await screen.findByText('数据已变更，请重新预览。');
  fireEvent.click(screen.getByText('预览影响')); await waitFor(() => expect(preview).toHaveBeenCalledTimes(2));
  expect(preview.mock.calls[1][0].commands[0]).toMatchObject({ operation: 'DELETE', expected_version: 4 });
  await waitFor(() => expect(screen.getByText('确认删除').closest('button')).toBeEnabled());
  fireEvent.click(screen.getByText('确认删除'));
  await waitFor(() => expect(apply).toHaveBeenCalledTimes(2));
  expect(apply.mock.calls[1][0].commands[0]).toMatchObject({ operation: 'DELETE', expected_version: 4 });
});

it('does not delete a carried or removed row after conflict', async () => {
  const { ApiError } = await import('../projects/api');
  vi.clearAllMocks();
  preview.mockResolvedValue({ commands: [], digest: 'digest', groups: [{ position_id: 1, before: [], after: [], intervals: [], error: null }] });
  apply.mockReset().mockRejectedValueOnce(new ApiError(409, 'stale'));
  list.mockResolvedValue({ items: [{ position_id: 1, effective_month: '2026-09', version: 5, is_carried: true }], total: 1, offset: 0, limit: 100, mode: 'history', month: '2026-10' });
  render(<AppProviders><PositionCostDelete command={{ position_id: 1, month: '2026-10', operation: 'DELETE', expected_version: 2 }} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByText('预览影响')); await waitFor(() => expect(screen.getByText('确认删除').closest('button')).toBeEnabled());
  fireEvent.click(screen.getByText('确认删除')); await screen.findByText('数据已变更，请重新预览。');
  fireEvent.click(screen.getByText('预览影响'));
  expect(await screen.findByText('选中月份的已存版本不存在，请关闭并刷新列表。')).toBeInTheDocument();
  expect(preview).toHaveBeenCalledTimes(1);
});
