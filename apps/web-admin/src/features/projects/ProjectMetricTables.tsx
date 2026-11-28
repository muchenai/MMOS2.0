import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Table, Tag } from "antd";
import { outputApi, type FactQuery, type MetricPersonScope, type OutputFact } from "../output/api";
import { attendanceApi } from "../attendance/api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { ApiError, type Schema } from "./api";
import { aggregateOutputDays, aggregatePersonOutput, type PersonOutputSummary } from "./projectPersonOutput";
import { DailyOutputTable, PersonOutputTable } from "./ProjectPersonOutputTables";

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

const outputPageSize = 20;
async function allOutputFacts(readPage: (offset: number) => Promise<Schema["OutputFactPage"]>, signal: AbortSignal) {
  const facts: OutputFact[] = [];
  const seen = new Set<number>();
  let count: number | undefined;
  do {
    signal.throwIfAborted();
    const page = await readPage(facts.length);
    if ((count !== undefined && page.count !== count) || (page.count > facts.length && !page.items.length)) {
      throw new Error("产出记录已变化，请重试以获取完整数据。");
    }
    count = page.count;
    for (const fact of page.items) {
      if (seen.has(fact.id)) throw new Error("产出记录已变化，请重试以获取完整数据。");
      seen.add(fact.id);
      facts.push(fact);
    }
  } while (facts.length < count);
  return facts;
}

type HistoryFilters = Pick<FactQuery, "logical_source_id" | "date_from" | "date_to" | "confirmation_status">;

function DailyOutputRows({ projectId, person, filters }: {
  projectId: number; person: PersonOutputSummary; filters: HistoryFilters;
}) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const facts = await allOutputFacts(offset => outputApi.person(projectId, person.personKey,
      { ...filters, offset, limit: outputPageSize }, signal), signal);
    // The audited person endpoint has no personnel-scope parameter. Use the same
    // eligible records that contributed to this person's project total.
    const eligibleIds = new Set(person.factIds);
    const matching = facts.filter(fact => eligibleIds.has(fact.id) && fact.record_kind === "DETAIL"
      && fact.project_id === projectId && fact.logical_source_id === filters.logical_source_id && fact.person_key === person.personKey);
    if (matching.some(fact => !fact.can_view_person)) throw new ApiError(403, "无权查看人员明细");
    if (matching.length !== eligibleIds.size) throw new Error("人员产出已更新，请关闭明细并刷新数据。");
    return aggregateOutputDays(matching);
  }, [projectId, person, filters]), { refreshOnPermissionsChanged: true });
  return state.data ? <DailyOutputTable days={state.data} /> : <ResourceState error={state.error} reload={state.reload} />;
}

export function ProjectOutputRows({ projectId, source, from, to, confirmation, scope, refreshToken }: {
  projectId: number; source: string; from?: string; to?: string; confirmation: string; scope: MetricPersonScope; refreshToken: string;
}) {
  const filters = useMemo(() => ({ logical_source_id: source, ...(from && to ? { date_from: from, date_to: to } : {}), confirmation_status: confirmation }), [source, from, to, confirmation]);
  const state = useMetricRows(useCallback(async (signal: AbortSignal) => {
    const facts = await allOutputFacts(offset => outputApi.records(projectId,
      { ...filters, person_scope: scope, offset, limit: outputPageSize }, signal), signal);
    return aggregatePersonOutput(facts);
  }, [projectId, filters, scope]), refreshToken);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>{state.error && <StaleMetricsNotice reload={state.reload} />}
    <PersonOutputTable people={state.data} category={categoryTag}
      dailyDetail={person => <DailyOutputRows key={person.key} projectId={projectId} person={person} filters={filters} />} /></>;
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
