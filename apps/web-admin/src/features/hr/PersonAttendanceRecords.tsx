import { useCallback, useState } from "react";
import { Alert, Button, DatePicker, Descriptions, Flex, Segmented, Space, Table, Tabs } from "antd";
import dayjs from "dayjs";
import { hrApi } from "./api";
import { useMutation, useResource } from "../projects/useResource";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { AttendanceApprovalBackfillModal } from "./AttendanceApprovalBackfillModal";
import { formSummary } from "./approvalFormDetail";
import type { Schema } from "../projects/api";

const readModeLabels: Record<string, string> = {
  MANUAL: "本月手动同步",
  PREVIOUS_MONTH: "每月3日自动读取",
  REREAD: "历史月份重读",
};

const attendanceSourceLabels: Record<string, string> = {
  FEISHU_PERSONAL_ATTENDANCE: "飞书个人考勤",
  attendance_month: "月度考勤快照",
};

function formatDailyValues(value: unknown): string {
  if (!value || typeof value !== "object") return value ? String(value) : "—";
  const entries = Object.entries(value as Record<string, unknown>).filter(
    ([, item]) => item !== null && item !== undefined && item !== "",
  );
  if (!entries.length) return "—";
  return entries
    .map(([key, item]) => `${key}: ${typeof item === "object" ? JSON.stringify(item) : String(item)}`)
    .join("；");
}

function PersonalApprovals({
  personId,
  kind,
  from,
  through,
}: {
  personId: number;
  kind: "LEAVE" | "OVERTIME";
  from: string;
  through: string;
}) {
  const [page, setPage] = useState(1);
  const [backfillOpen, setBackfillOpen] = useState(false);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        hrApi.personAttendanceApprovals(personId, kind, from, through, page, signal),
      [personId, kind, from, through, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {state.error && <Alert type="error" title={state.error.message} />}
      {state.data?.history_read_state && state.data.history_read_state !== "COMPLETED" && (
        <Alert
          type="info"
          title={
            state.data.history_read_state === "NOT_READ"
              ? "历史审批尚未补读，当前显示已取得的记录"
              : state.data.history_read_state === "FAILED"
                ? "历史审批补读失败，当前结果尚未完整"
                : "正在补读历史审批，当前结果尚未完整"
          }
          action={
            state.data.history_read_state !== "READING" ? (
              <Button size="small" onClick={() => setBackfillOpen(true)}>
                补读历史审批
              </Button>
            ) : undefined
          }
        />
      )}
      {backfillOpen && (
        <AttendanceApprovalBackfillModal
          open
          initialFrom={from}
          initialThrough={through}
          onClose={() => setBackfillOpen(false)}
          onQueued={state.reload}
          onDeny={state.deny}
        />
      )}
      {!!state.data?.read_failures && (
        <Alert type="warning" title="部分飞书审批读取未完成，请稍后重试" />
      )}
      {!!state.data?.pending_reads && <Alert type="info" title="正在更新飞书审批记录" />}
      <Table
        rowKey="instance_code"
        loading={state.loading}
        dataSource={state.data?.items ?? []}
        scroll={{ x: 650 }}
        pagination={{
          current: page,
          total: state.data?.count ?? 0,
          pageSize: 20,
          onChange: setPage,
        }}
        columns={[
          { title: "审批编号", dataIndex: "serial_number" },
          {
            title: kind === "LEAVE" ? "请假类型" : "加班类型",
            key: "kind",
            render: (_, row) => formSummary(row.form_detail ?? {}).kind,
          },
          {
            title: "实际发生时段",
            key: "period",
            render: (_, row) => formSummary(row.form_detail ?? {}).span || "待核对",
          },
          {
            title: "时长",
            key: "duration",
            render: (_, row) =>
              `${row.form_detail?.duration ?? "—"} ${row.form_detail?.duration_unit ?? ""}`,
          },
          { title: "审批状态", key: "status", render: () => "已通过且有效" },
        ]}
      />
    </Space>
  );
}

