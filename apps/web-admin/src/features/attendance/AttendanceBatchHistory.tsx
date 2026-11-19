import { useCallback, useEffect, useState } from "react";
import { Button, Drawer, Table } from "antd";
import { useResource } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { attendanceApi } from "./api";
import { AttendanceBatchDetail } from "./AttendanceBatchDetail";
import { batchStatus } from "./presentation";
export function AttendanceBatchHistory({
  revision,
  navigate,
  confirmed,
}: {
  revision: number;
  navigate: (path: string) => void;
  confirmed: () => void;
}) {
  const [page, setPage] = useState(1),
    [selected, setSelected] = useState<number>();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.batches((page - 1) * 20, signal),
      [page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const reload = state.reload;
  useEffect(() => {
    if (revision) reload();
  }, [revision, reload]);
  useEffect(() => {
    const clear = () => setSelected(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  return (
    <section className="attendance-batch-history">
      <h3>我的整表批次</h3>
      {!state.data ? (
        <ResourceState error={state.error} reload={reload} />
      ) : (
        <Table
          sticky
          size="small"
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 850 }}
          locale={{ emptyText: "暂无整表批次，可从提交出勤开始解析" }}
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
                <Button onClick={() => setSelected(row.id)}>查看批次</Button>
              ),
            },
          ]}
        />
      )}
      {selected !== undefined && (
        <Drawer
          title="整表批次详情"
          open
          width={1150}
          styles={{ wrapper: { maxWidth: "100vw" } }}
          destroyOnHidden
          onClose={() => setSelected(undefined)}
        >
          <AttendanceBatchDetail
            key={selected}
            id={selected}
            navigate={navigate}
            onConfirmed={() => {
              reload();
              confirmed();
            }}
            onDenied={(error) => {
              setSelected(undefined);
              state.deny(error);
            }}
          />
        </Drawer>
      )}
    </section>
  );
}
