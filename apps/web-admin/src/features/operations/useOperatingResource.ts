import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

// Keep last success for transient failures; immediately revoke it on an authority failure.
export function isOperatingAuthorityError(error: unknown): error is ApiError {
  return error instanceof ApiError && [401, 403, 404].includes(error.status);
}

export function useOperatingResource<T>(loader: (signal: AbortSignal) => Promise<T>, queryKey = '', enabled = true, pollInterval = 15000) {
  const stateKey = enabled ? queryKey : null;
  const [state, setState] = useState<{ key: string | null; data?: T; error?: Error; loading: boolean }>({ key: stateKey, loading: enabled });
  const [revision, setRevision] = useState(0);
  const generation = useRef(0);
  const denied = useRef(false);
  const active = useRef<AbortController | undefined>(undefined);
  const lastQuery = useRef(stateKey);
  if (state.key !== stateKey) setState({ key: stateKey, loading: enabled });
  const reload = useCallback(() => {
    if (!enabled) return;
    denied.current = false;
    setState(previous => ({ ...previous, error: undefined }));
    setRevision(v => v + 1);
  }, [enabled]);
  const revoke = useCallback((error: Error) => {
    denied.current = true;
    active.current?.abort();
    active.current = undefined;
    generation.current++;
    setState({ key: stateKey, loading: false, error });
  }, [stateKey]);
  useEffect(() => {
    if (!enabled) return;
    const clear = (event: Event) => {
      // A rejected read notifies other views, but must not retry itself indefinitely.
      const fromDeniedRead = event instanceof CustomEvent && (event.detail as { reason?: string } | null)?.reason === 'access-denied';
      if (fromDeniedRead && denied.current) return;
      active.current?.abort();
      active.current = undefined;
      generation.current++;
      setState({ key: queryKey, loading: true });
      reload();
    };
    const focus = () => { if (!document.hidden && !denied.current && !active.current) setRevision(v => v + 1); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    window.addEventListener('focus', focus);
    const timer = window.setInterval(focus, pollInterval);
    return () => { window.clearInterval(timer); window.removeEventListener('focus', focus); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); };
  }, [reload, queryKey, enabled, pollInterval]);
  useEffect(() => {
    const controller = new AbortController(); const token = ++generation.current;
    if (lastQuery.current !== stateKey) { denied.current = false; lastQuery.current = stateKey; }
    if (!enabled || denied.current) return;
    active.current = controller;
    void loader(controller.signal).then(data => {
      if (!controller.signal.aborted && token === generation.current) {
        active.current = undefined;
        setState({ key: queryKey, data, loading: false });
      }
    }, (cause: unknown) => {
      if (controller.signal.aborted || token !== generation.current) return;
      active.current = undefined;
      const error = cause instanceof Error ? cause : new Error('读取失败');
      const revoked = isOperatingAuthorityError(error);
      denied.current = revoked;
      setState(previous => ({ key: queryKey, data: revoked || previous.key !== queryKey ? undefined : previous.data, loading: false, error }));
    });
    return () => { controller.abort(); if (active.current === controller) active.current = undefined; };
  }, [loader, revision, queryKey, stateKey, enabled]);
  return { ...(state.key === stateKey ? state : { loading: enabled, data: undefined, error: undefined }), reload, revoke };
}
