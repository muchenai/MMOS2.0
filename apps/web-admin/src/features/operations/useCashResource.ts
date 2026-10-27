import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../projects/api";

export function useCashResource<T>(loader: (signal: AbortSignal) => Promise<T>, queryKey: string) {
  const [version, setVersion] = useState(0);
  const [state, setState] = useState<{ key: string; data?: T; error?: Error }>({ key: "" });
  const generation = useRef(0);
  const reload = useCallback(() => setVersion((current) => current + 1), []);
  const deny = useCallback((error: Error) => { generation.current++; setState({ key: queryKey, error }); }, [queryKey]);
  useEffect(() => {
    const controller = new AbortController();
    const token = ++generation.current;
    void loader(controller.signal).then((data) => {
      if (!controller.signal.aborted && token === generation.current) setState({ key: queryKey, data });
    }, (cause: unknown) => {
      if (controller.signal.aborted || token !== generation.current) return;
      const error = cause instanceof Error ? cause : new Error("财务数据读取失败");
      const denied = error instanceof ApiError && [401, 403, 404].includes(error.status);
      setState((current) => ({ key: queryKey, error, data: !denied && current.key === queryKey ? current.data : undefined }));
    });
    return () => controller.abort();
  }, [loader, queryKey, version]);
  useEffect(() => {
    const visibleReload = () => { if (document.visibilityState === "visible") reload(); };
    const timer = window.setInterval(visibleReload, 30_000);
    window.addEventListener("focus", visibleReload);
    window.addEventListener("cash-journal:changed", visibleReload);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", visibleReload); window.removeEventListener("cash-journal:changed", visibleReload); };
  }, [reload]);
  return { ...(state.key === queryKey ? state : {}), reload, deny };
}
