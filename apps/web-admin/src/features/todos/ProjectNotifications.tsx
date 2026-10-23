import { useCallback, useState } from "react";
import { Alert, Button, Space, Table, Tag } from "antd";
import { erpApi } from "../../shared/api/client";
import { api, result } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";

function NotificationTable({ navigate }: { navigate: (path: string) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/project-notifications", { params: { query: { offset: (page - 1) * 20, limit: 20 } }, signal })), [page]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <span>{state.data.unread_count} 条未读通知</span>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Table onRow={(row) => clickableRow(() => navigate(`/projects/${row.project_id}`))} rowKey="id" dataSource={state.data.items} scroll={{ x: 700 }} pagination={{ current: page, pageSize: 20, total: state.data.count, onChange: setPage, showSizeChanger: false }} columns={[
      { title: "项目", dataIndex: "project_name" },
      { title: "事项", render: (_, row) => row.event === "QUOTE_READY" ? "报价完成，准备启动" : row.event === "PAUSE" ? "项目暂停" : "恢复执行" },
      { title: "原因", dataIndex: "reason" },
      { title: "操作人", dataIndex: "actor_name" },
      { title: "时间", dataIndex: "created_at", render: formatDateTime },
      { title: "状态", render: (_, row) => <Tag color={row.is_read ? undefined : "blue"}>{row.is_read ? "已读" : "未读"}</Tag> },
      { title: "操作", render: (_, row) => <Space><Button onClick={() => navigate(`/projects/${row.project_id}`)}>查看项目</Button>{!row.is_read && <Button loading={mutation.pending} onClick={() => void mutation.run(() => result(erpApi.POST("/api/v1/annotation-projects/project-notifications/{notification_id}/read", { params: { path: { notification_id: row.id } } })), state.reload)}>标记已读</Button>}</Space> },
    ]} />
  </Space>;
}
export function ProjectNotifications({ navigate }: { navigate: (path: string) => void }) {
  const permissions = useResource(useCallback((signal: AbortSignal) => api.capabilities(signal), []), { refreshOnPermissionsChanged: true });
  if (!permissions.data) return <ResourceState error={permissions.error} reload={permissions.reload} />;
  return (permissions.data.can_view_own_project_notifications || (permissions.data.permissions_mode === "LEGACY" ? permissions.data.manage_all_projects : permissions.data.operations?.["annotation.view_project_notifications"])) ? <NotificationTable navigate={navigate} /> : <Alert type="info" title="暂无项目通知查看权限。" />;
}
import { clickableRow } from "@mmos/ui";
