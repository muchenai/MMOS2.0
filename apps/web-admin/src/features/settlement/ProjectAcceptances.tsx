import { useCallback, useEffect, useState } from "react";
import { Button, Space } from "antd";
import { useClampPage, usePersistedEntityState } from "../../shared/navigation/usePersistedState";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { ApiError, type Capabilities, type Project } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { settlementApi } from "./api";
import { AcceptanceTable } from "./AcceptancePage";
import { AcceptanceV2Editor } from "./AcceptanceV2";
import { ProjectMemberProgress } from "../projects/ProjectMemberProgress";

type ProjectAcceptancesProps = { projectId: number; workflowVersion?: number; projectSource?: Project; capabilities?: Capabilities; canView?: boolean; canCreate?: boolean; navigate: (path: string) => void; onChanged: () => void; onDenied?: (error: Error) => void };

export function ProjectAcceptances(props: ProjectAcceptancesProps) {
  return <ProjectAcceptancesView key={props.projectId} {...props} />;
}

function ProjectAcceptancesView({ projectId, projectSource, capabilities, canView = true, canCreate = false, navigate, onChanged, onDenied }: ProjectAcceptancesProps) {
  const [page, setPage] = usePersistedEntityState<number>("detail.projectAcceptances", projectId, 1, {
    normalize: (raw, fallback) => (typeof raw === "number" && Number.isInteger(raw) && raw >= 1 ? raw : fallback),
  });
  const memberSubmit = projectSource?.member_actions?.includes("acceptance") === true;
  const memberRead = projectSource?.member_actions?.includes("acceptance_read") === true;
  const list = canView || memberSubmit;
  const state = useResource(useCallback((signal: AbortSignal) => list ? settlementApi.acceptances({ project_id: projectId, offset: (page - 1) * 20, limit: 20 }, signal) : Promise.resolve(null), [projectId, page, list]));
  useClampPage(state.data?.count, page, 20, setPage, list);
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error); }, [state.error, onDenied]);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  if (list && !state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const refresh = () => { state.reload(); onChanged(); };
  return <><Space wrap style={{ marginBottom: 16 }}>
    {list && <Button onClick={state.reload}>刷新验收</Button>}
    {canCreate && <AcceptanceV2Editor canViewSummary={canUseObjectAction(capabilities, "annotation.view_settlement_summary", projectSource?.can_view_settlement_summary === true)} canSubmit={memberSubmit || !capabilities || capabilities.permissions_mode === "LEGACY" || capabilities.operations?.["annotation.submit_acceptance"] === true} projectId={projectId} projectSource={projectSource} onChanged={refresh} onDenied={state.deny} />}
  </Space>{memberRead && !canView && <ProjectMemberProgress projectId={projectId} section="acceptance" />}{list && state.data && <><AcceptanceTable capabilities={capabilities} projectScoped items={state.data.items} navigate={navigate} onChanged={refresh} onDenied={state.deny} />
    <Space><Button disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</Button><span>第 {page} 页 · 共 {state.data.count} 条</span><Button disabled={page * 20 >= state.data.count} onClick={() => setPage(page + 1)}>下一页</Button></Space></>}</>;
}
