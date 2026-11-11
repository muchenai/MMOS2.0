import { useCallback, useState } from "react";
import { Button, Table, Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { startupApi } from "../projects/startupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { handoffFailureMessage } from "../settlement/handoffMessage";
import { useTodoPageRange, useTodoPagination } from "./useTodoView";

type Row = Schema["ProjectWorkItemOut"];

export function ProjectWorkItems({ navigate, pendingStartup = false, compact = false }: { navigate: (path: string) => void; pendingStartup?: boolean; compact?: boolean }) {
  const [page, setPage] = useState(1);
  const paging = useTodoPagination(`work.${pendingStartup ? 'startup' : 'all'}`, compact);
  const offset = compact ? paging.offset : (page - 1) * 20;
  const limit = compact ? paging.pageSize : 20;
  const state = useResource(useCallback((signal: AbortSignal) => startupApi.work(offset, signal, pendingStartup, pendingStartup ? {} : { category: "PROJECT" }, limit), [offset, pendingStartup, limit]), { refreshOnPermissionsChanged: true });
  useTodoPageRange(state.data?.count, paging, compact);

  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>
    {!compact && pendingStartup && <Typography.Title level={4}>项目资料待办</Typography.Title>}
    {compact ? <div className="todo-list-toolbar"><span>业务处理成功后自动完成<span className="todo-total">共 {state.data.count} 项</span></span><Button type="text" onClick={state.reload}>刷新</Button></div> : <Typography.Paragraph type="secondary">资料、状态维护及异常事项在对应业务处理成功后自动完成。</Typography.Paragraph>}
    <Table className={compact ? 'todo-table' : undefined} rowKey="id" dataSource={state.data.items.filter(row => !row.acceptance_task)} scroll={{ x: 900 }}
      pagination={compact ? { ...paging.pagination, total: state.data.count } : { current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
      columns={[
        ...(!compact ? [{ title: "项目编号", dataIndex: "project_code" }] : []),
        { title: "项目", dataIndex: "project_name", render: (value: string, row: Row) => compact ? <div><span className="todo-subject-title" title={value}>{value}</span><span className="todo-muted">{row.project_code}</span></div> : value },
        { title: "事项", dataIndex: "title" },
        { title: "状态", render: (_, row: Row) => <ValueTag label={row.status === "DONE" ? "已完成" : row.status === "RETIRED" ? "已停用" : "待处理"} /> },
        { title: compact ? "摘要" : "原因", render: (_, row: Row) => row.error_code ? handoffFailureMessage(row.error_code, "财务交接未完成") : "—" },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "完成时间", dataIndex: "completed_at", render: formatDateTime },
        { title: "操作", render: (_, row: Row) => <Button type="link" onClick={() => navigate(row.target_url ?? "/projects")}>{row.status === "DONE" ? "查看记录" : pendingStartup ? "去填写" : "前往处理"}</Button> },
      ]} />
  </>;
}
