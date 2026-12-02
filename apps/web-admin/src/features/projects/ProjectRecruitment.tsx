import { useCallback } from "react";
import { Card, Table, Tag, Typography } from "antd";
import { erpApi } from "../../shared/api/client";
import { result } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

export function ProjectRecruitment({ projectId }: { projectId: number }) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    "/api/v1/annotation-projects/projects/{project_id}/recruitment-demands",
    { params: { path: { project_id: projectId } }, signal },
  )), [projectId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Card size="small">
    <Table rowKey="demand_id" size="small" pagination={false} dataSource={state.data} columns={[
      { title: "需求", dataIndex: "requirement_text", render: (value: string) => <Typography.Text>{value}</Typography.Text> },
      { title: "人数", dataIndex: "headcount" },
      { title: "已到位", dataIndex: "confirmed_count" },
      { title: "投递", dataIndex: "dispatch_status", render: (value: string) => <Tag>{value === "NOT_CONFIGURED" ? "未配置" : value === "FAILED" ? "失败" : value === "SENT" ? "已发送" : value === "SENDING" ? "发送中" : "待发送"}</Tag> },
    ]} />
  </Card>;
}
