import { useEffect } from "react";
import { useOperatingResource } from "./useOperatingResource";

export function useCashResource<T>(loader: (signal: AbortSignal) => Promise<T>, queryKey: string) {
  const state = useOperatingResource(loader, queryKey, true, 30_000);
  const reload = state.reload;
  useEffect(() => {
    const visibleReload = () => { if (document.visibilityState === "visible") reload(); };
    window.addEventListener("cash-journal:changed", visibleReload);
    return () => window.removeEventListener("cash-journal:changed", visibleReload);
  }, [reload]);
  return { ...state, deny: state.revoke };
}
