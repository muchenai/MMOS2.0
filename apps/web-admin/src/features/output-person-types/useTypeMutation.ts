import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

/** Lock includes asynchronous validation; a permission event invalidates every continuation. */
export function useTypeMutation(onDenied: (error: Error) => void, onConflict?: () => void) {
  const active = useRef(true), lock = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Error>();
  useEffect(() => {
    active.current = true;
    const revoke = () => { active.current = false; };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    return () => { active.current = false; window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke); };
  }, []);
  const run = useCallback(async <T,>(work: (isActive: () => boolean) => Promise<T>, success: (value: T) => void) => {
    if (!active.current || lock.current) return;
    lock.current = true; setPending(true); setError(undefined);
    try {
      const value = await work(() => active.current);
      if (active.current) success(value);
    } catch (cause) {
      if (!active.current || (cause && typeof cause === 'object' && 'errorFields' in cause)) return;
      const failure = cause instanceof Error ? cause : new Error('请求未完成，请重试');
      if (failure instanceof ApiError && [401, 403, 404].includes(failure.status)) {
        active.current = false; onDenied(failure);
      } else {
        setError(failure);
        if (failure instanceof ApiError && failure.status === 409) onConflict?.();
      }
    } finally { lock.current = false; if (active.current) setPending(false); }
  }, [onDenied, onConflict]);
  return { pending, error, run };
}
