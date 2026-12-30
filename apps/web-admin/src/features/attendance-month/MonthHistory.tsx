import { useCallback, useContext, useEffect, useState } from "react";
import { Button, Table } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { PilotNavigationContext } from "../../shared/navigation/pilotNavigation";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import {
  monthQueryId,
  parsePositiveMonthId,
  resolveAttendanceSnapshot,
  setMonthQuery,
  syncAttendanceStoreFromUrl,
} from "./navigation";
import { monthApi } from "./api";
import { monthChangeKind, monthStatus } from "./presentation";
export function MonthHistory({
  monthId,
  navigate,
}: {
  monthId: number;
  navigate: (path: string) => void;
}) {
  const store = useContext(PilotNavigationContext)?.store ?? null;
  const [initialSnapshot] = useState(() => resolveAttendanceSnapshot(store));
  const [page, setPage] = useState(() =>
    Math.min(parsePositiveMonthId(initialSnapshot.params.history_page) || 1, 1000000),
  );
  useEffect(() => {
    if (!store) return;
    if (initialSnapshot.explicit) {
      syncAttendanceStoreFromUrl(store);
    } else if (Object.keys(initialSnapshot.params).length > 0) {
      setMonthQuery(initialSnapshot.params, store);
    }
  }, [initialSnapshot, store]);
  useEffect(() => {
    const onPopState = () => {
      setPage(Math.min(monthQueryId("history_page") || 1, 1000000));
      syncAttendanceStoreFromUrl(store);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [store]);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.history(monthId, (page - 1) * 20, signal),
      [monthId, page],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  const changePage = useCallback(
    (nextPage: number) => {
      setPage(nextPage);
      setMonthQuery({ history_page: nextPage }, store);
    },
    [store],
  );
  useClampPage(state.data?.total, page, 20, changePage);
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
        onChange: changePage,
      }}
      columns={[
        { title: "提交编号", dataIndex: "id" },
        { title: "实际操作人", dataIndex: "actor_name" },
        {
          title: "提交时间",
          dataIndex: "submitted_at",
          render: formatDateTime,
        },
        { title: "方式", dataIndex: "kind", render: monthChangeKind },
        { title: "状态", render: (_, row) => row.is_replaced ? "已替代" : monthStatus(row.status, row.error_count) },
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
