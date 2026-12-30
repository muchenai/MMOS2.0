import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, App, Button, DatePicker, Descriptions, Flex, Segmented, Space, Table, Tabs, Tag } from "antd";
import dayjs from "dayjs";
import { ClampedCellText, DateRangePicker, clickableRow } from "@mmos/ui";
import { approvalPath, hrApi } from "./api";
import { useMutation, useResource } from "../projects/useResource";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { AttendanceApprovalBackfillModal } from "./AttendanceApprovalBackfillModal";
import { formatBackfillProgressText } from "./approvalBackfillProgress";
import type { Schema } from "../projects/api";
import { useClampPage, usePersistedEntityState } from "../../shared/navigation/usePersistedState";

export type PersonAttendanceMode = "month" | "range";
export type PersonAttendanceSubTab = "daily" | "LEAVE" | "OVERTIME";
export type PersonAttendanceViewState = {
  month: string;
  mode: PersonAttendanceMode;
  range: [string, string];
  subTab: PersonAttendanceSubTab;
};

function defaultShanghaiMonth(): string {
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
  }).format(new Date());
}

function defaultAttendanceViewState(): PersonAttendanceViewState {
  const month = defaultShanghaiMonth();
  const parsed = dayjs(`${month}-01`).startOf("month");
  return {
    month,
    mode: "month",
    range: [parsed.format("YYYY-MM-DD"), parsed.endOf("month").format("YYYY-MM-DD")],
    subTab: "daily",
  };
}

function isIsoDate(value: unknown): value is string {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && dayjs(value).isValid();
}

function formatCleanDecimal(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const text = String(value).trim();
  if (!text) return "";
  const num = Number(text);
  if (!Number.isFinite(num)) return text;
  const rounded = Math.round(num * 1000) / 1000;
  return Object.is(rounded, -0) ? "0" : String(rounded);
}

function isNumericallyEqual(
  a: string | number | null | undefined,
  b: string | number | null | undefined,
): boolean {
  if (a === null || a === undefined || a === "" || b === null || b === undefined || b === "") {
    return false;
  }
  const numA = Number(a);
  const numB = Number(b);
  if (Number.isFinite(numA) && Number.isFinite(numB)) return numA === numB;
  return String(a).trim() === String(b).trim();
}

function stripTrailingZeros(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const text = String(value).trim();
  if (!text) return "";
  if (/^-?\d+(\.\d+)?$/.test(text)) {
    const cleaned = text.includes(".") ? text.replace(/\.?0+$/, "") : text;
    return cleaned === "-0" || cleaned === "" ? "0" : cleaned;
  }
  return text;
}

function formatMetricWithRaw(
  value: string | null | undefined,
  raw: string | null | undefined,
  unit: string,
  emptyText: string,
): string {
  const clean = formatCleanDecimal(value);
  if (!clean) return emptyText;
  const cleanRaw = stripTrailingZeros(raw);
  const showRaw = Boolean(cleanRaw) && !isNumericallyEqual(cleanRaw, clean);
  return `${clean} ${unit}${showRaw ? `（原值 ${cleanRaw} ${unit}）` : ""}`;
}

function isAttendanceSubTab(value: unknown): value is PersonAttendanceSubTab {
  return value === "daily" || value === "LEAVE" || value === "OVERTIME";
}

function normalizeAttendanceViewState(
  raw: unknown,
  fallback: PersonAttendanceViewState,
): PersonAttendanceViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<PersonAttendanceViewState>;
  const month =
    typeof candidate.month === "string" && /^\d{4}-\d{2}$/.test(candidate.month) && dayjs(`${candidate.month}-01`).isValid()
      ? candidate.month
      : fallback.month;
  const mode: PersonAttendanceMode = candidate.mode === "range" ? "range" : "month";
  const range: [string, string] =
    Array.isArray(candidate.range) && candidate.range.length === 2 && isIsoDate(candidate.range[0]) && isIsoDate(candidate.range[1])
      ? [candidate.range[0], candidate.range[1]]
      : fallback.range;
  const subTab: PersonAttendanceSubTab = isAttendanceSubTab(candidate.subTab) ? candidate.subTab : fallback.subTab;
  return { month, mode, range, subTab };
}

