import type { MetricPersonScope } from "../output/api";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Card, DatePicker, Modal, Select, Space, Tabs, Tooltip, Typography } from "antd";
import dayjs from "dayjs";
import { erpApi } from "../../shared/api/client";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { result, type Schema } from "./api";
import { useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { ProjectAttendanceRows, ProjectOutputRows } from "./ProjectMetricTables";
import { ProjectMetricSync } from "./ProjectMetricSync";
import { useOutputPolling } from "../output/useOutputPolling";
import { ProjectMetricDataIssues } from "./ProjectMetricDataIssues";
import { numericIssueLabels } from "./metricDataIssueLabels";
import { ProjectPersonTypeIssues } from "./ProjectPersonTypeIssues";
import { OutputSourceModal } from "../output/OutputSourceModal";

const labels: Record<string, string> = { internal_output: "内部产量", external_output: "外部产量", total_output: "总产量", efficiency: "人效", internal_hours: "内部工时", external_hours: "外部工时" };
const reasons: Record<string, string> = { MIXED_UNITS: "产出单位不同或缺失，按明细分别查看", MISSING_COLUMN: "缺少对应列或字段映射", INVALID_NUMBER: "存在无效数字", INCOMPLETE_EFFICIENCY: "产量或工时存在异常，暂不计算人效", NO_DATA: "暂无数据", MISSING_FIELD: "源表字段缺失或数值不完整", UNKNOWN_PERSON_TYPE: "存在未明确人员类型的明细，无法完整拆分", MIXED_WORK_TYPES: "工作类型不同，不混算人效", WORK_TYPE_MISSING: "缺少工作类型，无法确认统一口径", ZERO_HOURS: "工时为零或无有效工时", overlapping_summary_scopes: "源表汇总范围重叠，无法可靠汇总" };
const jobs: Record<string, string> = { NOT_SYNCED: "待同步", QUEUED: "排队中", RUNNING: "同步中", PENDING_APPROVAL: "待补采审核", SUCCEEDED: "同步成功", PARTIAL: "部分成功", FAILED: "同步失败", REJECTED: "补采被退回", CANCELED: "已取消" };
function MetricCard({ name, item, effective }: { name: string; item: Schema["ProjectMetricValue"]; effective: boolean }) {
  return <Card size="small" style={{ minWidth: 0 }}><Typography.Text type="secondary">{effective ? ({ internal_output: "内部有效产量", external_output: "外部有效产量", total_output: "总有效产量", efficiency: "有效人效" }[name] || labels[name]) : labels[name]}</Typography.Text><div style={{ fontSize: 24, fontWeight: 600, overflowWrap: "anywhere" }}>{item.value ?? "—"}</div><Typography.Text type="secondary">{item.reason ? reasons[item.reason] || item.reason : name === "efficiency" ? (effective ? "有效产量 / 小时（人员明细口径）" : "产量 / 小时（人员明细口径）") : name.endsWith("hours") ? "小时" : "按源表计量口径"}</Typography.Text>{item.partial && <div><Typography.Text type="warning">已知数据小计，未含待核对或异常记录</Typography.Text></div>}</Card>;
}
export function ProjectMetrics({ projectId, projectCode, projectName, initialUrl, navigate, onDocuments, active = true, initialScope = "all" }: { projectId: number; projectCode?: string; projectName?: string; initialUrl?: string; navigate: (path: string) => void; onDocuments?: () => void; active?: boolean; initialScope?: MetricPersonScope }) {
  const [attendanceMonth, setAttendanceMonth] = useState(() => formatDateTime(new Date().toISOString()).slice(0, 7));
  const [outputRange, setOutputRange] = useState<[dayjs.Dayjs, dayjs.Dayjs] | null>(null);
  const [confirmation, setConfirmation] = useState("");
  const [scope, setScope] = useState(initialScope);
  const [open, setOpen] = useState(false);
  const [configOpen, setConfigOpen] = useState(false);
  const [issuesOpen, setIssuesOpen] = useState(false);
  const [dataIssuesOpen, setDataIssuesOpen] = useState(false);
  const [tab, setTab] = useState("output");
  const [refresh, setRefresh] = useState(0);
  const outputFrom = outputRange?.[0]?.format("YYYY-MM-DD");
  const outputTo = outputRange?.[1]?.format("YYYY-MM-DD");
  const key = JSON.stringify([projectId, attendanceMonth, outputFrom, outputTo, confirmation, scope]);
  const state = useResource(useCallback(async (signal: AbortSignal) => ({
    key,
    metrics: await result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/metrics", {
      params: { path: { project_id: projectId }, query: { attendance_month: attendanceMonth, confirmation_status: confirmation, person_scope: scope, ...(outputFrom && outputTo ? { date_from: outputFrom, date_to: outputTo } : {}) } },
      signal,
    })),
  }), [key, projectId, attendanceMonth, outputFrom, outputTo, confirmation, scope]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true });
  useEffect(() => { const close = () => { setConfigOpen(false); setOpen(false); setIssuesOpen(false); setDataIssuesOpen(false); }; window.addEventListener(PERMISSIONS_CHANGED_EVENT, close); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close); }, []);
  const data = state.data?.key === key ? state.data.metrics : undefined;
  useOutputPolling(Boolean(active && data?.output?.active_job && ["QUEUED", "RUNNING"].includes(data.output.last_sync_status)), data, state.reload);
  const scopeControl = <Select<MetricPersonScope> aria-label="人员范围" value={scope} style={{ minWidth: 132 }}
    options={[
      { value: "all", label: "全部人员" },
      { value: "internal", label: "内部人员" },
      { value: "external", label: "外部人员" },
    ]}
    onChange={value => { setScope(value); setIssuesOpen(false); setDataIssuesOpen(false); }} />;
  if (!data) return <section aria-label="项目产量与出勤"><Space orientation="vertical">
    {scopeControl}<ResourceState error={state.error} reload={state.reload} />
  </Space></section>;
  const output = data.output;
  const currentTab = tab === "output" && output ? "output" : data.attendance ? "attendance" : "output";
  const reload = () => { setIssuesOpen(false); setDataIssuesOpen(false); setRefresh(value => value + 1); state.reload(); };
  const items = [
    ...(output ? [{ key: "output", label: "产出明细", children: output.logical_source_id ? <ProjectOutputRows key={`${attendanceMonth}:${outputFrom}:${outputTo}:${confirmation}:${scope}:${output.logical_source_id}`} projectId={projectId} source={output.logical_source_id} from={outputFrom} to={outputTo} confirmation={confirmation} scope={scope} refreshToken={`${refresh}:${output.last_sync_at}`} /> : <Alert type="info" title="尚未配置产出来源" /> }] : []),
    ...(data.attendance ? [{ key: "attendance", label: "月度出勤", children: <><Typography.Paragraph type="secondary">当前生效记录 {data.attendance.row_count} 条，涉及 {data.attendance.people_count} 人 · 合计 {data.attendance.total_days.value ?? "—"} 天。</Typography.Paragraph>
      {Boolean(data.attendance.unknown_type_rows) && <Alert type="warning" title={data.attendance.unknown_type_rows + " 条出勤记录的人员类型待核对"} />}
      <ProjectAttendanceRows key={`${attendanceMonth}:${scope}`} projectId={projectId} month={attendanceMonth} scope={scope} refreshToken={refresh} /><Button type="link" onClick={() => navigate(`/attendance/projects/${projectId}/month/${attendanceMonth}`)}>查看出勤提报与审核记录</Button></> }] : []),
  ];
  return <section aria-label="项目产量与出勤"><Space orientation="vertical" size="middle" style={{ width: "100%" }}>
    <Space wrap>{scopeControl}<DatePicker aria-label="出勤月份" picker="month" allowClear={false} value={dayjs(`${attendanceMonth}-01`)} onChange={value => { if (value) { setAttendanceMonth(value.format("YYYY-MM")); setConfirmation(""); setIssuesOpen(false); setDataIssuesOpen(false); } }} />
      <DatePicker.RangePicker aria-label="产出日期范围" placeholder={["全部日期", "结束日期"]} allowClear value={outputRange} onChange={value => { setOutputRange(value?.[0] && value[1] ? [value[0], value[1]] : null); setConfirmation(""); setIssuesOpen(false); setDataIssuesOpen(false); }} />
      {output && <Select aria-label="产出确认状态" value={confirmation} style={{ minWidth: 150 }} options={[{ value: "", label: "全部确认状态" }, ...output.confirmation_statuses.map(value => ({ value, label: value }))]} onChange={value => { setConfirmation(value); setIssuesOpen(false); setDataIssuesOpen(false); }} />}
      <Button onClick={reload}>刷新数据</Button>
      {output?.can_sync && output.source_status === "CONFIGURED" && <Button disabled={output.active_job} onClick={() => setOpen(true)}>手动同步产出</Button>}
      {output && <Button onClick={() => setConfigOpen(true)}>配置产出表</Button>}
      {output && onDocuments && <Button onClick={onDocuments}>维护文档</Button>}
    </Space>
    {state.error && <Alert type="warning" showIcon title="统计刷新失败，显示此筛选条件下的上次结果" />}
    {output ? <>
      <Alert type={output.last_sync_status === "FAILED" || output.last_sync_status === "PARTIAL" ? "warning" : "info"} showIcon title={output.source_status === "UNCONFIGURED" ? "未配置产出表" : output.source_status === "DISABLED" ? "产出来源已停用" : output.source_status === "NEEDS_VALIDATION" ? "产出来源待校验" : jobs[output.last_sync_status] || output.last_sync_status} description={`仅统计本项目当前产出来源，选定月份的数据覆盖：${output.coverage_from || "—"} 至 ${output.coverage_to || "—"}。最近任务：${formatDateTime(output.last_sync_at)}；最近成功/部分成功：${formatDateTime(output.last_success_at)}${output.error_count ? `；异常记录 ${output.error_count} 条` : ""}。`} />
      {output.warnings.includes("SUMMARY_MISMATCH") && <Alert type="warning" title="汇总与明细产量不一致；总量按源表去重汇总，内外部产量按人员明细。" />}
      {output.warnings.includes("UNKNOWN_PERSON_TYPE") && <Alert type="warning" showIcon title={`${output.unknown_type_rows ?? 0} 条明细涉及 ${output.unknown_type_people ?? 0} 位人员，内部／外部身份待核对。`}
        action={<Button onClick={() => setIssuesOpen(true)}>查看待核对明细</Button>} />}
      {Boolean(output.data_issue_count) && <Alert type="warning" showIcon title={`存在 ${output.data_issue_count} 处数据异常`} description={output.data_issue_summary?.map(item => `${item.column}：${numericIssueLabels[item.reason] || item.reason}（${item.count} 条）`).join("；")} action={<Button onClick={() => setDataIssuesOpen(true)}>查看数据异常</Button>} />}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 180px), 1fr))", gap: 12 }}>{Object.keys(labels).filter(name => output.metrics[name]).map(name => <MetricCard key={name} name={name} item={output.metrics[name]} effective={output.quantity_basis === "EFFECTIVE"} />)}</div>
      <Typography.Text type="secondary">当前产出人员明细 {output.detail_count} 条，涉及 {output.people_count ?? 0} 人。</Typography.Text>
      <Tooltip title="总产量优先使用明确项目汇总，覆盖的人员明细不再累加；人效仅使用同一工作类型的完整人员明细产量和工时。"><Typography.Text type="secondary">统计口径：{output.basis === "DETAIL_ONLY" ? "人员明细汇总" : "源表汇总及其未覆盖明细"}。确认状态筛选只影响产出统计，不影响整月出勤。</Typography.Text></Tooltip>
    </> : <Alert type="info" title="无权查看产出数据" />}
    {!data.attendance && <Alert type="info" title="无权查看出勤数据" />}
    {items.length > 0 && <Tabs activeKey={currentTab} onChange={setTab} items={items} destroyOnHidden />}
    {configOpen && output && <OutputSourceModal projectId={projectId} projectCode={projectCode} projectName={projectName} initialUrl={initialUrl} onClose={() => setConfigOpen(false)} onSaved={() => { setConfigOpen(false); reload(); }} onDenied={error => { setConfigOpen(false); state.deny(error); }} />}
    {open && <ProjectMetricSync projectId={projectId} from={outputFrom} to={outputTo} onClose={() => setOpen(false)} onSaved={() => { setOpen(false); reload(); }} onDenied={error => { setOpen(false); state.deny(error); }} />}
    <Modal title="人员类型待核对" open={issuesOpen && Boolean(output)} width={1100} footer={null} destroyOnHidden onCancel={() => setIssuesOpen(false)}>
      {issuesOpen && output && <ProjectPersonTypeIssues key={`${projectId}:${attendanceMonth}:${outputFrom}:${outputTo}:${confirmation}:${refresh}`} projectId={projectId} attendanceMonth={attendanceMonth} dateFrom={outputFrom} dateTo={outputTo} confirmation={confirmation} onDenied={error => { setIssuesOpen(false); setDataIssuesOpen(false); state.deny(error); }} />}
    </Modal>
    <Modal title="统计数据异常" open={dataIssuesOpen && Boolean(output)} width={1100} footer={null} destroyOnHidden onCancel={() => setDataIssuesOpen(false)}>
      {dataIssuesOpen && output && <ProjectMetricDataIssues key={`${projectId}:${attendanceMonth}:${outputFrom}:${outputTo}:${confirmation}:${refresh}`} projectId={projectId} attendanceMonth={attendanceMonth} dateFrom={outputFrom} dateTo={outputTo} confirmation={confirmation} scope={scope} onDenied={error => { setDataIssuesOpen(false); state.deny(error); }} />}
    </Modal>
  </Space></section>;
}
