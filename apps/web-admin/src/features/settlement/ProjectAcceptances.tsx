import { useCallback, useEffect, useState } from "react";
import { Button, Space } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { ApiError } from "../projects/api";
import { settlementApi } from "./api";
import { AcceptanceTable } from "./AcceptancePage";
import { AcceptanceEditor } from "./AcceptanceActions";

export function ProjectAcceptances({ projectId, canCreate = false, navigate, onChanged, onDenied }: { projectId: number; canCreate?: boolean; navigate: (path: string) => void; onChanged: () => void; onDenied?: (error: Error) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.acceptances({ project_id: projectId, offset: (page - 1) * 20, limit: 20 }, signal), [projectId, page]));
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error); }, [state.error, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const refresh = () => { state.reload(); onChanged(); };
  return <><Space wrap style={{ marginBottom: 16 }}>
    <Button onClick={state.reload}>刷新验收</Button>
    {canCreate && <AcceptanceEditor allowed={canCreate} projectId={projectId} onChanged={refresh} onDenied={state.deny} />}
  </Space><AcceptanceTable projectScoped items={state.data.items} navigate={navigate} onChanged={refresh} onDenied={state.deny} />
    <Space><Button disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</Button><span>第 {page} 页 · 共 {state.data.count} 条</span><Button disabled={page * 20 >= state.data.count} onClick={() => setPage(page + 1)}>下一页</Button></Space></>;
}
