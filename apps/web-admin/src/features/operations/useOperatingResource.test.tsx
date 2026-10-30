import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ApiError, result as apiResult } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useOperatingResource } from './useOperatingResource';

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

it('lets a slow request finish across polling ticks and focus bursts, then resumes polling', async () => {
  vi.useFakeTimers();
  const pending = deferred<string>();
  const loader = vi.fn<(signal: AbortSignal) => Promise<string>>().mockReturnValueOnce(pending.promise).mockResolvedValue('刷新结果');
  const { result } = renderHook(() => useOperatingResource(loader, 'A'));
  const signal = loader.mock.calls[0][0];
  await act(async () => { await vi.advanceTimersByTimeAsync(45000); });
  act(() => { window.dispatchEvent(new Event('focus')); window.dispatchEvent(new Event('focus')); });
  expect(signal.aborted).toBe(false);
  expect(loader).toHaveBeenCalledOnce();
  await act(async () => { pending.resolve('慢请求结果'); });
  expect(result.current.data).toBe('慢请求结果');
  await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
  expect(result.current.data).toBe('刷新结果');
  expect(loader).toHaveBeenCalledTimes(2);
});

it('skips hidden polling and reloads once when focus returns', async () => {
  vi.useFakeTimers();
  const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  const loader = vi.fn().mockResolvedValueOnce('原结果').mockResolvedValue('回到页面后的结果');
  const { result } = renderHook(() => useOperatingResource(loader, 'A'));
  await act(async () => {});
  hidden.mockReturnValue(true);
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); window.dispatchEvent(new Event('focus')); });
  expect(loader).toHaveBeenCalledOnce();
  expect(result.current.data).toBe('原结果');
  hidden.mockReturnValue(false);
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  expect(result.current.data).toBe('回到页面后的结果');
  expect(loader).toHaveBeenCalledTimes(2);
});

it('aborts a replaced query and ignores its late response', async () => {
  const old = deferred<string>();
  const next = deferred<string>();
  const first = vi.fn<(signal: AbortSignal) => Promise<string>>().mockReturnValue(old.promise);
  const second = vi.fn<(signal: AbortSignal) => Promise<string>>().mockReturnValue(next.promise);
  const { result, rerender } = renderHook(({ loader, query }) => useOperatingResource(loader, query), { initialProps: { loader: first, query: 'A' } });
  rerender({ loader: second, query: 'B' });
  expect(first.mock.calls[0][0].aborted).toBe(true);
  await act(async () => { old.resolve('已过期的项目甲'); });
  expect(result.current.data).toBeUndefined();
  await act(async () => { next.resolve('项目乙'); });
  expect(result.current.data).toBe('项目乙');
});

it('does not resurrect a cached scope while returning from another pending query', async () => {
  const pending = deferred<string>();
  const loader = vi.fn<(signal: AbortSignal) => Promise<string>>().mockResolvedValueOnce('旧项目甲').mockReturnValue(pending.promise);
  const { result, rerender } = renderHook(({ query }) => useOperatingResource(loader, query), { initialProps: { query: 'A' } });
  await waitFor(() => expect(result.current.data).toBe('旧项目甲'));
  rerender({ query: 'B' });
  expect(result.current.data).toBeUndefined();
  rerender({ query: 'A' });
  expect(result.current.data).toBeUndefined();
});

it('invalidates permissions immediately and ignores an old successful response', async () => {
  const stale = deferred<string>();
  const loader = vi.fn<(signal: AbortSignal) => Promise<string>>().mockResolvedValueOnce('旧权限结果').mockReturnValueOnce(stale.promise).mockRejectedValue(new ApiError(403, '权限已撤销'));
  const { result } = renderHook(() => useOperatingResource(loader, 'A'));
  await waitFor(() => expect(result.current.data).toBe('旧权限结果'));
  act(() => result.current.reload());
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(loader.mock.calls[1][0].aborted).toBe(true);
  expect(result.current.data).toBeUndefined();
  await act(async () => { stale.resolve('过期成功响应'); });
  expect(result.current.data).toBeUndefined();
  expect(result.current.error?.message).toBe('权限已撤销');
});

it.each([401, 403, 404])('stops automatic requests after %i and allows an explicit retry', async status => {
  vi.useFakeTimers();
  const loader = vi.fn().mockResolvedValueOnce('原结果').mockRejectedValueOnce(new ApiError(status, '不可访问')).mockResolvedValue('重新授权结果');
  const { result } = renderHook(() => useOperatingResource(loader, 'A'));
  await act(async () => {});
  await act(async () => { result.current.reload(); });
  expect(result.current.data).toBeUndefined();
  expect(result.current.error?.message).toBe('不可访问');
  await act(async () => { await vi.advanceTimersByTimeAsync(45000); window.dispatchEvent(new Event('focus')); });
  expect(loader).toHaveBeenCalledTimes(2);
  await act(async () => { result.current.reload(); });
  expect(result.current.data).toBe('重新授权结果');
});

it('does not retry a denied request in response to its own API notification, but revalidates explicit permission changes', async () => {
  vi.useFakeTimers();
  let allowed = false;
  const loader = vi.fn(() => apiResult(Promise.resolve(allowed
    ? { response: new Response(), data: '恢复权限后的结果' }
    : { response: new Response(null, { status: 403 }), error: { detail: '已撤权' } })));
  const { result } = renderHook(() => useOperatingResource(loader, 'A'));
  await act(async () => {});
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  expect(loader).toHaveBeenCalledOnce();
  expect(result.current.error?.message).toBe('已撤权');
  expect(result.current.data).toBeUndefined();
  allowed = true;
  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(result.current.data).toBe('恢复权限后的结果');
  expect(loader).toHaveBeenCalledTimes(2);
});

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
