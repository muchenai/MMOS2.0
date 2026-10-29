import { useCallback } from "react";
import { Alert, Button, Card, Space, Typography } from "antd";
import { erpApi } from "../../shared/api/client";
import { result } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

const actions: Record<string, string> = { PAUSE: "项目暂停", RESUME: "手动恢复", STAGE_DELIVER: "阶段交付", FINAL_DELIVER: "最终交付", CONFIRM_OPERATING: "确认仍进行中" };
const failures: Record<string, string> = {
  MAINTENANCE_NOTICE: "状态维护已保存，暂停通知暂未送达。",
  MAINTENANCE_WORK: "状态维护已保存，当月维护事项暂未更新。",
  OUTPUT_CHECK: "产出已保存，项目状态检查暂未完成。",
};

export function ProjectMaintenance({ projectId, projectVersion, onChanged, onDenied }: {
  projectId: number; projectVersion: number; onChanged: () => void; onDenied: (error: Error) => void;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => {
    void projectVersion;
    return result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/maintenance", { params: { path: { project_id: projectId } }, signal }));
  }, [projectId, projectVersion]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(error => { state.deny(error); onDenied(error); });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const rows = state.data.items.filter(row => row.kind === "MAINTENANCE" || row.kind === "OUTPUT_RECOVERY" || row.status === "FAILED");
  if (!rows.length) return null;
  return <Card title="状态维护记录" size="small" style={{ marginBottom: 16 }}>
    <Space orientation="vertical" style={{ width: "100%" }}>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {rows.map(row => <div key={row.id}>
        {row.status === "FAILED" ? <Space wrap>
          <Alert type="warning" showIcon title={failures[row.kind] ?? "后续处理暂未完成。"} />
          {row.can_retry && <Button loading={mutation.pending} onClick={() => void mutation.run(() => result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/maintenance/{event_id}/retry", { params: { path: { project_id: projectId, event_id: row.id } } })), () => { state.reload(); onChanged(); })}>重试处理</Button>}
        </Space> : <>
          <Typography.Text strong>{row.kind === "OUTPUT_RECOVERY" ? "有效产出自动恢复" : actions[String(row.payload.action)] ?? "状态维护"}</Typography.Text>
          <Typography.Text type="secondary"> · {row.actor_name} · {String(row.payload.business_date ?? row.created_at.slice(0, 10))}</Typography.Text>
          {row.payload.reason ? <div>{String(row.payload.reason)}</div> : null}
          {row.kind === "OUTPUT_RECOVERY" && <div>产出业务日期：{String(row.payload.business_date)}；来源：{String(row.payload.logical_source_id)}</div>}
        </>}
      </div>)}
    </Space>
  </Card>;
}
