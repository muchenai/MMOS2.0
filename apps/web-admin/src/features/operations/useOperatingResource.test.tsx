import { act, renderHook, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { ApiError } from '../projects/api';
import { useOperatingResource } from './useOperatingResource';

it('allows a new authorized query after denying another scope without showing old data', async () => {
  const denied = vi.fn().mockRejectedValue(new ApiError(403, '无权读取项目甲'));
  const allowed = vi.fn().mockResolvedValue('项目乙');
  const { result, rerender } = renderHook(({ loader, query }) => useOperatingResource<string>(loader, query), { initialProps: { loader: denied, query: 'A' } });
  await waitFor(() => expect(result.current.error).toBeInstanceOf(ApiError));
  rerender({ loader: allowed, query: 'B' });
  expect(result.current.data).toBeUndefined();
  await waitFor(() => expect(result.current.data).toBe('项目乙'));
  expect(allowed).toHaveBeenCalledOnce();
});

it('keeps successful data on transient errors and clears it on revoked access', async () => {
  const loader = vi.fn().mockResolvedValueOnce('成功结果').mockRejectedValueOnce(new Error('网络中断')).mockRejectedValueOnce(new ApiError(403, '已撤权'));
  const { result } = renderHook(() => useOperatingResource<string>(loader, 'A'));
  await waitFor(() => expect(result.current.data).toBe('成功结果'));
  act(() => result.current.reload());
  await waitFor(() => expect(result.current.error?.message).toBe('网络中断'));
  expect(result.current.data).toBe('成功结果');
  act(() => result.current.reload());
  await waitFor(() => expect(result.current.error?.message).toBe('已撤权'));
  expect(result.current.data).toBeUndefined();
});