const readModeLabels: Record<string, string> = {
  MANUAL: "本月手动同步",
  PREVIOUS_MONTH: "每月3日自动读取",
  REREAD: "历史月份重读",
  DAILY_REFRESH: "每日自动刷新",
};

const attendanceSourceLabels: Record<string, string> = {
  FEISHU_PERSONAL_ATTENDANCE: "飞书个人考勤",
  attendance_month: "飞书月度出勤",
};

const attendanceStatusLabels: Record<string, string> = {
  NoNeedCheck: "无需打卡",
  Normal: "正常",
  Early: "早退",
  Late: "迟到",
  SeriousLate: "严重迟到",
  Lack: "缺卡",
  Invalid: "无效",
  Todo: "待打卡",
  NotSigned: "未打卡",
  OffDuty: "休息",
  OnDuty: "出勤",
  Leave: "请假",
  Overtime: "加班",
  Out: "外出",
  BusinessTrip: "出差",
  Trip: "出差",
  Absent: "旷工",
  NO_RECORD: "无打卡记录",
};

const attendanceFieldLabels: Record<string, string> = {
  hours: "工时",
  work_hours: "工时",
  attendance_days: "出勤天数",
  leave_hours: "请假时长",
  overtime_hours: "加班时长",
  check_in_at: "上班打卡",
  check_out_at: "下班打卡",
  check_in_time: "上班打卡",
  check_out_time: "下班打卡",
  check_in_result: "上班结果",
  check_out_result: "下班结果",
  check_in_location: "上班地点",
  check_out_location: "下班地点",
  status: "状态",
  note: "说明",
  remark: "备注",
};

const durationUnitLabels: Record<string, string> = {
  day: "天",
  days: "天",
  hour: "小时",
  hours: "小时",
  half_day: "半天",
};

const attendanceFailureLabels: Record<string, string> = {
  attendance_duration_unmapped: "飞书考勤时长字段未映射",
  attendance_identity_unmapped: "未关联飞书考勤账号",
  attendance_read_failed: "飞书考勤读取失败",
  attendance_not_configured: "未配置飞书考勤应用",
  attendance_person_mapping_incomplete: "缺少飞书账号映射（可能已离职停用或尚未同步飞书账号），暂无法同步考勤",
  attendance_employee_type_invalid: "人员用工类型未识别，暂无法同步考勤",
  attendance_user_not_authorized: "飞书考勤应用未获得该人员权限",
  attendance_source_unavailable: "飞书考勤数据源暂不可用",
};

function formatAttendanceStatusLabel(value: string | null | undefined): string {
  if (!value) return "—";
  return attendanceStatusLabels[value] ?? value;
}

function renderAttendanceStatus(value: string | null | undefined) {
  if (!value) return "—";
  const label = formatAttendanceStatusLabel(value);
  const color =
    value === "Normal" || value === "OnDuty"
      ? "green"
      : value === "Late" || value === "Early" || value === "SeriousLate" || value === "Lack" || value === "Absent"
        ? "orange"
        : value === "Leave" || value === "Overtime" || value === "Out" || value === "BusinessTrip" || value === "Trip"
          ? "blue"
          : undefined;
  return <Tag color={color} style={{ marginInlineEnd: 0 }}>{label}</Tag>;
}

function formatFailureReason(reason: string | null | undefined): string {
  if (!reason) return "";
  return attendanceFailureLabels[reason] ?? "考勤同步异常，请稍后重试";
}

function formatClockTime(value: unknown, rowDate?: string): string {
  if (typeof value !== "string" || !value.trim()) return "";
  const parsed = dayjs(value);
  if (!parsed.isValid()) return value;
  const formattedDate = parsed.format("YYYY-MM-DD");
  return rowDate && formattedDate === rowDate ? parsed.format("HH:mm:ss") : parsed.format("YYYY-MM-DD HH:mm:ss");
}

