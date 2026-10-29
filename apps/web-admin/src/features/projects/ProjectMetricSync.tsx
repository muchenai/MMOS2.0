import { useCallback } from "react";
import { Alert } from "antd";
import { outputApi } from "../output/api";
import { OutputSyncForm } from "../output/OutputSyncForm";
import { useResource } from "./useResource";
import { ResourceState } from "./ResourceState";

export function ProjectMetricSync({ projectId, from, to, onSaved, onDenied }: { projectId: number; from: string; to: string; onSaved: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.project(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const project = state.data;
  if (!project.can_sync || project.active_job || project.source_status !== "CONFIGURED") return <Alert type="info" title="当前无法同步：请检查权限、来源配置或正在执行的任务。" />;
  return <OutputSyncForm project={project} defaultDates={[from, to > project.today ? project.today : to]} onAccepted={onSaved} onRefresh={state.reload} onDenied={onDenied} />;
}
