import { useCallback, useEffect, useState, type Dispatch, type SetStateAction } from "react";

const STORAGE_PREFIX = "mmos:list-filters:";

function stableSerialize(value: unknown): string {
  if (value === null || value === undefined || typeof value !== "object") {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map(stableSerialize).join(",")}]`;
  }
  const entries = Object.entries(value as Record<string, unknown>)
    .filter(([, entryValue]) => entryValue !== undefined)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([entryKey, entryValue]) => `${JSON.stringify(entryKey)}:${stableSerialize(entryValue)}`);
  return `{${entries.join(",")}}`;
}

export function readPersistedListState<T>(key: string, enabled = true): Partial<T> | undefined {
  if (!enabled || typeof window === "undefined") return undefined;
  try {
    const raw = window.sessionStorage?.getItem(`${STORAGE_PREFIX}${key}`);
    if (!raw) return undefined;
    const parsed: unknown = JSON.parse(raw);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Partial<T>)
      : undefined;
  } catch {
    return undefined;
  }
}

export function clearPersistedListState(key: string): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage?.removeItem(`${STORAGE_PREFIX}${key}`);
  } catch {
    // ignore storage errors in restricted environments
  }
}

export function usePersistedListState<T extends Record<string, unknown>>(
  key: string,
  defaultState: T,
  options?: {
    enabled?: boolean;
    externalOverride?: Partial<T>;
  },
): [T, Dispatch<SetStateAction<T>>, () => void] {
  const enabled = options?.enabled ?? true;
  const [initialDefault] = useState(defaultState);
  const serializedDefault = stableSerialize(initialDefault);

  const [state, setState] = useState<T>(() => {
    if (!enabled) return initialDefault;
    if (options?.externalOverride) {
      return { ...initialDefault, ...options.externalOverride };
    }
    const saved = readPersistedListState<T>(key, true);
    return saved ? { ...initialDefault, ...saved } : initialDefault;
  });

  useEffect(() => {
    if (!enabled || typeof window === "undefined") return;
    try {
      const fullKey = `${STORAGE_PREFIX}${key}`;
      if (stableSerialize(state) === serializedDefault) {
        window.sessionStorage?.removeItem(fullKey);
      } else {
        window.sessionStorage?.setItem(fullKey, JSON.stringify(state));
      }
    } catch {
      // ignore storage errors in restricted environments
    }
  }, [enabled, key, serializedDefault, state]);

  const reset = useCallback(() => {
    clearPersistedListState(key);
    setState(initialDefault);
  }, [initialDefault, key]);

  return [state, setState, reset];
}
