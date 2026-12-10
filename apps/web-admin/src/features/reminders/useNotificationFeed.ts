import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { reminderApi, type NotificationCategory, type ReminderStatus } from "./api";

type Page = Awaited<ReturnType<typeof reminderApi.list>>;

export function useNotificationFeed(status: ReminderStatus, category: NotificationCategory) {
  const [state, setState] = useState<{ data?: Page; loading: boolean; error?: Error; hasMore?: boolean }>({ loading: true });
  const controller = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const nextOffset = useRef(0);
  const load = useCallback((append = false) => {
    if (append && controller.current) return;
    controller.current?.abort();
    const request = new AbortController();
    controller.current = request;
    const token = ++generation.current;
    const offset = append ? nextOffset.current : 0;
    setState(current => ({
      loading: true,
      data: append ? current.data : undefined,
      hasMore: append ? current.hasMore : undefined,
      error: undefined,
    }));
    void reminderApi.list(status, offset, category, request.signal).then(data => {
      if (request.signal.aborted || token !== generation.current) return;
      nextOffset.current = offset + data.items.length;
      setState(current => ({ loading: false, hasMore: offset + data.items.length < data.count, data: { ...data, items: append ? [...new Map([...(current.data?.items ?? []), ...data.items].map(item => [item.id, item])).values()] : data.items } }));
    }, (cause: unknown) => {
      if (request.signal.aborted || token !== generation.current) return;
      const err = cause instanceof Error ? cause : new Error("通知加载失败，请重试");
      const authDenied = err instanceof ApiError && [401, 403, 404].includes(err.status);
      setState(current => ({
        loading: false,
        error: err,
        data: append && !authDenied ? current.data : undefined,
        hasMore: append && !authDenied ? current.hasMore : undefined,
      }));
    }).finally(() => { if (controller.current === request) controller.current = null; });
  }, [status, category]);
  const deny = useCallback((error: Error) => {
    controller.current?.abort();
    generation.current++;
    setState({ loading: false, error });
  }, []);
  useEffect(() => {
    load();
    const invalidate = () => load();
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    return () => { controller.current?.abort(); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidate); };
  }, [load]);
  return { ...state, reload: () => load(), loadMore: () => load(true), hasMore: state.hasMore, deny, generation };
}
