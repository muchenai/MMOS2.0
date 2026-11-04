import { useCallback, useEffect, useState } from "react";
import { Button, Space, Table, Typography } from "antd";
import { api, ApiError, type Schema } from "../api";
import { ResourceState } from "../ResourceState";
import { useResource } from "../useResource";
import { EnumTag } from "../../../shared/presentation/EnumTag";

type Child = Schema["ProjectChildOut"];

export function ProjectChildren({ projectId, navigate, onDenied }: { projectId: number; navigate: (path: string) => void; onDenied: (error: Error) => void }) {
  const [offset, setOffset] = useState(0);
  const state = useResource(useCallback((signal: AbortSignal) => api.projectChildren(projectId, { offset, limit: 20 }, signal), [projectId, offset]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  return <section aria-label="关联子项目">
    <Typography.Title level={5}>关联子项目</Typography.Title>
    {!state.data || state.error ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Table<Child> size="small" rowKey="project_id" dataSource={state.data.items} pagination={false} scroll={{ x: 760 }} locale={{ emptyText: "暂无可查看的子项目" }} columns={[
        { title: "项目编号", dataIndex: "project_code", width: 140 },
        { title: "项目名称", dataIndex: "project_name", width: 260, render: (name: string) => <span style={{ overflowWrap: "anywhere" }}>{name}</span> },
        { title: "PM", dataIndex: "pm_name", width: 100 },
        { title: "状态", dataIndex: "status", width: 110, render: (status: Child["status"]) => <EnumTag domain="project" value={status} /> },
        { title: "起始日期", dataIndex: "started_on", width: 120, render: (date: string | null) => date ?? "—" },
        { title: "操作", key: "actions", width: 70, render: (_, row) => <Button type="link" onClick={() => navigate(`/projects/${row.project_id}`)}>查看</Button> },
      ]} />
      <Space wrap style={{ marginTop: 12 }}>
        <Typography.Text type="secondary">可查看共 {state.data.count} 个 · 第 {Math.floor(offset / 20) + 1} 页</Typography.Text>
        <Button aria-label="上一页子项目" disabled={offset === 0 || state.loading} onClick={() => { setOffset(Math.max(0, offset - 20)); state.reload(); }}>上一页</Button>
        <Button aria-label="下一页子项目" disabled={offset + 20 >= state.data.count || state.loading} onClick={() => { setOffset(offset + 20); state.reload(); }}>下一页</Button>
      </Space>
    </>}
  </section>;
}
