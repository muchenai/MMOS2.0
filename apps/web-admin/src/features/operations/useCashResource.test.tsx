import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useCashResource } from './useCashResource';

afterEach(() => vi.useRealTimers());

it('finishes a slow cash read across polling and focus, while journal changes explicitly replace it', async () => {
  vi.useFakeTimers();
  let finish!: (value: string) => void;
  const loader = vi.fn<(signal: AbortSignal) => Promise<string>>().mockReturnValueOnce(new Promise(resolve => { finish = resolve; })).mockResolvedValue('变更后的账目');
  const { result } = renderHook(() => useCashResource(loader, 'A'));
  const signal = loader.mock.calls[0][0];
  await act(async () => { await vi.advanceTimersByTimeAsync(60000); window.dispatchEvent(new Event('focus')); });
  expect(signal.aborted).toBe(false);
  expect(loader).toHaveBeenCalledOnce();
  await act(async () => { window.dispatchEvent(new Event('cash-journal:changed')); });
  expect(signal.aborted).toBe(true);
  expect(result.current.data).toBe('变更后的账目');
  await act(async () => { finish('过期账目'); });
  expect(result.current.data).toBe('变更后的账目');
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); });
  expect(loader).toHaveBeenCalledTimes(3);
});

it('clears cash data immediately on permission changes and stops denied automatic refreshes', async () => {
  vi.useFakeTimers();
  const loader = vi.fn().mockResolvedValueOnce('敏感财务结果').mockRejectedValueOnce(new ApiError(403, '已撤权')).mockResolvedValue('恢复后的结果');
  const { result } = renderHook(() => useCashResource(loader, 'A'));
  await act(async () => {});
  expect(result.current.data).toBe('敏感财务结果');
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(result.current.data).toBeUndefined();
  await act(async () => {});
  expect(result.current.error?.message).toBe('已撤权');
  await act(async () => { await vi.advanceTimersByTimeAsync(60000); window.dispatchEvent(new Event('focus')); });
  expect(loader).toHaveBeenCalledTimes(2);
  await act(async () => { result.current.reload(); });
  expect(result.current.data).toBe('恢复后的结果');
});

it('keeps cash data for a transient error but clears it when a mutation denies access', async () => {
  const loader = vi.fn().mockResolvedValueOnce('原账目').mockRejectedValue(new Error('网络中断'));
  const { result } = renderHook(() => useCashResource(loader, 'A'));
  await waitFor(() => expect(result.current.data).toBe('原账目'));
  act(() => result.current.reload());
  await waitFor(() => expect(result.current.error?.message).toBe('网络中断'));
  expect(result.current.data).toBe('原账目');
  act(() => result.current.deny(new ApiError(403, '已撤权')));
  expect(result.current.data).toBeUndefined();
});
