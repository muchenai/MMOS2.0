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
    dataSource={state.data} scroll={{ x: 1080 }} locale={{ emptyText: "暂无项目人员" }} columns={[
      { title: "员工编号", dataIndex: "employee_no", width: 160, render: (value: string) => value || "—" },
      { title: "姓名", dataIndex: "name", width: 160 },
      { title: "职位", dataIndex: "position", width: 180, render: (value: string) => value || "—" },
      { title: "项目角色", dataIndex: "roles", width: 140, render: (roles: string[]) => roles.length ? roles.map(role => <Tag key={role}>{role}</Tag>) : "—" },
      { title: "来源", dataIndex: "sources", width: 170, render: (sources?: string[]) => sources?.length ? sources.map(source => <Tag key={source}>{source}</Tag>) : "—" },
      { title: "产出工作类型", dataIndex: "work_types", width: 150, render: (values?: string[]) => values?.join("、") || "—" },
      { title: "首次参与日期", dataIndex: "first_work_date", width: 130, render: (value?: string | null) => value || "—" },
      { title: "最近参与日期", dataIndex: "last_work_date", width: 130, render: (value?: string | null) => value || "—" },
    ]} />;
}
