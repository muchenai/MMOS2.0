import type { MetricPersonScope } from "../output/api";
import { useCallback, useEffect, useState } from "react";
import { Table } from "antd";
import { erpApi } from "../../shared/api/client";
import { ApiError, result, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

import { numericIssueLabels } from "./metricDataIssueLabels";
export function ProjectMetricDataIssues({ projectId, attendanceMonth, dateFrom, dateTo, confirmation, scope, onDenied }: { projectId: number; attendanceMonth: string; dateFrom?: string; dateTo?: string; confirmation: string; scope: MetricPersonScope; onDenied: (error: Error) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/metrics/data-issues", { params: { path: { project_id: projectId }, query: { attendance_month: attendanceMonth, confirmation_status: confirmation, person_scope: scope, offset: (page - 1) * 20, limit: 20, ...(dateFrom && dateTo ? { date_from: dateFrom, date_to: dateTo } : {}) } }, signal })), [projectId, attendanceMonth, dateFrom, dateTo, confirmation, scope, page]), { refreshOnPermissionsChanged: true });
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error); }, [state.error, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Table<Schema["MetricDataIssue"]> rowKey="key" size="small" dataSource={state.data.items} scroll={{ x: 950 }}
    pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: "日期", dataIndex: "work_date" }, { title: "员工编号", dataIndex: "employee_no" },
      { title: "姓名", dataIndex: "person_name" }, { title: "字段", dataIndex: "column" },
      { title: "源表内容", dataIndex: "source_value", render: (value: string) => value || "—" },
      { title: "原因", dataIndex: "reason", render: (value: string) => numericIssueLabels[value] || value },
      { title: "同步任务", dataIndex: "job_id", render: (value?: number) => value ? `#${value}` : "—" },
    ]} />;
}
