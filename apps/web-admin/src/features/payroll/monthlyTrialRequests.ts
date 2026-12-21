import { useCallback, useRef } from 'react';
import { createUuid } from '../../shared/api/idempotencyKey';
import { ApiError } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';

export type OnPayrollDenied = (error: Error) => void;

export function usePayrollRead<T>(loader: (signal: AbortSignal) => Promise<T>, onDenied: OnPayrollDenied) {
  return useResource(useCallback(async (signal: AbortSignal) => {
    try {
      return await loader(signal);
    } catch (error) {
      if (!signal.aborted && error instanceof ApiError && [401, 403].includes(error.status)) onDenied(error);
      throw error;
    }
  }, [loader, onDenied]));
}

export function usePayrollAction(onDenied: OnPayrollDenied) {
  const mutation = useMutation(onDenied);
  const key = useRef<string | null>(null);
  const reset = () => {
    key.current = null;
    mutation.reset();
  };
  // 原样重试复用请求键。经办人修改表单或服务端接受这次操作后，下一次提交使用新键。
  const run = <T,>(request: (key: string) => Promise<T>, onSuccess: (data: T) => void) =>
    mutation.run(() => request(key.current ??= createUuid()), data => {
      key.current = null;
      onSuccess(data);
    });
  return { pending: mutation.pending, error: mutation.error, reset, run };
}

export function usePayrollCommand(onDenied: OnPayrollDenied) {
  const mutation = useMutation(onDenied);
  const last = useRef<{ signature: string; key: string } | undefined>(undefined);
  const send = <T,>(signature: string, fn: (key: string) => Promise<T>, success: (out: T) => void) => {
    if (last.current?.signature !== signature) last.current = { signature, key: createUuid() };
    const key = last.current.key;
    return mutation.run(() => fn(key), data => { last.current = undefined; success(data); });
  };
  return { ...mutation, send };
}
