import { useCallback, useEffect, useRef } from "react";

const INTERVAL_MS = 5_000;
const BUDGET_MS = 120_000;

/** Quiet workspace polling, bounded by elapsed time rather than response count. */
export function useWorkspacePolling({ running, loading, error, snapshot, queryKey, reload }: {
  running: boolean;
  loading: boolean;
  error?: Error;
  snapshot: unknown;
  queryKey: string;
  reload: () => void;
}) {
  const budget = useRef<{ key: string; deadline?: number }>({ key: queryKey });
  const inFlight = useRef(false);
  const refresh = useCallback(() => {
    budget.current.deadline = undefined;
    inFlight.current = true;
    reload();
  }, [reload]);

  useEffect(() => {
    if (budget.current.key !== queryKey) budget.current = { key: queryKey };
    inFlight.current = loading;
    if (!running || loading || error) return;
    budget.current.deadline ??= Date.now() + BUDGET_MS;
    const deadline = budget.current.deadline;
    let timer: number | undefined;
    let hidden = document.visibilityState === "hidden";
    const clear = () => window.clearTimeout(timer);
    const poll = () => {
      clear();
      if (document.visibilityState === "hidden" || inFlight.current || Date.now() >= deadline) return;
      inFlight.current = true;
      reload();
    };
    const schedule = () => {
      clear();
      if (!hidden && !inFlight.current && Date.now() + INTERVAL_MS < deadline)
        timer = window.setTimeout(poll, INTERVAL_MS);
    };
    const visibility = () => {
      const wasHidden = hidden;
      hidden = document.visibilityState === "hidden";
      if (hidden) clear();
      else if (wasHidden) poll();
    };
    schedule();
    document.addEventListener("visibilitychange", visibility);
    return () => { clear(); document.removeEventListener("visibilitychange", visibility); };
  }, [running, loading, error, snapshot, queryKey, reload]);
  return refresh;
}
