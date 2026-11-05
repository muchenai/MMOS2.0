import { useCallback, useState } from "react";
import { Button, Table } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { monthApi } from "./api";
import { monthStatus } from "./presentation";
export function MonthHistory({
  monthId,
  navigate,
}: {
  monthId: number;
  navigate: (path: string) => void;
}) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.history(monthId, (page - 1) * 20, signal),
      [monthId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  return !state.data ? (
    <ResourceState error={state.error} reload={state.reload} />
  ) : (
    <Table
      size="small"
      rowKey="id"
      dataSource={state.data.items}
      scroll={{ x: 850 }}
      pagination={{
        current: page,
        pageSize: 20,
        total: state.data.total,
        showSizeChanger: false,
        onChange: setPage,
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
        { title: "状态", dataIndex: "status", render: monthStatus },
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
              size="small"
              onClick={() => navigate(`/attendance/month-changes/${row.id}`)}
            >
              查看变更
            </Button>
          ),
        },
      ]}
    />
  );
}
