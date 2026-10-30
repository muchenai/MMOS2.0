import { useCallback, useEffect, useState } from 'react';

// Only presentation preferences live here, never records, capabilities or credentials.
// Session storage keeps a return from a business detail on the same list position.
export function useTodoChoice<T extends string>(key: string, initial: T, choices: readonly T[], queryKey?: string) {
  const [value, setValue] = useState<T>(() => {
    const requested = queryKey ? new URLSearchParams(window.location.search).get(queryKey) as T : null;
    if (requested && choices.includes(requested)) return requested;
    try {
      const stored = sessionStorage.getItem(`mmos.todo-view.${key}`) as T;
      return choices.includes(stored) ? stored : initial;
    } catch { return initial; }
  });
  return [value, (next: T) => {
    setValue(next);
    try { sessionStorage.setItem(`mmos.todo-view.${key}`, next); } catch { /* Storage may be disabled. */ }
    if (queryKey) {
      const url = new URL(window.location.href);
      if (next === initial) url.searchParams.delete(queryKey); else url.searchParams.set(queryKey, next);
      window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
    }
  }] as const;
}

export function useTodoPagination(key: string, persist = true) {
  const [value, setValue] = useState(() => {
    try {
      const saved = persist ? JSON.parse(sessionStorage.getItem(`mmos.todo-page.${key}`) || 'null') : null;
      if (saved && Number.isSafeInteger(saved.page) && saved.page > 0 && [10, 20].includes(saved.pageSize)) return saved as { page: number; pageSize: number };
    } catch { /* Use safe defaults for malformed or disabled storage. */ }
    return { page: 1, pageSize: 10 };
  });
  const onChange = useCallback((page: number, pageSize: number) => {
    const next = { page: pageSize === value.pageSize ? page : 1, pageSize };
    setValue(next);
    if (persist) try { sessionStorage.setItem(`mmos.todo-page.${key}`, JSON.stringify(next)); } catch { /* Optional preference only. */ }
  }, [key, persist, value.pageSize]);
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
