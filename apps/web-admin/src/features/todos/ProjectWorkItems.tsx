import { useCallback, useState } from "react";
import { Button, Table, Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { startupApi } from "../projects/startupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { handoffFailureMessage } from "../settlement/handoffMessage";

type Row = Schema["ProjectWorkItemOut"];

export function ProjectWorkItems({ navigate, pendingStartup = false }: { navigate: (path: string) => void; pendingStartup?: boolean }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => startupApi.work((page - 1) * 20, signal, pendingStartup, pendingStartup ? {} : { category: "PROJECT" }), [page, pendingStartup]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>
    {pendingStartup && <Typography.Title level={4}>启动资料待办</Typography.Title>}
    <Typography.Paragraph type="secondary">资料、状态维护及异常事项在对应业务处理成功后自动完成。</Typography.Paragraph>
    <Table rowKey="id" dataSource={state.data.items.filter(row => !row.acceptance_task)} scroll={{ x: 900 }}
      pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
      columns={[
        { title: "项目编号", dataIndex: "project_code" },
        { title: "项目", dataIndex: "project_name" },
        { title: "事项", dataIndex: "title" },
        { title: "状态", render: (_, row: Row) => <ValueTag label={row.status === "DONE" ? "已完成" : "待处理"} /> },
        { title: "原因", render: (_, row: Row) => row.error_code ? handoffFailureMessage(row.error_code, "财务交接未完成") : "—" },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "完成时间", dataIndex: "completed_at", render: formatDateTime },
        { title: "操作", render: (_, row: Row) => <Button type="link" onClick={() => navigate(row.target_url)}>{row.status === "DONE" ? "查看记录" : pendingStartup ? "去填写" : "前往处理"}</Button> },
      ]} />
  </>;
}
