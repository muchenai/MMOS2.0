import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Table, Tag } from "antd";
import { outputApi, type MetricPersonScope } from "../output/api";
import { attendanceApi } from "../attendance/api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import type { Schema } from "./api";

const value = (v: unknown) => v == null || v === "" ? "—" : String(v);
function categoryTag(category?: string | null, reason?: string | null) {
  if (category === "internal") return <Tag>内部</Tag>;
  if (category === "external") return <Tag>外部</Tag>;
  return <Tag color="warning" title={reason ?? undefined}>待核对</Tag>;
}

function useMetricRows<T>(load: (signal: AbortSignal) => Promise<T>, refreshToken: string | number) {
  const state = useResource(load, {
    refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true,
  });
  const { reload } = state;
  const previousRefresh = useRef(refreshToken);
  useEffect(() => {
    if (previousRefresh.current === refreshToken) return;
    previousRefresh.current = refreshToken;
    reload();
  }, [refreshToken, reload]);
  return state;
}

function StaleMetricsNotice({ reload }: { reload: () => void }) {
  return <Alert type="warning" showIcon title="明细刷新失败，显示此筛选条件下的上次结果"
    action={<Button onClick={reload}>重试明细</Button>} />;
}

export function ProjectOutputRows({ projectId, source, from, to, confirmation, scope, refreshToken }: {
  projectId: number; source: string; from?: string; to?: string; confirmation: string; scope: MetricPersonScope; refreshToken: string;
}) {
  const [page, setPage] = useState(1);
  const state = useMetricRows(useCallback((signal: AbortSignal) => outputApi.records(projectId, { offset: (page - 1) * 20, limit: 20, logical_source_id: source, confirmation_status: confirmation, person_scope: scope, ...(from && to ? { date_from: from, date_to: to } : {}) }, signal), [projectId, page, source, from, to, confirmation, scope]), refreshToken);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>{state.error && <StaleMetricsNotice reload={state.reload} />}<Table<Schema["OutputFactOut"]> size="small" rowKey="id" scroll={{ x: 1050 }} dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
    { title: "日期", dataIndex: "work_date" },
    { title: "姓名", render: (_, row) => row.record_kind === "SUMMARY" ? <Tag>项目汇总</Tag> : value(row.person_name) },
    { title: "人员类型", render: (_, row) => row.record_kind === "SUMMARY" ? "—" :
      categoryTag(row.person_category, row.person_category_reason) },
    { title: "工作类型", dataIndex: "work_type", render: value },
    { title: "产出量", render: (_, row) => value(row.normalized_fields["产出量"]) },
    { title: "有效产出量", render: (_, row) => value(row.effective_quantity) },
    { title: "产出单位", dataIndex: "quantity_unit", render: value },
    { title: "产出表工时", render: (_, row) => value(row.normalized_fields["出勤工时"]) },
    { title: "确认状态", dataIndex: "confirmation_status", render: value },
  ]} /></>;
}

export function ProjectAttendanceRows({ projectId, month, scope, refreshToken }: {
  projectId: number; month: string; scope: MetricPersonScope; refreshToken: number;
}) {
  const [page, setPage] = useState(1);
  const state = useMetricRows(useCallback((signal: AbortSignal) => attendanceApi.effective(projectId, month, (page - 1) * 20, signal, scope), [projectId, month, page, scope]), refreshToken);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>{state.error && <StaleMetricsNotice reload={state.reload} />}<Table size="small" rowKey="id" scroll={{ x: 700 }} dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
    { title: "月份", render: () => month }, { title: "姓名", dataIndex: "name" },
    { title: "人员类型", render: (_, row) => categoryTag(row.person_category, row.person_category_reason) },
    { title: "岗位", dataIndex: "role", render: value },
    { title: "出勤天数", render: (_, row) => value(row.values.attendance_days) },
    { title: "生效时间", dataIndex: "effective_at", render: formatDateTime },
  ]} /></>;
}
