import { useCallback } from "react";
import { Button, Card, Table, Tag, Typography } from "antd";
import { RecruitmentEntry } from "../recruitment/RecruitmentEntry";
import { erpApi } from "../../shared/api/client";
import { result } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

export function ProjectRecruitment({ projectId, canEdit, canRetry = canEdit, operating, historyOnly = false }: {
  historyOnly?: boolean; projectId: number; canEdit: boolean; canRetry?: boolean; operating: boolean;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    "/api/v1/annotation-projects/projects/{project_id}/recruitment-demands",
    { params: { path: { project_id: projectId } }, signal },
  )), [projectId]));
  const mutation = useMutation(state.deny);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Card title={historyOnly ? undefined : "执行招聘"} size="small" >

    {!historyOnly && <RecruitmentEntry source="PROJECT" projectId={projectId} />}
    <Table rowKey="demand_id" size="small" pagination={false} dataSource={state.data} columns={[
      { title: "需求", dataIndex: "requirement_text", render: (value: string) => <Typography.Text>{value}</Typography.Text> },
      { title: "人数", dataIndex: "headcount" },
      { title: "已到位", dataIndex: "confirmed_count" },
      { title: "投递", dataIndex: "dispatch_status", render: (value: string) => <Tag>{value === "NOT_CONFIGURED" ? "未配置" : value === "FAILED" ? "失败" : value === "SENT" ? "已发送" : value === "SENDING" ? "发送中" : "待发送"}</Tag> },
      { title: "操作", key: "action", render: (_, row) => row.can_retry && canRetry && operating ? <Button loading={mutation.pending} onClick={() => void mutation.run(() => result(erpApi.POST(
        "/api/v1/annotation-projects/projects/{project_id}/recruitment-demands/{demand_id}/retry",
        { params: { path: { project_id: projectId, demand_id: row.demand_id } } },
      )), state.reload)}>重试</Button> : null },
    ]} />
  </Card>;
}
