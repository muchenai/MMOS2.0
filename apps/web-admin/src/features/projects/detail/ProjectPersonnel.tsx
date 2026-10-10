import { useCallback, useEffect } from "react";
import { Table, Tag } from "antd";
import { api, ApiError, type Schema } from "../api";
import { useResource } from "../useResource";
import { ResourceState } from "../ResourceState";

export function ProjectPersonnel({ projectId, onDenied }: { projectId: number; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.projectPersonnel(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Table<Schema["ProjectPersonnelOut"]> bordered rowKey="key" size="small" pagination={false}
    dataSource={state.data} scroll={{ x: 600 }} locale={{ emptyText: "暂无当前项目人员" }} columns={[
      { title: "员工编号", dataIndex: "employee_no", width: 160, render: (value: string) => value || "—" },
      { title: "姓名", dataIndex: "name", width: 160 },
      { title: "职位", dataIndex: "position", width: 180, render: (value: string) => value || "—" },
      { title: "岗位", dataIndex: "roles", render: (roles: string[]) => roles.map(role => <Tag key={role}>{role}</Tag>) },
    ]} />;
}
