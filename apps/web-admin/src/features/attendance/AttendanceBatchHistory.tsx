import { useCallback, useEffect, useState } from "react";
import { Button, Table } from "antd";
import { DetailPageHeader } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { attendanceApi } from "./api";
import { batchStatus } from "./presentation";
import { useRevisionReload } from "./useRevisionReload";
export function AttendanceBatchListPage({
  navigate,
  embedded = false,
  revision = 0,
}: {
  navigate: (path: string) => void;
  /** Rendered as a tab of the attendance shell, which owns the title and refresh. */
  embedded?: boolean;
  revision?: number;
}) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.batches((page - 1) * 20, signal),
      [page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const reload = state.reload;
  useRevisionReload(revision, reload);
  useEffect(() => {
    const clear = () => reload();
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, [reload]);
  return (
    <section
      className={
        embedded
          ? "attendance-batch-history attendance-batch-history-embedded"
          : "attendance-batch-history erp-workspace"
      }
    >
      {!embedded && (
        <DetailPageHeader
          title="整表导入批次"
          back={{
            label: "返回出勤提报",
            onClick: () => navigate("/attendance"),
          }}
        />
      )}
      {!state.data ? (
        <ResourceState error={state.error} reload={reload} />
      ) : (
        <Table
          sticky
          size="small"
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 850 }}
          locale={{ emptyText: "暂无整表导入批次" }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            { title: "批次", dataIndex: "id" },
            { title: "统计月", dataIndex: "month" },
            {
              title: "创建时间",
              dataIndex: "created_at",
              render: formatDateTime,
            },
            {
              title: "人数 / 源表行数",
              render: (_, row) =>
                `${row.person_count} 人 / ${row.row_count} 行`,
            },
            { title: "异常行", dataIndex: "error_count" },
            { title: "状态", dataIndex: "status", render: batchStatus },
            {
              title: "操作",
              render: (_, row) => (
                <Button
                  type="link"
                  size="small"
                  onClick={() => navigate(`/attendance/batches/${row.id}`)}
                >
                  查看详情
                </Button>
              ),
            },
          ]}
        />
      )}
    </section>
  );
}

export const AttendanceBatchHistory = AttendanceBatchListPage;
