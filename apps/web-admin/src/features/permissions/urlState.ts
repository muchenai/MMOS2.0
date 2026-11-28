import { useCallback, useEffect, useState } from "react";

// Same pattern as OperationsWorkbench: replaceState keeps deep links without adding history entries.
// A page-local event keeps every mounted reader in sync without firing popstate, which the app
// shell treats as navigation (and would run its unsaved-changes guard on).
const SEARCH_PARAMS_CHANGED = "mmos:permission-search-params";

export function readSearchParam(name: string) {
  return new URLSearchParams(window.location.search).get(name) ?? "";
}

export function writeSearchParams(patch: Record<string, string | null | undefined>) {
  const params = new URLSearchParams(window.location.search);
  for (const [key, value] of Object.entries(patch)) {
    if (value) params.set(key, value);
    else params.delete(key);
  }
  const query = params.toString();
  const next = `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
  if (next === `${window.location.pathname}${window.location.search}${window.location.hash}`) return;
  window.history.replaceState(window.history.state, "", next);
  window.dispatchEvent(new Event(SEARCH_PARAMS_CHANGED));
}

export function useSearchParam(name: string): [string, (value: string) => void] {
  const [value, setValue] = useState(() => readSearchParam(name));
  useEffect(() => {
    const sync = () => setValue(readSearchParam(name));
    window.addEventListener("popstate", sync);
    window.addEventListener(SEARCH_PARAMS_CHANGED, sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener(SEARCH_PARAMS_CHANGED, sync);
    };
  }, [name]);
  const update = useCallback((next: string) => {
    setValue(next);
    writeSearchParams({ [name]: next });
  }, [name]);
  return [value, update];
}
