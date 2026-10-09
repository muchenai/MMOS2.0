import { useCallback, useEffect } from "react";
import { api, ApiError } from "./api";
import { useResource } from "./useResource";

export function useProjectHistory(projectId: number, onDenied: (error: Error) => void, enabled = true) {
  const loader = useCallback((signal: AbortSignal) => enabled ? api.history(projectId, signal) : Promise.resolve(null), [projectId, enabled]);
  const state = useResource(loader);
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  return state;
}
