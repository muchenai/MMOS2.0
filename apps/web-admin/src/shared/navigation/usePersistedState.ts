import {
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from "react";
import { PilotNavigationContext } from "./pilotNavigation";

function resolveInitial<T>(initialValue: T | (() => T)): T {
  return typeof initialValue === "function" ? (initialValue as () => T)() : initialValue;
}

export interface PersistedStateOptions<T> {
  normalize?: (raw: unknown, fallback: T) => T;
  enabled?: boolean;
}

/**
 * Account-scoped sessionStorage-backed UI filter/view state.
 * Falls back to ordinary local useState when rendered outside PilotNavigationProvider
 * (e.g. isolated unit tests) or when enabled === false.
 */
export function usePersistedState<T>(
  slotKey: string,
  initialValue: T | (() => T),
  options?: PersistedStateOptions<T>,
): [T, Dispatch<SetStateAction<T>>, () => void] {
  const context = useContext(PilotNavigationContext);
  const store = context?.store ?? null;
  const enabled = options?.enabled !== false && store !== null;
  const normalizeRef = useRef(options?.normalize);
  const initialRef = useRef(initialValue);

  useEffect(() => {
    normalizeRef.current = options?.normalize;
    initialRef.current = initialValue;
  });

  const [state, setState] = useState<T>(() => {
    const fallback = resolveInitial(initialValue);
    if (!enabled || !store) return fallback;
    return store.read(slotKey, fallback, options?.normalize);
  });

  const setPersisted = useCallback<Dispatch<SetStateAction<T>>>(
    (action) => {
      setState((previous) => {
        const next = typeof action === "function" ? (action as (prev: T) => T)(previous) : action;
        if (enabled && store) store.write(slotKey, next);
        return next;
      });
    },
    [enabled, store, slotKey],
  );

  const reset = useCallback(() => {
    const fallback = resolveInitial(initialRef.current);
    if (enabled && store) store.remove(slotKey);
    setState(fallback);
  }, [enabled, store, slotKey]);

  return [state, setPersisted, reset];
}

/**
 * LRU-bounded persisted UI state keyed per entity ID (e.g. detail page sub-tabs).
 */
export function usePersistedEntityState<T>(
  bucketKey: string,
  entityId: string | number | undefined,
  initialValue: T | (() => T),
  options?: PersistedStateOptions<T> & { maxEntries?: number },
): [T, Dispatch<SetStateAction<T>>, () => void] {
  const context = useContext(PilotNavigationContext);
  const store = context?.store ?? null;
  const entityKey = entityId === undefined ? undefined : String(entityId);
  const enabled = options?.enabled !== false && store !== null && entityKey !== undefined;
  const maxEntries = options?.maxEntries ?? 20;
  const initialRef = useRef(initialValue);

  useEffect(() => {
    initialRef.current = initialValue;
  });

  const [state, setState] = useState<T>(() => {
    const fallback = resolveInitial(initialValue);
    if (!enabled || !store || entityKey === undefined) return fallback;
    return store.readLru(bucketKey, entityKey, fallback, options?.normalize);
  });

  const setPersisted = useCallback<Dispatch<SetStateAction<T>>>(
    (action) => {
      setState((previous) => {
        const next = typeof action === "function" ? (action as (prev: T) => T)(previous) : action;
        if (enabled && store && entityKey !== undefined) {
          store.writeLru(bucketKey, entityKey, next, maxEntries);
        }
        return next;
      });
    },
    [enabled, store, bucketKey, entityKey, maxEntries],
  );

  const reset = useCallback(() => {
    const fallback = resolveInitial(initialRef.current);
    if (enabled && store && entityKey !== undefined) {
      store.removeLru(bucketKey, entityKey);
    }
    setState(fallback);
  }, [enabled, store, bucketKey, entityKey]);

  return [state, setPersisted, reset];
}

export interface UrlSyncedPersistedOptions<T> {
  slotKey: string;
  defaultValue: T;
  ownedParams: readonly string[];
  readFromUrl: (params: URLSearchParams, fallback: T) => T;
  writeToUrl: (value: T, params: URLSearchParams) => void;
  hasExplicitUrl?: (params: URLSearchParams) => boolean;
  normalize?: (raw: unknown, fallback: T) => T;
  enabled?: boolean;
  /** When true (default), writes active state back to window.location.search via replaceState. */
  mirrorUrl?: boolean;
}

function replaceUrlWithOwnedParams<T>(
  value: T,
  ownedParams: readonly string[],
  writeToUrl: (value: T, params: URLSearchParams) => void,
): void {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams(window.location.search);
  for (const key of ownedParams) params.delete(key);
  writeToUrl(value, params);
  const nextSearch = params.toString();
  const nextUrl = window.location.pathname + (nextSearch ? `?${nextSearch}` : "") + window.location.hash;
  const currentUrl = window.location.pathname + window.location.search + window.location.hash;
  if (nextUrl !== currentUrl) {
    window.history.replaceState(window.history.state, "", nextUrl);
  }
}

/**
 * Unified state hook for pages supporting both URL deep-links/query params and session persistence.
 * Precedence: Explicit URL query > Account sessionStorage > Default value.
 */
export function useUrlSyncedPersistedState<T>(
  options: UrlSyncedPersistedOptions<T>,
): [T, Dispatch<SetStateAction<T>>, () => void] {
  const {
    slotKey,
    defaultValue,
    ownedParams,
    readFromUrl,
    writeToUrl,
    hasExplicitUrl,
    normalize,
    enabled = true,
    mirrorUrl = true,
  } = options;
  const context = useContext(PilotNavigationContext);
  const store = context?.store ?? null;
  const persistEnabled = enabled && store !== null;

  const configRef = useRef({
    defaultValue,
    ownedParams,
    readFromUrl,
    writeToUrl,
    hasExplicitUrl,
    normalize,
    mirrorUrl,
  });

  useEffect(() => {
    configRef.current = {
      defaultValue,
      ownedParams,
      readFromUrl,
      writeToUrl,
      hasExplicitUrl,
      normalize,
      mirrorUrl,
    };
  });

  const [state, setState] = useState<T>(() => {
    if (typeof window === "undefined") return defaultValue;
    const params = new URLSearchParams(window.location.search);
    const explicit = hasExplicitUrl
      ? hasExplicitUrl(params)
      : ownedParams.some((key) => params.has(key));
    if (explicit) {
      const fromUrl = readFromUrl(params, defaultValue);
      if (persistEnabled && store) store.write(slotKey, fromUrl);
      return fromUrl;
    }
    if (persistEnabled && store) {
      return store.read(slotKey, defaultValue, normalize);
    }
    return defaultValue;
  });

  // Sync restored session state back into the URL on mount when arriving at a bare path.
  useEffect(() => {
    if (!enabled || !mirrorUrl) return;
    replaceUrlWithOwnedParams(state, configRef.current.ownedParams, configRef.current.writeToUrl);
  }, [enabled, mirrorUrl, state]);

  // Listen to popstate (browser Back/Forward or query-only deep link via navigateWithSearch).
  useEffect(() => {
    if (!enabled) return;
    const onPopState = () => {
      const cfg = configRef.current;
      const params = new URLSearchParams(window.location.search);
      const explicit = cfg.hasExplicitUrl
        ? cfg.hasExplicitUrl(params)
        : cfg.ownedParams.some((key) => params.has(key));
      if (explicit) {
        const next = cfg.readFromUrl(params, cfg.defaultValue);
        if (persistEnabled && store) store.write(slotKey, next);
        setState(next);
      } else {
        setState(cfg.defaultValue);
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [enabled, persistEnabled, store, slotKey]);

  const setSynced = useCallback<Dispatch<SetStateAction<T>>>(
    (action) => {
      setState((previous) => {
        const next = typeof action === "function" ? (action as (prev: T) => T)(previous) : action;
        const cfg = configRef.current;
        if (persistEnabled && store) store.write(slotKey, next);
        if (enabled && cfg.mirrorUrl) {
          replaceUrlWithOwnedParams(next, cfg.ownedParams, cfg.writeToUrl);
        }
        return next;
      });
    },
    [enabled, persistEnabled, store, slotKey],
  );

  const reset = useCallback(() => {
    const cfg = configRef.current;
    if (persistEnabled && store) store.remove(slotKey);
    if (enabled && cfg.mirrorUrl) {
      replaceUrlWithOwnedParams(cfg.defaultValue, cfg.ownedParams, cfg.writeToUrl);
    }
    setState(cfg.defaultValue);
  }, [enabled, persistEnabled, store, slotKey]);

  return [state, setSynced, reset];
}

/**
 * Automatically clamps page down to the last valid page when total shrinks after a mutation.
 */
export function useClampPage(
  total: number | undefined,
  page: number,
  pageSize: number,
  onChangePage: (nextPage: number) => void,
  enabled = true,
): void {
  useEffect(() => {
    if (!enabled || total === undefined || pageSize <= 0) return;
    const lastPage = Math.max(1, Math.ceil(total / pageSize));
    if (page > lastPage) onChangePage(lastPage);
  }, [enabled, total, page, pageSize, onChangePage]);
}

export function readPersistedSlot<T>(
  store: { read<V>(slotKey: string, fallback: V, normalize?: (raw: unknown, fallback: V) => V): V } | null | undefined,
  slotKey: string,
  fallback: T,
  normalize?: (raw: unknown, fallback: T) => T,
): T {
  return store ? store.read(slotKey, fallback, normalize) : fallback;
}
