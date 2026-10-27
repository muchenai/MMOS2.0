import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

// Keep last success for transient failures; immediately revoke it on an authority failure.
export function useOperatingResource<T>(loader: (signal: AbortSignal) => Promise<T>, queryKey = '') {
  const [state, setState] = useState<{ key: string; data?: T; error?: Error; loading: boolean }>({ key: '', loading: true });
  const [revision, setRevision] = useState(0);
  const generation = useRef(0);
  const denied = useRef(false);
  const lastQuery = useRef(queryKey);
  const reload = useCallback(() => { denied.current = false; setRevision(v => v + 1); }, []);
  useEffect(() => {
    const clear = () => { denied.current = false; generation.current++; setState({ key: '', loading: true }); reload(); };
    const focus = () => { if (!document.hidden && !denied.current) reload(); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    window.addEventListener('focus', focus);
    const timer = window.setInterval(focus, 15000);
    return () => { window.clearInterval(timer); window.removeEventListener('focus', focus); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); };
  }, [reload]);
  useEffect(() => {
    const controller = new AbortController(); const token = ++generation.current;
    if (lastQuery.current !== queryKey) { denied.current = false; lastQuery.current = queryKey; }
    if (denied.current) return;
    void loader(controller.signal).then(data => {
      if (!controller.signal.aborted && token === generation.current) setState({ key: queryKey, data, loading: false });
    }, (cause: unknown) => {
      if (controller.signal.aborted || token !== generation.current) return;
      const error = cause instanceof Error ? cause : new Error('读取失败');
      const revoked = error instanceof ApiError && [401, 403, 404].includes(error.status);
      denied.current = revoked;
      setState(previous => ({ key: queryKey, data: revoked || previous.key !== queryKey ? undefined : previous.data, loading: false, error }));
    });
    return () => controller.abort();
  }, [loader, revision, queryKey]);
  return { ...(state.key === queryKey ? state : { loading: true, data: undefined, error: undefined }), reload };
}
