import { useCallback, useEffect, useState } from "react";
import { Table } from "antd";
import { erpApi } from "../../shared/api/client";
import { ApiError, result, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

const show = (value?: string) => value || "—";
const types: Record<string, string> = { INTERNAL: "内部", EXTERNAL: "外部" };
const reasons: Record<string, string> = {
  IDENTITY_CONFLICT: "源表与人员主库类型冲突",
  SOURCE_TYPE_CONFLICT: "源表人员类型与外部人员类别冲突",
  TYPE_UNRESOLVED: "缺少可确认的内部／外部身份",
};

export function ProjectPersonTypeIssues({ projectId, attendanceMonth, dateFrom, dateTo, confirmation, onDenied }: { projectId: number; attendanceMonth: string; dateFrom?: string; dateTo?: string; confirmation: string; onDenied: (error: Error) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/metrics/person-type-issues", {
    params: { path: { project_id: projectId }, query: { attendance_month: attendanceMonth, confirmation_status: confirmation, offset: (page - 1) * 20, limit: 20, ...(dateFrom && dateTo ? { date_from: dateFrom, date_to: dateTo } : {}) } }, signal,
  })), [projectId, attendanceMonth, dateFrom, dateTo, confirmation, page]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Table<Schema["ProjectPersonTypeIssue"]> rowKey="id" size="small" dataSource={state.data.items} scroll={{ x: 1000 }}
    locale={{ emptyText: "当前筛选范围没有待核对人员明细" }}
    pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: "日期", dataIndex: "work_date", width: 120 },
      { title: "员工编号", dataIndex: "employee_no", width: 160, render: show },
      { title: "姓名", dataIndex: "person_name", width: 120, render: show },
      { title: "源表类型", dataIndex: "source_person_type", width: 160, render: (value: string, row) => <>{show(value)}{row.source_external_type && <div>外部类别：{row.source_external_type}</div>}</> },
      { title: "人员主库类型", dataIndex: "master_person_type", width: 130, render: (value: string) => types[value] || show(value) },
      { title: "工作类型", dataIndex: "work_type", width: 130, render: show },
      { title: "待核对原因", dataIndex: "reason", render: (value: string) => reasons[value] || value },
    ]} />;
}
