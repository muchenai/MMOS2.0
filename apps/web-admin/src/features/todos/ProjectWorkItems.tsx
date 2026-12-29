import { useCallback, useEffect, useState } from "react";
import { Button, Empty, Select, Space, Table, Typography } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { ValueTag, clickableRow, type ValueTone } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { startupApi } from "../projects/startupApi";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { handoffFailureMessage } from "../settlement/handoffMessage";
import { TODO_CHANGED } from "./api";
import { useTodoPageRange, useTodoPagination } from "./useTodoView";

type Row = Schema["ProjectWorkItemOut"];
type WorkMode = "PENDING" | "ALL" | "STARTUP";

const WORK_KIND_OPTIONS: Record<WorkMode, { value: string; label: string }[]> = {
  STARTUP: [
    { value: "STARTUP_MANAGEMENT", label: "补齐项目管理表" },
    { value: "OUTPUT_REPAIR", label: "修复产出来源" },
    { value: "TRIAL_OUTPUT", label: "试标产出表" },
  ],
  PENDING: [
    { value: "STARTUP_MANAGEMENT", label: "补齐项目管理表" },
    { value: "OUTPUT_REPAIR", label: "修复产出来源" },
    { value: "TRIAL_OUTPUT", label: "试标产出表" },
    { value: "PERSONNEL_COORDINATE", label: "人员归属/产出协调" },
  ],
  ALL: [
    { value: "STARTUP_MANAGEMENT", label: "补齐项目管理表" },
    { value: "STARTUP_OUTPUT", label: "启动产出表" },
    { value: "OUTPUT_REPAIR", label: "修复产出来源" },
    { value: "TRIAL_OUTPUT", label: "试标产出表" },
    { value: "TRIAL_REVIEW", label: "试标核对" },
    { value: "PERSONNEL_COORDINATE", label: "人员归属/产出协调" },
    { value: "ACCEPTANCE_GROUP_EXCEPTION", label: "财务交接异常" },
    { value: "MONTHLY_MAINTENANCE", label: "月度维护提醒" },
    { value: "OUTPUT_INACTIVITY", label: "产出不活跃提醒" },
  ],
};

function workStatusMeta(status: string | null | undefined): { label: string; tone: ValueTone } {
  if (status === "DONE") return { label: "已完成", tone: "success" };
  if (status === "RETIRED") return { label: "已停用", tone: "neutral" };
  return { label: "待处理", tone: "attention" };
}

export function ProjectWorkItems({
  navigate,
  pendingStartup = false,
  mode,
  compact = false,
}: {
  navigate: (path: string) => void;
  pendingStartup?: boolean;
  mode?: WorkMode;
  compact?: boolean;
}) {
  const effectiveMode: WorkMode = mode ?? (pendingStartup ? "STARTUP" : "ALL");
  const isStartup = effectiveMode === "STARTUP";
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const paging = useTodoPagination(`work.${effectiveMode.toLowerCase()}`, compact);
  const offset = compact ? paging.offset : (page - 1) * 20;
  const limit = compact ? paging.pageSize : 20;
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => {
        const filters = {
          ...(isStartup
            ? {}
            : effectiveMode === "PENDING"
              ? { category: "PROJECT_PENDING" as const, exclude_acceptance_task: true }
              : { category: "PROJECT" as const }),
          ...(search ? { search } : {}),
          ...(kind ? { kind } : {}),
        };
        return startupApi.work(offset, signal, isStartup, filters, limit);
      },
      [offset, isStartup, effectiveMode, search, kind, limit],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const { reload } = state;
  useEffect(() => {
    window.addEventListener(TODO_CHANGED, reload);
    return () => window.removeEventListener(TODO_CHANGED, reload);
  }, [reload]);
  useTodoPageRange(state.data?.count, paging, compact);

  const resetPage = () => {
    if (compact) paging.pagination.onChange(1, paging.pageSize);
    else setPage(1);
  };
  const hasFilters = search !== "" || kind !== "";
  const clearFilters = () => {
    setSearch("");
    setKind("");
    resetPage();
  };

  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const description = effectiveMode === "PENDING"
    ? "待处理的个人启动资料与人员协调事项"
    : isStartup
      ? "待补齐的项目启动资料与产出来源"
      : "业务处理成功后自动完成";
  return <>
    {!compact && isStartup && <Typography.Title level={4}>项目资料待办</Typography.Title>}
    {compact ? <div className="todo-list-toolbar">
      <span>{description}<span className="todo-total">共 {state.data.count} 项</span></span>
      <Space wrap className="todo-toolbar-filters">
        <ControlledSearchInput
          value={search}
          aria-label="搜索项目事项"
          placeholder="搜索项目名称、编号或事项"
          style={{ width: 220 }}
          onSearch={next => { setSearch(next); resetPage(); }}
        />
        <Select
          aria-label="筛选项目事项类型"
          placeholder="全部类型"
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: 168 }}
          value={kind || undefined}
          options={WORK_KIND_OPTIONS[effectiveMode]}
          onChange={value => { setKind(value ?? ""); resetPage(); }}
        />
        {hasFilters && <Button onClick={clearFilters}>清除条件</Button>}
        <Button type="text" icon={<ReloadOutlined />} onClick={state.reload} disabled={state.loading}>刷新</Button>
      </Space>
    </div> : null}
    <Table className={compact ? 'todo-table' : undefined} rowKey="id" dataSource={state.data.items}
      onRow={row => clickableRow(() => navigate(row.target_url ?? "/projects"))}
      scroll={{ x: 900 }}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={hasFilters ? "没有符合筛选条件的项目事项" : "暂无项目事项"} /> }}
      pagination={compact ? { ...paging.pagination, total: state.data.count } : { current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
      columns={[
        ...(!compact ? [{ title: "项目编号", dataIndex: "project_code" }] : []),
        { title: "项目", dataIndex: "project_name", render: (value: string, row: Row) => compact ? <div><span className="todo-subject-title" title={value}>{value}</span><span className="todo-muted">{row.project_code}</span></div> : value },
        { title: "事项", dataIndex: "title" },
        { title: "状态", render: (_, row: Row) => { const meta = workStatusMeta(row.status); return <ValueTag label={meta.label} tone={meta.tone} />; } },
        { title: compact ? "摘要" : "原因", render: (_, row: Row) => row.error_code ? handoffFailureMessage(row.error_code, "财务交接未完成") : "—" },
        { title: "生成时间", dataIndex: "created_at", render: formatDateTime },
        { title: "完成时间", dataIndex: "completed_at", render: formatDateTime },
        { title: "操作", render: (_, row: Row) => <Button type="link" onClick={event => { event.stopPropagation(); navigate(row.target_url ?? "/projects"); }}>{row.status === "DONE" ? "查看记录" : isStartup ? "去填写" : "前往处理"}</Button> },
      ]} />
  </>;
}
