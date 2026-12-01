import { useCallback, useEffect, useState } from "react";
import { Button, Table } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { monthQueryId, setMonthQuery } from "./navigation";
import { monthApi } from "./api";
import { monthStatus } from "./presentation";
export function MonthHistory({
  monthId,
  navigate,
}: {
  monthId: number;
  navigate: (path: string) => void;
}) {
  const [page, setPage] = useState(() => Math.min(monthQueryId("history_page") || 1, 1000000));
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.history(monthId, (page - 1) * 20, signal),
      [monthId, page],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  const reload = state.reload;
  useEffect(() => {
    if (state.loading || state.error || !state.data?.items.some((item) => ["QUEUED", "RUNNING"].includes(item.status))) return;
    const timer = window.setTimeout(state.reload, 2000);
    return () => window.clearTimeout(timer);
  }, [state.data, state.loading, state.error, state.reload]);
  useEffect(() => {
    window.addEventListener("focus", reload);
    return () => window.removeEventListener("focus", reload);
  }, [reload]);
  return !state.data ? (
    <ResourceState error={state.error} reload={state.reload} />
  ) : (
    <Table
      sticky
      size="small"
      rowKey="id"
      dataSource={state.data.items}
      scroll={{ x: 850 }}
      pagination={{
        current: page,
        pageSize: 20,
        total: state.data.total,
        showSizeChanger: false,
        onChange: (value) => { setPage(value); setMonthQuery({ history_page: value }); },
      }}
      columns={[
        { title: "提交编号", dataIndex: "id" },
        { title: "实际操作人", dataIndex: "actor_name" },
        {
          title: "提交时间",
          dataIndex: "submitted_at",
          render: formatDateTime,
        },
        {
          title: "方式",
          dataIndex: "kind",
          render: (value: string) =>
            value === "ONLINE"
              ? "飞书表格导入"
              : value === "ROW_EDIT"
                ? "单条修改"
                : "手工填报",
        },
        { title: "状态", render: (_, row) => row.is_replaced ? "已替代" : monthStatus(row.status) },
        {
          title: "有效/异常",
          render: (_, row) => `${row.valid_count}/${row.error_count}`,
        },
        {
          title: "时限",
          dataIndex: "late",
          render: (value: boolean) => (value ? "逾期" : "按时"),
        },
        {
          title: "操作",
          render: (_, row) => (
            <Button
              type="link"
              size="small"
              onClick={() => navigate(`/attendance/month-changes/${row.id}${window.location.search}`)}
            >
              查看详情
            </Button>
          ),
        },
      ]}
    />
  );
}
