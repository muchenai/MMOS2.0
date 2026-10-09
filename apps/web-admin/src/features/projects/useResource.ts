import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "./api";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

export function useResource<T>(loader: (signal: AbortSignal) => Promise<T>, { preserveDataOnReload = false, refreshOnPermissionsChanged = false }: { preserveDataOnReload?: boolean; refreshOnPermissionsChanged?: boolean } = {}) {
  const [state, setState] = useState<{
    data?: T;
    error?: Error;
    loading: boolean;
  }>({ loading: true });
  const [revision, setRevision] = useState(0);
  const generation = useRef(0);
  const denied = useRef(false);
  const requestDenial = useRef<{ failure: unknown; generation: number } | null>(null);
  const reload = useCallback(() => {
    denied.current = false;
    generation.current++;
    setState((current) => ({ loading: true, data: preserveDataOnReload ? current.data : undefined }));
    setRevision((n) => n + 1);
  }, [preserveDataOnReload]);
  const deny = useCallback((error: Error) => {
    denied.current = true;
    generation.current++;
    setState({ loading: false, error });
  }, []);
  useEffect(() => {
    if (!refreshOnPermissionsChanged) return;
    let refreshTimer: number | undefined;
    const refresh = (event: Event) => {
      if (denied.current) return;
      const fromDeniedRequest = event instanceof CustomEvent && event.detail?.source === "request-denied";
      requestDenial.current = fromDeniedRequest ? { failure: event.detail.failure, generation: generation.current } : null;
      generation.current++;
      setState({ loading: true });
      window.clearTimeout(refreshTimer);
      if (fromDeniedRequest) {
        // result() broadcasts before its promise rejects. Let the owning read/mutation
        // enter terminal denial first; other resources still refresh next task.
        refreshTimer = window.setTimeout(() => {
          if (!denied.current) setRevision((n) => n + 1);
        }, 0);
      } else {
        setRevision((n) => n + 1);
      }
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
    return () => {
      window.clearTimeout(refreshTimer);
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
    };
  }, [refreshOnPermissionsChanged]);
  useEffect(() => {
    // A mutation's 403 can schedule a permission refresh before deny runs.
    // Keep that denial terminal until an explicit retry instead of restoring stale data.
    if (denied.current) return;
    const controller = new AbortController();
    const token = ++generation.current;
    void loader(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted && token === generation.current)
          setState({ loading: false, data });
      },
      (error: unknown) => {
        // Only this request's exact error may cross the generation invalidation
        // caused by its own synchronous result() broadcast. Other old failures stay stale.
        const ownBroadcast = requestDenial.current?.failure === error && requestDenial.current?.generation === token && generation.current === token + 1;
        if (!controller.signal.aborted && (token === generation.current || ownBroadcast) && refreshOnPermissionsChanged && error instanceof ApiError && [401, 403, 404].includes(error.status)) {
          deny(error);
          return;
        }
        if (!controller.signal.aborted && token === generation.current)
          setState({
            loading: false,
            error: error instanceof Error ? error : new Error("加载失败"),
          });
      },
    );
    return () => {
      controller.abort();
    };
  }, [loader, revision, refreshOnPermissionsChanged, deny]);
  return { ...state, reload, deny };
}
export function useMutation(onDenied?: (error: Error) => void) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Error>();
  const lock = useRef(false);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  async function run<T>(work: () => Promise<T>, success: (data: T) => void) {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(undefined);
    try {
      const data = await work();
      if (active.current) success(data);
    } catch (cause) {
      if (active.current) {
        const next =
          cause instanceof Error ? cause : new Error("请求未完成，请重试。");
        setError(next);
        if (next instanceof ApiError && [401, 403, 404].includes(next.status))
          onDenied?.(next);
      }
    } finally {
      lock.current = false;
      if (active.current) setPending(false);
    }
  }
  return { pending, error, run };
}
