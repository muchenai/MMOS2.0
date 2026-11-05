import { useCallback, useState } from "react";
import { Alert, Button, Table } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { displayValue } from "../attendance/presentation";
import { monthApi } from "./api";
export function MonthSummary({
  month,
  ownerId,
}: {
  month: string;
  ownerId?: number;
}) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.summary(month, (page - 1) * 20, signal, ownerId),
      [month, ownerId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  return (
    <>
      <Alert
        type="info"
        title={
          ownerId
            ? "当前归属 PM 的人员出勤小计，仅包含当前有效出勤总天数。"
            : "全量人员月度汇总，累计各 PM 当前有效出勤总天数。跨 PM 疑似重复仍累计，待人事核对。"
        }
      />
      <p>
        项目和部门分别小计；缺项显示“—”并列出数量。工资天数、待审核与异常行不参与汇总。
      </p>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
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
      <Button onClick={state.reload}>刷新汇总</Button>
    </>
  );
}
