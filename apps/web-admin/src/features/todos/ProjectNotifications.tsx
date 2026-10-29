import { useCallback, useState } from "react";
import { Alert, Button, Space, Table } from "antd";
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
    <span className="todo-muted">{state.data.unread_count} 条未读通知</span>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Table className="todo-notice-list" onRow={(row) => clickableRow(() => navigate(`/projects/${row.project_id}`))} rowKey="id" dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, onChange: setPage, showSizeChanger: false }} columns={[
      { title: "通知", render: (_, row) => <><div className="todo-notice-heading">{!row.is_read && <span className="todo-unread" aria-label="未读" />}{row.event === "QUOTE_READY" ? "报价完成，准备启动" : row.event === "PAUSE" ? "项目暂停" : "恢复执行"}</div><div className="todo-subject-title">{row.project_name}</div><div className="todo-notice-reason">{row.reason || "未填写原因"}</div><div className="todo-notice-meta"><span>{row.actor_name || "系统"}</span><time>{formatDateTime(row.created_at)}</time><span>{row.is_read ? "已读" : "未读"}</span></div><Space wrap><Button type="link" onClick={event => { event.stopPropagation(); navigate(`/projects/${row.project_id}`); }}>查看项目</Button>{!row.is_read && <Button type="text" loading={mutation.pending} onClick={event => { event.stopPropagation(); void mutation.run(() => result(erpApi.POST("/api/v1/annotation-projects/project-notifications/{notification_id}/read", { params: { path: { notification_id: row.id } } })), state.reload); }}>标记已读</Button>}</Space></> },

    ]} />
  </Space>;
}
export function ProjectNotifications({ navigate }: { navigate: (path: string) => void }) {
  const permissions = useResource(useCallback((signal: AbortSignal) => api.capabilities(signal), []), { refreshOnPermissionsChanged: true });
  if (!permissions.data) return <ResourceState error={permissions.error} reload={permissions.reload} />;
  return (permissions.data.can_view_own_project_notifications || (permissions.data.permissions_mode === "LEGACY" ? permissions.data.manage_all_projects : permissions.data.operations?.["annotation.view_project_notifications"])) ? <NotificationTable navigate={navigate} /> : <Alert type="info" title="暂无项目通知查看权限。" />;
}
import { clickableRow } from "@mmos/ui";
