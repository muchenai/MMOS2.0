import { useCallback } from "react";
import { outputApi } from "../output/api";
import { useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { OutputSyncModal } from "../output/OutputSyncModal";

export function ProjectMetricSync({ projectId, from, to, onSaved, onDenied, onClose = onSaved }: {
  projectId: number; from?: string; to?: string; onSaved: () => void; onDenied: (error: Error) => void; onClose?: () => void;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.project(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const dates: [string, string] = [from || state.data.recent_date_from, to ? (to > state.data.today ? state.data.today : to) : state.data.today];
  return <OutputSyncModal projectId={projectId} project={state.data} dates={dates} onSaved={onSaved} onDenied={onDenied} onClose={onClose} />;
}
