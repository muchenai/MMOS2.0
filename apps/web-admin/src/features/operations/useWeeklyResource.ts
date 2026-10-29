import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

/** Retain a successful snapshot only for the same request and current permission scope. */
export function useWeeklyResource<T>(loader: (signal: AbortSignal) => Promise<T>) {
  const [state, setState] = useState<{ loader: typeof loader; data?: T; error?: Error; loading: boolean }>({ loader, loading: true });
  const [revision, setRevision] = useState(0);
  const generation = useRef(0);
  const denied = useRef<typeof loader | null>(null);
  const reload = useCallback(() => {
    denied.current = null;
    generation.current++;
    setState(current => ({ ...current, error: undefined, loading: true }));
    setRevision(value => value + 1);
  }, []);
  const deny = useCallback((error: Error) => {
    denied.current = loader;
    generation.current++;
    setState({ loader, error, loading: false });
  }, [loader]);
  useEffect(() => {
    const clear = () => {
      generation.current++;
      denied.current = null;
      setState(current => ({ loader: current.loader, loading: true }));
      setRevision(value => value + 1);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  useEffect(() => {
    if (denied.current === loader) return;
    const controller = new AbortController();
    const token = ++generation.current;
    void loader(controller.signal).then(data => {
      if (!controller.signal.aborted && token === generation.current) setState({ loader, data, loading: false });
    }, (cause: unknown) => {
      if (controller.signal.aborted || token !== generation.current) return;
      const error = cause instanceof Error ? cause : new Error('加载失败');
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
        deny(error);
        return;
      }
      setState(current => ({ loader, data: current.loader === loader ? current.data : undefined, error, loading: false }));
    });
    return () => controller.abort();
  }, [loader, revision, deny]);
  return { ...(state.loader === loader ? state : { data: undefined, error: undefined, loading: true }), reload, deny };
}
