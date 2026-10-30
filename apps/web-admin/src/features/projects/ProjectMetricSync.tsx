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
  if (!project.can_sync) return <Alert type="info" title="当前无同步权限" />;
  if (project.active_job) return <Alert type="info" title={project.active_job.status === "PENDING_APPROVAL" ? "补采申请待审核，请勿重复提交" : project.active_job.status === "QUEUED" ? "同步任务排队中，请勿重复提交" : "同步中，请勿重复提交"} />;
  if (project.source_status !== "CONFIGURED") return <Alert type="info" title={project.source_status === "DISABLED" ? "产出来源已停用，请检查来源配置" : project.source_status === "NEEDS_VALIDATION" ? "产出来源待校验，请检查字段映射" : "请先配置产出表"} />;
  return <OutputSyncForm project={project} defaultDates={[from, to > project.today ? project.today : to]} onAccepted={onSaved} onRefresh={state.reload} onDenied={onDenied} />;
}