function formatSegmentParts(record: Record<string, unknown>, rowDate?: string, includeHours = true): string[] {
  const parts: string[] = [];
  const inAt = formatClockTime(record.check_in_at, rowDate);
  const inResult = typeof record.check_in_result === "string" ? record.check_in_result : "";
  const inLoc = typeof record.check_in_location === "string" ? record.check_in_location.trim() : "";
  if (inAt || inResult) {
    const resultLabel = formatAttendanceStatusLabel(inResult);
    if (inAt && inResult) {
      parts.push(`上班打卡 ${inAt}（${resultLabel}）`);
    } else if (inAt) {
      parts.push(`上班打卡 ${inAt}`);
    } else {
      parts.push(`上班：${resultLabel}`);
    }
  }
  if (inLoc) parts.push(`上班地点：${inLoc}`);

  const outAt = formatClockTime(record.check_out_at, rowDate);
  const outResult = typeof record.check_out_result === "string" ? record.check_out_result : "";
  const outLoc = typeof record.check_out_location === "string" ? record.check_out_location.trim() : "";
  if (outAt || outResult) {
    const resultLabel = formatAttendanceStatusLabel(outResult);
    if (outAt && outResult) {
      parts.push(`下班打卡 ${outAt}（${resultLabel}）`);
    } else if (outAt) {
      parts.push(`下班打卡 ${outAt}`);
    } else {
      parts.push(`下班：${resultLabel}`);
    }
  }
  if (outLoc) parts.push(`下班地点：${outLoc}`);

  if (includeHours && record.hours !== null && record.hours !== undefined && record.hours !== "") {
    parts.push(`工时 ${formatCleanDecimal(String(record.hours))} 小时`);
  }
  return parts;
}

function formatDailyValues(value: unknown, rowDate?: string): string {
  if (!value || typeof value !== "object") return value ? String(value) : "—";
  const record = value as Record<string, unknown>;
  const parts: string[] = [];
  const consumed = new Set<string>([
    "check_in_at",
    "check_in_result",
    "check_in_location",
    "check_out_at",
    "check_out_result",
    "check_out_location",
    "hours",
    "segments",
    "note",
  ]);

  const rawSegments = Array.isArray(record.segments)
    ? record.segments.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
    : [];

  if (rawSegments.length > 1) {
    rawSegments.forEach((segment, index) => {
      const segParts = formatSegmentParts(segment, rowDate, false);
      if (typeof segment.note === "string" && segment.note.trim()) {
        segParts.push(`说明：${segment.note.trim()}`);
      }
      if (segParts.length) {
        parts.push(`第${index + 1}段 ${segParts.join("，")}`);
      }
    });
    if (record.hours !== null && record.hours !== undefined && record.hours !== "") {
      parts.push(`工时 ${formatCleanDecimal(String(record.hours))} 小时`);
    }
  } else {
    parts.push(...formatSegmentParts(record, rowDate, true));
  }

  if (typeof record.note === "string" && record.note.trim()) {
    parts.push(`说明：${record.note.trim()}`);
  }

  for (const [key, item] of Object.entries(record)) {
    if (consumed.has(key) || item === null || item === undefined || item === "") continue;
    const label = attendanceFieldLabels[key] ?? key;
    const formattedValue =
      typeof item === "string"
        ? (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/.test(item)
          ? formatClockTime(item, rowDate)
          : attendanceStatusLabels[item] ?? item)
        : typeof item === "boolean"
          ? item
            ? "是"
            : "否"
          : typeof item === "object"
            ? JSON.stringify(item)
            : String(item);
    parts.push(`${label}：${formattedValue}`);
  }

  return parts.length ? parts.join("；") : "—";
}