export function PersonAttendanceRecords({ personId }: { personId: number }) {
  const [month, setMonth] = useState(() =>
    dayjs(
      new Intl.DateTimeFormat("sv-SE", {
        timeZone: "Asia/Shanghai",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).format(new Date()),
    ).startOf("month"),
  );
  const [mode, setMode] = useState("month");
  const [range, setRange] = useState<[string, string]>([
    month.format("YYYY-MM-DD"),
    month.endOf("month").format("YYYY-MM-DD"),
  ]);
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
  const monthly = state.data && "month" in state.data ? state.data : undefined;
  const errors = state.data && "read_errors" in state.data ? state.data.read_errors : [];
  const currentMonth = new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
  }).format(new Date());
  return (
    <Flex vertical gap={16}>
      <Flex gap={12} wrap align="center">
        <Segmented
          aria-label="出勤日期筛选方式"
          value={mode}
          onChange={setMode}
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
              onChange={(value) => value && setMonth(value.startOf("month"))}
            />
            {monthly?.can_refresh === true && (
              <Button
                loading={mutation.pending}
                onClick={() =>
                  void mutation.run(
                    () => hrApi.refreshPersonAttendance(personId, month.format("YYYY-MM")),
                    state.reload,
                  )
                }
              >
                {month.format("YYYY-MM") === currentMonth ? "刷新本月出勤" : "重读所选月份出勤"}
              </Button>
            )}
          </>
        ) : (
          <DatePicker.RangePicker
            aria-label="出勤日期区间"
            value={[dayjs(from), dayjs(through)]}
            allowClear={false}
            onChange={(value) =>
              value?.[0] &&
              value[1] &&
              setRange([value[0].format("YYYY-MM-DD"), value[1].format("YYYY-MM-DD")])
            }
          />
        )}
        <Button onClick={state.reload}>刷新查询</Button>
      </Flex>
      {(state.error || mutation.error) && (
        <Alert type="error" title={state.error?.message || mutation.error?.message} />
      )}
      {(monthly?.failure_reason || errors.length > 0) && (
        <Alert
          type="warning"
          title="最近一次读取失败，保留上次成功数据"
          description={
            <>
              {monthly?.last_success_at
                ? `数据截至 ${formatDateTime(monthly.last_success_at)}`
                : "尚无历史成功读取记录"}
              {monthly?.failure_reason && ` · 原因：${monthly.failure_reason}`}
            </>
          }
        />
      )}
      <Tabs
        destroyOnHidden
        items={[
          {
            key: "daily",
            label: "每日打卡",
            children: (
              <Space orientation="vertical" style={{ width: "100%" }}>
                {monthly && (
                  <Descriptions
                    bordered
                    size="small"
                    column={2}
                    items={[
                      {
                        key: "hours",
                        label: "月度总工时",
                        children: monthly.total_hours
                          ? `${monthly.total_hours}${monthly.raw_total_hours && monthly.raw_total_hours !== monthly.total_hours ? `（原值 ${monthly.raw_total_hours}）` : ""}`
                          : "未取得工时",
                      },
                      {
                        key: "days",
                        label: "月度出勤天数",
                        children: monthly.total_days
                          ? `${monthly.total_days}${monthly.raw_total_days && monthly.raw_total_days !== monthly.total_days ? `（原值 ${monthly.raw_total_days}）` : ""}`
                          : "未汇总",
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
                    { title: "状态", dataIndex: "status", width: 140, render: (value) => value || "—" },
                    {
                      title: "明细",
                      dataIndex: "values",
                      render: formatDailyValues,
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
                              render: (value) => value || "—",
                            },
                            {
                              title: "明细",
                              dataIndex: "values",
                              render: formatDailyValues,
                            },
                          ]}
                        />
                      ),
                    }}
                    columns={[
                      { title: "读取时间", dataIndex: "read_at", render: formatDateTime },
                      {
                        title: "读取方式",
                        key: "mode",
                        render: (_, row) =>
                          `${readModeLabels[row.read_mode ?? ""] ?? "历史读取"}${row.is_original_snapshot ? " · 3日原始快照" : ""}`,
                      },
                      { title: "版本", dataIndex: "version", render: (value) => value ?? "—" },
                      {
                        title: "读取结果",
                        dataIndex: "state",
                        render: (value, row) =>
                          value === "FAILED"
                            ? `失败${row.failure_reason ? `（${row.failure_reason}）` : ""}`
                            : value === "SUCCESS"
                              ? "成功"
                              : "待核对",
                      },
                      { title: "总工时", dataIndex: "total_hours", render: (v) => v ?? "—" },
                      {
                        title: "出勤天数",
                        dataIndex: "total_days",
                        render: (v, row) =>
                          v
                            ? `${v}${row.raw_total_days && row.raw_total_days !== v ? `（原值 ${row.raw_total_days}）` : ""}`
                            : "—",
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
              />
            ),
          })),
        ]}
      />
    </Flex>
  );
}
