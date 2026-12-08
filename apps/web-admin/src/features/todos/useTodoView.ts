import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import { PilotNavigationContext } from '../../shared/navigation/pilotNavigation';

const DEFAULT_PAGE = { page: 1, pageSize: 10 };

function normalizePage(raw: unknown, fallback: { page: number; pageSize: number }) {
  if (
    raw &&
    typeof raw === 'object' &&
    'page' in raw &&
    'pageSize' in raw &&
    typeof raw.page === 'number' &&
    typeof raw.pageSize === 'number' &&
    Number.isSafeInteger(raw.page) &&
    raw.page > 0 &&
    [10, 20].includes(raw.pageSize)
  ) {
    return { page: raw.page, pageSize: raw.pageSize };
  }
  return fallback;
}

// Only presentation preferences live here, never records, capabilities or credentials.
// Account-scoped session storage keeps a return from a business detail on the same list position.
export function useTodoChoice<T extends string>(
  key: string,
  initial: T,
  choices: readonly T[],
  queryKey?: string,
  options?: { forceInitial?: boolean },
) {
  const store = useContext(PilotNavigationContext)?.store ?? null;
  const choicesRef = useRef(choices);
  const initialRef = useRef(initial);
  useEffect(() => {
    choicesRef.current = choices;
    initialRef.current = initial;
  });

  const [value, setValue] = useState<T>(() => {
    if (options?.forceInitial) {
      if (store) store.write(`todos.view.${key}`, initial);
      return initial;
    }
    const requested = queryKey ? (new URLSearchParams(window.location.search).get(queryKey) as T | null) : null;
    if (requested && choices.includes(requested)) {
      if (store) store.write(`todos.view.${key}`, requested);
      return requested;
    }
    if (store) {
      return store.read<T>(`todos.view.${key}`, initial, (raw, fb) =>
        typeof raw === 'string' && choices.includes(raw as T) ? (raw as T) : fb,
      );
    }
    try {
      const stored = sessionStorage.getItem(`mmos.todo-view.${key}`) as T;
      return choices.includes(stored) ? stored : initial;
    } catch { return initial; }
  });

  useEffect(() => {
    if (!queryKey) return;
    const onPopState = () => {
      const requested = new URLSearchParams(window.location.search).get(queryKey) as T | null;
      const allowed = choicesRef.current;
      if (requested && allowed.includes(requested)) {
        setValue(requested);
        if (store) store.write(`todos.view.${key}`, requested);
      } else if (requested === null) {
        setValue(initialRef.current);
        if (store) store.write(`todos.view.${key}`, initialRef.current);
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [queryKey, key, store]);

  const update = useCallback((next: T) => {
    setValue(next);
    if (store) {
      store.write(`todos.view.${key}`, next);
    } else {
      try { sessionStorage.setItem(`mmos.todo-view.${key}`, next); } catch { /* Storage may be disabled. */ }
    }
    if (queryKey) {
      const url = new URL(window.location.href);
      if (next === initialRef.current) url.searchParams.delete(queryKey); else url.searchParams.set(queryKey, next);
      window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
    }
  }, [key, queryKey, store]);

  return [value, update] as const;
}

export function useTodoPagination(key: string, persist = true) {
  const store = useContext(PilotNavigationContext)?.store ?? null;
  const [value, setValue] = useState(() => {
    if (!persist) return DEFAULT_PAGE;
    if (store) {
      return store.read(`todos.page.${key}`, DEFAULT_PAGE, normalizePage);
    }
    try {
      const saved: unknown = JSON.parse(sessionStorage.getItem(`mmos.todo-page.${key}`) || 'null');
      return normalizePage(saved, DEFAULT_PAGE);
    } catch { /* Use safe defaults for malformed or disabled storage. */ }
    return DEFAULT_PAGE;
  });
  const onChange = useCallback((page: number, pageSize: number) => {
    const next = { page: pageSize === value.pageSize ? page : 1, pageSize };
    setValue(next);
    if (persist) {
      if (store) store.write(`todos.page.${key}`, next);
      else try { sessionStorage.setItem(`mmos.todo-page.${key}`, JSON.stringify(next)); } catch { /* Optional preference only. */ }
    }
  }, [key, persist, store, value.pageSize]);
  return {
    page: value.page, pageSize: value.pageSize, offset: (value.page - 1) * value.pageSize,
    pagination: { current: value.page, pageSize: value.pageSize, showSizeChanger: true, pageSizeOptions: [10, 20], onChange },
  };
}

export function useTodoPageRange(total: number | undefined, paging: ReturnType<typeof useTodoPagination>, enabled = true) {
  const { page, pageSize, pagination: { onChange } } = paging;
  useEffect(() => {
    if (!enabled || total === undefined) return;
    const lastPage = Math.max(1, Math.ceil(total / pageSize));
    if (page > lastPage) onChange(lastPage, pageSize);
  }, [enabled, total, page, pageSize, onChange]);
}
