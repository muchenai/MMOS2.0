import { useEffect, useRef } from "react";
/** At most two minutes of foreground polling; users can refresh after this budget. */
export function useOutputPolling(
  running: boolean,
  snapshot: unknown,
  reload: () => void,
) {
  const attempts = useRef(0);
  useEffect(() => {
    if (!running || attempts.current >= 24) return;
    const timer = window.setTimeout(() => {
      attempts.current++;
      reload();
    }, 5000);
    return () => window.clearTimeout(timer);
  }, [running, snapshot, reload]);
}
