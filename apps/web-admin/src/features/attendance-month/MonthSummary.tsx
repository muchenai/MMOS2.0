import { useCallback } from "react";
import { Alert, Table } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { displayValue } from "./presentation";
import { monthApi } from "./api";

function normalizePage(raw: unknown): number {
  return typeof raw === "number" && Number.isInteger(raw) && raw >= 1 ? raw : 1;
}

export function MonthSummary({
  month,
  ownerId,
}: {
  month: string;
  ownerId?: number;
}) {
  const [page, setPage] = usePersistedState("attendance.summary.page", 1, { normalize: normalizePage });
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.summary(month, (page - 1) * 20, signal, ownerId),
      [month, ownerId, page],
    ),
    { refreshOnPermissionsChanged: true, resetKey: `${month}:${ownerId ?? ""}` },
  );
  useClampPage(state.data?.total, page, 20, setPage);
  return (
    <>
      <Alert
        type="info"
        title={
          ownerId
            ? "当前 PM 有效出勤小计。"
            : "全部 PM 有效出勤合计；跨 PM 重复仍累计，待人事核对。"
        }
      />
      <p>
        缺项显示“—”；工资天数、待审核及异常行不计入。
      </p>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          sticky
          size="small"
          rowKey="person_id"
          dataSource={state.data.items}
          expandable={{
            rowExpandable: (row) => row.owners.length > 0,
            expandedRowRender: (row) => (
              <Table
                size="small"
                rowKey="owner_pm_id"
                pagination={false}
                dataSource={row.owners}
                columns={[
                  { title: "归属 PM", dataIndex: "owner_pm_name" },
                  {
                    title: "项目出勤天数",
                    dataIndex: "project_days",
                    render: displayValue,
                  },
                  {
                    title: "部门出勤天数",
                    dataIndex: "department_days",
                    render: displayValue,
                  },
                  {
                    title: "已知出勤合计",
                    dataIndex: "total_days",
                    render: displayValue,
                  },
                  { title: "缺项数", dataIndex: "missing_count" },
                ]}
              />
            ),
          }}
          scroll={{ x: 850 }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.total,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            { title: "工号", dataIndex: "employee_no" },
            { title: "姓名", dataIndex: "name" },
            {
              title: "项目出勤天数",
              dataIndex: "project_days",
              render: displayValue,
            },
            {
              title: "部门出勤天数",
              dataIndex: "department_days",
              render: displayValue,
            },
            {
              title: "已知出勤合计",
              dataIndex: "total_days",
              render: displayValue,
            },
            { title: "缺项数", dataIndex: "missing_count" },
            { title: "疑似重复数", dataIndex: "duplicate_count" },
          ]}
        />
      )}
    </>
  );
}
