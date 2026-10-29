import { useCallback, useState } from "react";
import { Table, Tag } from "antd";
import { outputApi } from "../output/api";
import { attendanceApi } from "../attendance/api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import type { Schema } from "./api";

const value = (v: unknown) => v == null || v === "" ? "—" : String(v);
export function ProjectOutputRows({ projectId, source, from, to, confirmation }: { projectId: number; source: string; from: string; to: string; confirmation: string }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.records(projectId, { offset: (page - 1) * 20, limit: 20, logical_source_id: source, date_from: from, date_to: to, confirmation_status: confirmation }, signal), [projectId, page, source, from, to, confirmation]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Table<Schema["OutputFactOut"]> size="small" rowKey="id" scroll={{ x: 1050 }} dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
    { title: "日期", dataIndex: "work_date" },
    { title: "姓名", render: (_, row) => row.record_kind === "SUMMARY" ? <Tag>项目汇总</Tag> : value(row.person_name) },
    { title: "人员类型", dataIndex: "person_type", render: (type: string) => ({ INTERNAL: "内部", EXTERNAL: "外部" }[type] || value(type)) },
    { title: "工作类型", dataIndex: "work_type", render: value },
    ...["产出量", "有效产出量", "出勤工时"].map(label => ({ title: label, key: label, render: (_: unknown, row: Schema["OutputFactOut"]) => value(row.normalized_fields[label]) })),
    { title: "确认状态", dataIndex: "confirmation_status", render: value },
  ]} />;
}

export function ProjectAttendanceRows({ projectId, month }: { projectId: number; month: string }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => attendanceApi.effective(projectId, month, (page - 1) * 20, signal), [projectId, month, page]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Table size="small" rowKey="id" scroll={{ x: 700 }} dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
    { title: "月份", render: () => month }, { title: "姓名", dataIndex: "name" },
    { title: "岗位", dataIndex: "role", render: value },
    { title: "出勤天数", render: (_, row) => value(row.values.attendance_days) },
    { title: "生效时间", dataIndex: "effective_at", render: formatDateTime },
  ]} />;
}
