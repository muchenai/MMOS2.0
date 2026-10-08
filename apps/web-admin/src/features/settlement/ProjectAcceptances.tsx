import { useCallback, useEffect } from "react";
import { Button, Space } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { ApiError, type Project } from "../projects/api";
import { settlementApi } from "./api";
import { AcceptanceTable } from "./AcceptancePage";
import { AcceptanceEditor } from "./AcceptanceActions";
import { AcceptanceV2Editor } from "./AcceptanceV2";

export function ProjectAcceptances({ projectId, workflowVersion = 1, projectSource, navigate, onChanged, onDenied }: { projectId: number; workflowVersion?: number; projectSource?: Project; navigate: (path: string) => void; onChanged: () => void; onDenied?: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.summary(projectId, signal), [projectId]));
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error); }, [state.error, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const refresh = () => { state.reload(); onChanged(); };
  return <><Space wrap style={{ marginBottom: 16 }}>
    <Button onClick={state.reload}>刷新验收</Button>
    {state.data.can_create_acceptance && (workflowVersion === 2 ? <AcceptanceV2Editor projectId={projectId} projectSource={projectSource} acceptanceSource={state.data.acceptance_source} onChanged={refresh} onDenied={state.deny} /> : <AcceptanceEditor projectId={projectId} onChanged={refresh} onDenied={state.deny} />)}
  </Space><AcceptanceTable projectScoped items={state.data.batches} navigate={navigate} onChanged={refresh} onDenied={state.deny} /></>;
}
