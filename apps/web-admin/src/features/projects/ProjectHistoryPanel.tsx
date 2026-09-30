import { ProjectHistory } from "./ProjectHistory";
import { ResourceState } from "./ResourceState";
import { useProjectHistory } from "./useProjectHistory";

export function ProjectHistoryPanel({ projectId, onDenied }: { projectId: number; onDenied: (error: Error) => void }) {
  const state = useProjectHistory(projectId, onDenied);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <ProjectHistory history={state.data} collapseSnapshot />;
}
