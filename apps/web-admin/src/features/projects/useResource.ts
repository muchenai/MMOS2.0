import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "./api";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

export function useResource<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  {
    preserveDataOnReload = false,
    preserveDataOnPermissionRefresh = false,
    preserveDataOnError = false,
    refreshOnPermissionsChanged = false,
    resetKey,
  }: {
    preserveDataOnReload?: boolean;
    preserveDataOnPermissionRefresh?: boolean;
    preserveDataOnError?: boolean;
    refreshOnPermissionsChanged?: boolean;
    resetKey?: unknown;
  } = {},
) {
  // A → B → A starts a fresh query even when the original loader is reused.
  const query = useMemo(() => ({ loader }), [loader]);
  const [{ query: owner, denied: deniedState, resetKey: deniedResetKey, ...state }, setState] = useState<{
    query?: typeof query;
    data?: T;
    error?: Error;
    loading: boolean;
    loadedAt?: Date;
    denied?: boolean;
    resetKey?: unknown;
  }>({ loading: true });
  const [revision, setRevision] = useState(0);
  const generation = useRef(0);
  const activeQuery = useRef(query);
  const denied = useRef(false);
  const lastResetKey = useRef(resetKey);
  const activeController = useRef<AbortController | null>(null);
  const reload = useCallback(() => {
    activeController.current?.abort();
    denied.current = false;
    generation.current++;
    setState((current) => ({
      query: current.query,
      loading: true,
      denied: false,
      resetKey,
      data: preserveDataOnReload ? current.data : undefined,
      loadedAt: preserveDataOnReload ? current.loadedAt : undefined,
    }));
    setRevision((n) => n + 1);
  }, [preserveDataOnReload, resetKey]);
  const deny = useCallback((error: Error) => {
    if (activeQuery.current !== query) return;
    denied.current = true;
    generation.current++;
    setState({ query, loading: false, error, denied: true, resetKey });
  }, [query, resetKey]);
  useEffect(() => {
    if (!refreshOnPermissionsChanged) return;
    const refresh = () => {
      if (denied.current) return;
      generation.current++;
      setState((current) =>
        preserveDataOnPermissionRefresh
          ? {
              query: current.query,
              loading: true,
              denied: false,
              resetKey,
              data: current.data,
              loadedAt: current.loadedAt,
            }
          : { loading: true },
      );
      setRevision((n) => n + 1);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
    return () => {
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refresh);
    };
  }, [refreshOnPermissionsChanged, preserveDataOnPermissionRefresh, resetKey]);
  useEffect(() => {
    activeQuery.current = query;
    if (!Object.is(lastResetKey.current, resetKey)) {
      lastResetKey.current = resetKey;
      denied.current = false;
    }
    // Automatic permission events or same-scope filter/loading changes cannot clear terminal denial;
    // only an explicit retry or switching to a different resetKey target can.
    if (denied.current) return;
    const controller = new AbortController();
    activeController.current = controller;
    const token = ++generation.current;
    void query.loader(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted && token === generation.current)
          setState({ query, loading: false, data, loadedAt: new Date(), denied: false, resetKey });
      },
      (error: unknown) => {
        if (controller.signal.aborted || token !== generation.current) return;
        if (refreshOnPermissionsChanged && error instanceof ApiError && [401, 403, 404].includes(error.status)) {
          deny(error);
          return;
        }
        const keep =
          preserveDataOnError && !(error instanceof ApiError && [401, 403, 404].includes(error.status));
        setState((current) => ({
          query,
          loading: false,
          denied: false,
          resetKey,
          data: keep && current.query === query ? current.data : undefined,
          loadedAt: keep && current.query === query ? current.loadedAt : undefined,
          error: error instanceof Error ? error : new Error("加载失败"),
        }));
      },
    );
    return () => {
      controller.abort();
    };
  }, [query, revision, refreshOnPermissionsChanged, preserveDataOnError, deny, resetKey]);
  const isDenied = Boolean(deniedState) && Object.is(deniedResetKey, resetKey);
  const visible: typeof state =
    !isDenied && owner && owner !== query ? { loading: true } : state;
  return { ...visible, reload, deny };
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
  const reset = useCallback(() => {
    if (!lock.current) setError(undefined);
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
  return { pending, error, run, reset };
}
