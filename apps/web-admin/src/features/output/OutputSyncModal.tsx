import { useCallback, useEffect } from "react";
import { Alert, App, Modal } from "antd";
import type { Schema } from "../projects/api";
import { ApiError } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { refreshTodos } from "../todos/api";
import { outputApi } from "./api";
import { OutputSyncForm } from "./OutputSyncForm";

const activeJobMessages: Record<string, string> = {
  PENDING_APPROVAL: "补采申请待审核，请勿重复提交",
  QUEUED: "同步任务排队中，请勿重复提交",
};
const sourceMessages: Record<string, string> = {
  CONFIGURED: "",
  DISABLED: "产出来源已停用，请检查来源配置",
  NEEDS_VALIDATION: "产出来源待校验，请检查字段映射",
};
function syncUnavailableReason(project: Schema["OutputProjectDetail"]) {
  if (!project.can_sync) return "当前无同步权限";
  if (project.active_job) return activeJobMessages[project.active_job.status] || "同步中，请勿重复提交";
  return sourceMessages[project.source_status] ?? "请先配置产出表";
}

export function OutputSyncModal({ projectId, project: suppliedProject, dates, onClose, onSaved, onDenied }: {
  projectId: number; project?: Schema["OutputProjectDetail"]; dates: [string, string];
  onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const { message } = App.useApp();
  const state = useResource(useCallback((signal: AbortSignal) => suppliedProject ? Promise.resolve(suppliedProject) : outputApi.project(projectId, signal), [projectId, suppliedProject]));
  useEffect(() => {
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, onClose);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, onClose);
  }, [onClose]);
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  const project = suppliedProject || state.data;
  const blocked = project ? syncUnavailableReason(project) : "";
  return <Modal title="同步产出" open footer={null} destroyOnHidden width={560}
    style={{ top: 24, maxWidth: "calc(100vw - 32px)" }}
    styles={{ body: { maxHeight: "calc(100dvh - 160px)", overflowY: "auto" } }} onCancel={onClose}>
    {!project ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Alert type="info" title={`${project.project_code} · ${project.project_name}`} style={{ marginBottom: 16 }} />
      {blocked ? <Alert type="info" title={blocked} /> : <OutputSyncForm project={project}
        defaultDates={dates}
        onDenied={onDenied} onRefresh={() => { onClose(); onSaved(); }} onAccepted={job => {
          refreshTodos();
          void message.success(job.status === "PENDING_APPROVAL" ? "补采申请已提交，等待审核" : "同步任务已受理，完成后更新统计");
          onSaved();
        }} />}
    </>}
  </Modal>;
}