function PersonalApprovals({
  personId,
  kind,
  from,
  through,
  canReadApprovalRecords = false,
  navigate,
}: {
  personId: number;
  kind: "LEAVE" | "OVERTIME";
  from: string;
  through: string;
  canReadApprovalRecords?: boolean;
  navigate?: (path: string) => void;
}) {
  const { message } = App.useApp();
  const [page, setPage] = useState(1);
  const [backfillOpen, setBackfillOpen] = useState(false);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        hrApi.personAttendanceApprovals(personId, kind, from, through, page, signal),
      [personId, kind, from, through, page],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useClampPage(state.data?.count, page, 20, setPage);
  const isBackfillActive = Boolean(
    state.data &&
      (state.data.history_read_state === "READING" || (state.data.pending_reads ?? 0) > 0),
  );
  const wasBackfillActive = useRef(false);
  useEffect(() => {
    if (wasBackfillActive.current && !isBackfillActive && state.data && !state.error) {
      const progress = state.data.history_progress;
      if (state.data.history_read_state === "FAILED") {
        void message.warning?.("历史审批补读存在失败项，请查看顶部提示");
      } else {
        const countText =
          progress && progress.discovered_count > 0
            ? `（已读取 ${progress.completed_count} / 共发现 ${progress.discovered_count} 条）`
            : "";
        void message.success?.(`历史审批补读已完成${countText}`);
      }
    }
    wasBackfillActive.current = isBackfillActive;
  }, [isBackfillActive, message, state.data, state.error]);
  const { reload } = state;
  useEffect(() => {
    if (!isBackfillActive || state.loading) return;
    const timer = window.setInterval(() => {
      reload();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [isBackfillActive, state.loading, reload]);
  const showProgressBanner = Boolean(
    state.data &&
      ((state.data.history_read_state && state.data.history_read_state !== "COMPLETED") ||
        (state.data.pending_reads ?? 0) > 0),
  );
  const canBackfill = Boolean(state.data?.can_backfill);
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {state.error && <Alert type="error" title={state.error.message} />}
      {showProgressBanner && (
        <Alert
          type={state.data?.history_read_state === "FAILED" ? "warning" : "info"}
          showIcon
          title={formatBackfillProgressText(
            state.data?.history_read_state,
            state.data?.history_progress,
            state.data?.pending_reads,
          )}
          action={
            canBackfill && !isBackfillActive ? (
              <Button size="small" onClick={() => setBackfillOpen(true)}>
                补读历史审批
              </Button>
            ) : undefined
          }
        />
      )}
      {canBackfill && backfillOpen && (
        <AttendanceApprovalBackfillModal
          open
          approvalType={kind}
          initialFrom={from}
          initialThrough={through}
          onClose={() => setBackfillOpen(false)}
          onQueued={state.reload}
          onDeny={state.deny}
        />
      )}
      {!!state.data?.read_failures && (
        <Alert type="warning" showIcon title="部分飞书审批读取未完成，请稍后重试" />
      )}
      <Table
        rowKey="instance_code"
        tableLayout="fixed"
        loading={state.loading}
        dataSource={state.data?.items ?? []}
        scroll={{ x: 680 }}
        onRow={
          canReadApprovalRecords && navigate
            ? row => (row.instance_code ? clickableRow(() => navigate(approvalPath(row.instance_code))) : {})
            : undefined
        }
        pagination={{
          current: page,
          total: state.data?.count ?? 0,
          pageSize: 20,
          onChange: setPage,
        }}
        columns={[
          {
            title: "审批编号",
            dataIndex: "serial_number",
            width: 140,
            ellipsis: true,
            render: (value: string | null | undefined, row) =>
              canReadApprovalRecords && navigate && row.instance_code ? (
                <Button
                  type="link"
                  size="small"
                  style={{ paddingInline: 0, height: "auto" }}
                  onClick={() => navigate(approvalPath(row.instance_code))}
                >
                  {value || "待读取"}
                </Button>
              ) : (
                value || "—"
              ),
          },
          {
            title: kind === "LEAVE" ? "请假类型" : "加班类型",
            key: "kind",
            width: 120,
            render: (_, row) => (
              <ClampedCellText
                text={kind === "LEAVE" ? row.form_detail?.leave_type : row.form_detail?.overtime_type}
              />
            ),
          },
          {
            title: "实际发生时段",
            key: "period",
            width: 220,
            render: (_, row) => {
              const start = row.form_detail?.start_at ? formatDateTime(row.form_detail.start_at) : "";
              const end = row.form_detail?.end_at ? formatDateTime(row.form_detail.end_at) : "";
              return <ClampedCellText text={start || end ? `${start || "—"} ~ ${end || "—"}` : "待核对"} />;
            },
          },
          {
            title: "时长",
            key: "duration",
            width: 90,
            render: (_, row) => {
              const duration = row.form_detail?.duration;
              if (!duration) return "—";
              const unit = row.form_detail?.duration_unit ?? "";
              const unitLabel = durationUnitLabels[unit.toLowerCase()] ?? unit;
              return `${duration} ${unitLabel}`.trim();
            },
          },
          { title: "审批状态", key: "status", width: 110, render: () => "已通过且有效" },
        ]}
      />
    </Space>
  );
}

export function PersonAttendanceRecords({
  personId,
  canReadApprovalRecords = false,
  navigate,
  persistedState,
  onPersistChange,
}: {
  personId: number;
  canReadApprovalRecords?: boolean;
  navigate?: (path: string) => void;
  persistedState?: Partial<PersonAttendanceViewState>;
  onPersistChange?: (next: PersonAttendanceViewState) => void;
}) {
  const { message } = App.useApp();
  const [defaultView] = useState<PersonAttendanceViewState>(defaultAttendanceViewState);
  const [localView, setLocalView] = usePersistedEntityState<PersonAttendanceViewState>(
    "detail.person.attendance",
    personId,
    defaultView,
    { enabled: !onPersistChange, normalize: normalizeAttendanceViewState },
  );
  const view = onPersistChange
    ? normalizeAttendanceViewState(persistedState, defaultView)
    : localView;
  const updateView = useCallback(
    (updater: (prev: PersonAttendanceViewState) => PersonAttendanceViewState) => {
      if (onPersistChange) {
        onPersistChange(updater(view));
      } else {
        setLocalView(updater);
      }
    },
    [onPersistChange, setLocalView, view],
  );
  const month = useMemo(() => dayjs(`${view.month}-01`).startOf("month"), [view.month]);
  const { mode, range, subTab } = view;
  const from = mode === "month" ? month.format("YYYY-MM-DD") : range[0];
  const through = mode === "month" ? month.endOf("month").format("YYYY-MM-DD") : range[1];
  const state = useResource<Schema["PersonAttendance"] | Schema["PersonDailyRecords"]>(
    useCallback(
      (signal: AbortSignal) =>
        mode === "month"
          ? hrApi.personAttendance(personId, month.format("YYYY-MM"), signal)
          : hrApi.personDailyRecords(personId, from, through, signal),
      [personId, mode, month, from, through],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const mutation = useMutation(state.deny);
  const { reset: resetMutation } = mutation;
  const monthly = state.data && "month" in state.data ? state.data : undefined;
  const errors = state.data && "read_errors" in state.data ? state.data.read_errors : [];
  const currentMonth = new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
  }).format(new Date());
  const currentMonthStart = dayjs(`${currentMonth}-01`).startOf("month");
  const isFutureSelectedMonth = month.isAfter(currentMonthStart, "month");
  return (
    <Flex vertical gap={16} style={{ width: "100%", minWidth: 0 }}>
      <Flex gap={12} wrap align="center">
        <Segmented
          aria-label="出勤日期筛选方式"
          value={mode}
          onChange={(value) => {
            resetMutation();
            updateView((prev) => ({ ...prev, mode: value === "range" ? "range" : "month" }));
          }}
          options={[
            { value: "month", label: "按月" },
            { value: "range", label: "自定义日期" },
          ]}
        />
        {mode === "month" ? (
          <>
            <label htmlFor={`person-${personId}-attendance-month`}>统计月份</label>
            <DatePicker
              id={`person-${personId}-attendance-month`}
              picker="month"
              value={month}
              allowClear={false}
              disabledDate={(candidate) => candidate.startOf("month").isAfter(currentMonthStart, "month")}
              onChange={(value) => {
                if (!value) return;
                resetMutation();
                const nextMonth = value.startOf("month");
                updateView((prev) => ({ ...prev, month: nextMonth.format("YYYY-MM") }));
              }}
            />
            {monthly?.can_refresh === true && !isFutureSelectedMonth && (
              <Button
                loading={mutation.pending}
                onClick={() =>
                  void mutation.run(
                    () => hrApi.refreshPersonAttendance(personId, month.format("YYYY-MM")),
                    () => {
                      void message.success?.(
                        month.format("YYYY-MM") === currentMonth ? "本月出勤已刷新" : "所选月份出勤已重读",
                      );
                      state.reload();
                    },
                  )
                }
              >
                {month.format("YYYY-MM") === currentMonth ? "刷新本月出勤" : "重读所选月份出勤"}
              </Button>
            )}
          </>
        ) : (
          <DateRangePicker
            aria-label="出勤日期区间"
            style={{ width: 256, maxWidth: "100%" }}
            value={[dayjs(from), dayjs(through)]}
            allowClear={false}
            onChange={(value) => {
              if (!value?.[0] || !value[1]) return;
              resetMutation();
              updateView((prev) => ({
                ...prev,
                range: [value[0]!.format("YYYY-MM-DD"), value[1]!.format("YYYY-MM-DD")],
              }));
            }}
          />
        )}
        <Button loading={state.loading} onClick={state.reload}>刷新查询</Button>
      </Flex>
      {(state.error || mutation.error) && (
        <Alert type="error" title={state.error?.message || mutation.error?.message} />
      )}
      {(monthly?.failure_reason || errors.length > 0) && (
        <Alert
          type="warning"
          title={
            monthly
              ? "最近一次读取失败，保留上次成功数据"
              : "所选日期区间内部分月份考勤读取失败"
          }
          description={
            monthly ? (
              <>
                {monthly.last_success_at
                  ? `数据截至 ${formatDateTime(monthly.last_success_at)}`
                  : "尚无历史成功读取记录"}
                {monthly.failure_reason && ` · 原因：${formatFailureReason(monthly.failure_reason)}`}
              </>
            ) : (
              errors
                .map((item) => `${item.month}：${formatFailureReason(item.error_code)}`)
                .join("；")
            )
          }
        />
      )}
      <Tabs
        destroyOnHidden
        activeKey={subTab}
        onChange={(key) => updateView((prev) => ({ ...prev, subTab: isAttendanceSubTab(key) ? key : "daily" }))}
        items={[
          {
            key: "daily",
            label: "每日打卡",
            children: (
              <Space orientation="vertical" style={{ width: "100%", minWidth: 0 }}>
                {monthly && (
                  <Descriptions
                    bordered
                    size="small"
                    column={{ xs: 1, sm: 2 }}
                    style={{ width: "100%" }}
                    items={[
                      {
                        key: "hours",
                        label: "月度总工时",
                        children: formatMetricWithRaw(monthly.total_hours, monthly.raw_total_hours, "小时", "未取得工时"),
                      },
                      {
                        key: "days",
                        label: "月度出勤天数",
                        children: formatMetricWithRaw(monthly.total_days, monthly.raw_total_days, "天", "未汇总"),
                      },
                      {
                        key: "source",
                        label: "资料来源",
                        children: attendanceSourceLabels[monthly.source] ?? monthly.source,
                      },
                      {
                        key: "read",
                        label: "最近读取时间",
                        children: formatDateTime(monthly.read_at),
                      },
                      {
                        key: "leave_days",
                        label: "月度请假天数",
                        children: `${formatCleanDecimal(monthly.summary?.leave_days) || "0"} 天`,
                      },
                      {
                        key: "overtime_hours",
                        label: "月度加班总时长",
                        children: `${formatCleanDecimal(monthly.summary?.overtime_hours) || "0"} 小时`,
                      },
                      ...(monthly.summary?.required_days
                        ? [{ key: "required_days", label: "应出勤天数", children: `${formatCleanDecimal(monthly.summary.required_days)} 天` }]
                        : []),
                      ...(monthly.summary?.actual_days && !isNumericallyEqual(monthly.summary.actual_days, monthly.total_days)
                        ? [{ key: "actual_days", label: "实际出勤天数", children: `${formatCleanDecimal(monthly.summary.actual_days)} 天` }]
                        : []),
                      ...(monthly.summary?.late_count != null
                        ? [{ key: "late_count", label: "迟到次数", children: `${monthly.summary.late_count} 次` }]
                        : []),
                      ...(monthly.summary?.early_count != null
                        ? [{ key: "early_count", label: "早退次数", children: `${monthly.summary.early_count} 次` }]
                        : []),
                      ...(monthly.summary?.lack_count != null
                        ? [{ key: "lack_count", label: "缺卡次数", children: `${monthly.summary.lack_count} 次` }]
                        : []),
                      ...(monthly.summary?.absent_days != null
                        ? [{ key: "absent_days", label: "旷工天数", children: `${formatCleanDecimal(monthly.summary.absent_days) || "0"} 天` }]
                        : []),
                    ]}
                  />
                )}
                <Table
                  aria-label="每日打卡明细"
                  rowKey="date"
                  loading={state.loading}
                  dataSource={state.data?.daily ?? []}
                  scroll={{ x: 640 }}
                  pagination={false}
                  locale={{
                    emptyText:
                      state.data?.state === "FAILED"
                        ? "所选时段打卡资料读取失败"
                        : state.data?.state === "NOT_CONNECTED"
                          ? "所选时段尚未读取飞书打卡资料"
                          : "所选时段暂无打卡记录",
                  }}
                  columns={[
                    { title: "日期", dataIndex: "date", width: 120 },
                    { title: "状态", dataIndex: "status", width: 140, render: renderAttendanceStatus },
                    {
                      title: "明细",
                      dataIndex: "values",
                      render: (value, row) => (
                        <ClampedCellText text={formatDailyValues(value, row.date)} />
                      ),
                    },
                  ]}
                />
                {monthly?.history?.length ? (
                  <Table
                    aria-label="出勤读取历史"
                    rowKey={(row, index) => `${row.version ?? index}-${row.read_at ?? "none"}`}
                    dataSource={monthly.history}
                    scroll={{ x: 760 }}
                    pagination={false}
                    expandable={{
                      rowExpandable: (row) => Boolean(row.daily?.length),
                      expandedRowRender: (row) => (
                        <Table
                          aria-label={`批次${row.version ?? ""}每日明细`}
                          size="small"
                          rowKey="date"
                          pagination={false}
                          dataSource={row.daily ?? []}
                          columns={[
                            { title: "日期", dataIndex: "date", width: 120 },
                            {
                              title: "状态",
                              dataIndex: "status",
                              width: 140,
                              render: renderAttendanceStatus,
                            },
                            {
                              title: "明细",
                              dataIndex: "values",
                              render: (value, dailyRow) => (
                                <ClampedCellText text={formatDailyValues(value, dailyRow.date)} />
                              ),
                            },
                          ]}
                        />
                      ),
                    }}
                    columns={[
                      { title: "读取时间", dataIndex: "read_at", width: 152, render: formatDateTime },
                      {
                        title: "读取方式",
                        key: "mode",
                        width: 156,
                        render: (_, row) =>
                          `${readModeLabels[row.read_mode ?? ""] ?? "历史读取"}${row.is_original_snapshot ? " · 3日原始快照" : ""}`,
                      },
                      { title: "版本", dataIndex: "version", width: 64, render: (value) => value ?? "—" },
                      {
                        title: "读取结果",
                        dataIndex: "state",
                        width: 220,
                        render: (value, row) => (
                          <ClampedCellText
                            text={
                              value === "FAILED"
                                ? `失败${row.failure_reason ? `（${formatFailureReason(row.failure_reason)}）` : ""}`
                                : value === "SUCCESS"
                                  ? "成功"
                                  : "待核对"
                            }
                          />
                        ),
                      },
                      {
                        title: "总工时",
                        dataIndex: "total_hours",
                        render: (v, row) => formatMetricWithRaw(v, row.raw_total_hours, "小时", "—"),
                      },
                      {
                        title: "出勤天数",
                        dataIndex: "total_days",
                        render: (v, row) => formatMetricWithRaw(v, row.raw_total_days, "天", "—"),
                      },
                      {
                        title: "逐日明细数",
                        key: "daily_count",
                        render: (_, row) => (row.daily?.length ? `${row.daily.length} 天` : "—"),
                      },
                      {
                        title: "来源",
                        dataIndex: "source",
                        render: (value: string) => attendanceSourceLabels[value] ?? value,
                      },
                    ]}
                  />
                ) : null}
              </Space>
            ),
          },
          ...(
            [
              ["LEAVE", "请假记录"],
              ["OVERTIME", "加班记录"],
            ] as const
          ).map(([kind, label]) => ({
            key: kind,
            label,
            children: (
              <PersonalApprovals
                key={`${personId}-${kind}-${from}-${through}`}
                personId={personId}
                kind={kind}
                from={from}
                through={through}
                canReadApprovalRecords={canReadApprovalRecords}
                navigate={navigate}
              />
            ),
          })),
        ]}
      />
    </Flex>
  );
}
