import { useCallback, useEffect, useState } from "react";
import { Button, Space } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { ApiError, type Capabilities, type Project } from "../projects/api";
import { settlementApi } from "./api";
import { AcceptanceTable } from "./AcceptancePage";
import { AcceptanceEditor } from "./AcceptanceActions";
import { AcceptanceV2Editor } from "./AcceptanceV2";

export function ProjectAcceptances({ projectId, workflowVersion = 1, projectSource, capabilities, canView = true, canCreate = false, navigate, onChanged, onDenied }: { projectId: number; workflowVersion?: number; projectSource?: Project; capabilities?: Capabilities; canView?: boolean; canCreate?: boolean; navigate: (path: string) => void; onChanged: () => void; onDenied?: (error: Error) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => canView ? settlementApi.acceptances({ project_id: projectId, offset: (page - 1) * 20, limit: 20 }, signal) : Promise.resolve(null), [projectId, page, canView]));
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error); }, [state.error, onDenied]);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  if (canView && !state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const refresh = () => { state.reload(); onChanged(); };
  return <><Space wrap style={{ marginBottom: 16 }}>
    {canView && <Button onClick={state.reload}>刷新验收</Button>}
    {canCreate && (workflowVersion === 2 ? <AcceptanceV2Editor canSubmit={!capabilities || capabilities.permissions_mode === "LEGACY" || capabilities.operations?.["annotation.submit_acceptance"] === true} projectId={projectId} projectSource={projectSource} onChanged={refresh} onDenied={state.deny} /> : <AcceptanceEditor allowed={canCreate} projectId={projectId} onChanged={refresh} onDenied={state.deny} />)}
  </Space>{canView && state.data && <><AcceptanceTable capabilities={capabilities} projectScoped items={state.data.items} navigate={navigate} onChanged={refresh} onDenied={state.deny} />
    <Space><Button disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</Button><span>第 {page} 页 · 共 {state.data.count} 条</span><Button disabled={page * 20 >= state.data.count} onClick={() => setPage(page + 1)}>下一页</Button></Space></>}</>;
}
