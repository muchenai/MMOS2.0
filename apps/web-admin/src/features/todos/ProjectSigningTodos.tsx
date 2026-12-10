import { useCallback, useEffect, useState } from "react";
import { Button, Empty, Select, Space, Table } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { ValueTag, clickableRow, type ValueTone } from "@mmos/ui";
import { signingApi } from "../projects/signingApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { TODO_CHANGED } from "./api";
import { useTodoPageRange, useTodoPagination } from "./useTodoView";

type SigningStatus = "OPEN" | "DONE" | "CANCELLED";
const SIGNING_STATUS_OPTIONS: { value: SigningStatus; label: string }[] = [
  { value: "OPEN", label: "待签单" },
  { value: "DONE", label: "已完成" },
  { value: "CANCELLED", label: "已取消" },
];
const SIGNING_STATUS_META: Record<SigningStatus, { label: string; tone: ValueTone }> = {
  OPEN: { label: "待签单", tone: "attention" },
  DONE: { label: "已完成", tone: "success" },
  CANCELLED: { label: "已取消", tone: "neutral" },
};

export function ProjectSigningTodos({ navigate }: { navigate: (path: string) => void }) {
  const paging = useTodoPagination('signing');
  const { offset, pageSize, pagination } = paging;
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<SigningStatus>("OPEN");
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => signingApi.todos(offset, signal, pageSize, { status, search }),
      [offset, pageSize, status, search],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useTodoPageRange(state.data?.count, paging);
  useEffect(() => {
    window.addEventListener(TODO_CHANGED, state.reload);
    return () => window.removeEventListener(TODO_CHANGED, state.reload);
  }, [state.reload]);
  const hasFilters = search !== "" || status !== "OPEN";
  const clearFilters = () => {
    setSearch("");
    setStatus("OPEN");
    pagination.onChange(1, pageSize);
  };
  return <section aria-label="签单待办">
    <div className="todo-list-toolbar">
      <span>签单待办{state.data && <span className="todo-total">共 {state.data.count} 项</span>}</span>
      <Space wrap className="todo-toolbar-filters">
        <ControlledSearchInput
          value={search}
          aria-label="搜索签单待办"
          placeholder="搜索项目、客户或PM"
          style={{ width: 220 }}
          onSearch={next => { setSearch(next); pagination.onChange(1, pageSize); }}
        />
        <Select<SigningStatus>
          aria-label="筛选签单状态"
          style={{ width: 120 }}
          value={status}
          options={SIGNING_STATUS_OPTIONS}
          onChange={value => { setStatus(value); pagination.onChange(1, pageSize); }}
        />
        {hasFilters && <Button onClick={clearFilters}>清除条件</Button>}
        <Button type="text" icon={<ReloadOutlined />} onClick={state.reload} disabled={state.loading}>刷新</Button>
      </Space>
    </div>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table
      className="todo-table" rowKey="id" dataSource={state.data.items}
      onRow={row => clickableRow(() => navigate(row.target_url))}
      scroll={{ x: 760 }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={hasFilters ? "没有符合筛选条件的签单待办" : "暂无签单待办"} /> }}
      pagination={{ ...pagination, total: state.data.count }} columns={[
        { title: "项目", dataIndex: "project_name", render: (value: string, row) => <div><span className="todo-subject-title" title={value}>{value}</span><span className="todo-muted">{row.project_code}</span></div> },
        { title: "客户", dataIndex: "customer_name" }, { title: "PM", dataIndex: "pm_name" },
        { title: "状态", render: (_, row) => { const meta = SIGNING_STATUS_META[row.status]; return <ValueTag label={meta.label} tone={meta.tone} />; } },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "操作", render: (_, row) => <Button type="link" onClick={event => { event.stopPropagation(); navigate(row.target_url); }}>{row.status === "OPEN" ? "填写签单" : "查看签单"}</Button> },
      ]} />}
  </section>;
}
