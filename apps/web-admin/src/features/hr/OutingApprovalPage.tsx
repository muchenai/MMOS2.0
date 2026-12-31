import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, App, Button, Descriptions, Modal, Select, Space, Table, Tag, Tooltip } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { DateRangePicker, EntityListPage, FilterPanel, SummaryCards } from "@mmos/ui";
import { erpApi } from "../../shared/api/client";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ApiError, result, type Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { AttendanceApprovalBackfillModal } from "./AttendanceApprovalBackfillModal";
import { formatBackfillProgressText } from "./approvalBackfillProgress";
import { formatUnmatchedSubjectRef, unmatchedReasonText } from "./approvalUnmatched";

const base = "/api/v1/integrations/feishu/outing-approvals";
const labels: Record<string, string> = {
  PENDING: "审批中", APPROVED: "已通过", REJECTED: "已驳回", CANCELED: "已撤销",
  REVERTED: "已撤销", DELETED: "已删除", READ: "已读取", NOT_READ: "待读取",
  FAILED: "读取失败", LOCAL_RECORDED: "已记录本地试提交", LOCAL_FAILED: "本地试提交失败",
};
const feishuStatusFilterOptions = ["PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED", "REVERTED"] as const;
const readStatusFilterOptions = ["READ", "NOT_READ", "FAILED"] as const;
const feishuReadinessMessages: Record<Schema["OutingPage"]["feishu_readiness"], string> = {
  READY: "HR 飞书应用和审批同步配置已就绪。",
  PROFILE_NOT_HR: "当前后端仍使用旧审批应用配置，请切换到 HR 飞书应用。",
  APP_NOT_CONFIGURED: "HR 飞书应用凭据尚未配置。",
  TENANT_NOT_CONFIGURED: "飞书租户范围未配置或不唯一。",
  SYNC_CONFIG_NOT_READY: "HR 飞书同步配置尚未启用或公司范围待核对。",
};
const stamp = (value: string | null) => value ? formatDateTime(value) : "—";

function Source({ value }: { value: Schema["OutingRecord"]["source"] }) {
  return value === "LOCAL_TEST" ? <Tag color="blue">测试 · 本地</Tag> : <Tag>飞书</Tag>;
}

function formatOutingApplicant(row: Schema["OutingRecord"]): string {
  if (row.applicant) return row.applicant;
  if (row.status === "FAILED") return "读取失败";
  if (row.status === "NOT_READ") return "待读取";
  if (row.status === "READ") return formatUnmatchedSubjectRef(row);
  return "—";
}

function OutingDetail({ id, onClose, onChanged, onDenied }: { id: number; onClose: () => void; onChanged: () => void; onDenied: (error: Error) => void }) {
  const { message } = App.useApp();
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    "/api/v1/integrations/feishu/outing-approvals/{record_id}",
    { params: { path: { record_id: id } }, signal },
  )), [id]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnPermissionRefresh: true });
  const action = useMutation(state.deny);
  useEffect(() => {
    if (!(state.error instanceof ApiError)) return;
    if ([401, 403].includes(state.error.status)) onDenied(state.error);
    if (state.error.status === 404) { onClose(); onChanged(); }
  }, [state.error, onClose, onChanged, onDenied]);
  const [queued, setQueued] = useState(false);
  const row = state.data;
  async function retry() {
    await action.run(() => result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/{record_id}/retry-read", {
      params: { path: { record_id: id } },
    })), () => {
      setQueued(true);
      state.reload();
      onChanged();
    });
  }
  async function rematch() {
    await action.run(() => result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/{record_id}/rematch", {
      params: { path: { record_id: id } },
    })), (updated) => {
      if (updated.applicant) {
        void message.success?.(`已完成人员匹配：${updated.applicant}`);
      } else {
        const latestReason = unmatchedReasonText(updated);
        void message.info?.(latestReason ? `已重读，仍未匹配：${latestReason}` : "已重读，外出审批仍未匹配人员");
      }
      state.reload();
      onChanged();
    });
  }
  const unmatchedReason = row ? unmatchedReasonText(row) : undefined;
  return <Modal open centered width={640} title="外出申请详情" footer={null} onCancel={onClose}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" style={{ width: "100%" }}>
      {queued && <Alert type="info" showIcon title="重试已受理，请刷新查看读取结果" action={<Button onClick={() => { state.reload(); onChanged(); }}>刷新</Button>} />}
      {row.status === "FAILED" && <Alert type="warning" showIcon title="飞书详情读取失败"
        action={<Space>
          {row.can_retry && <Button loading={action.pending} onClick={() => void retry()}>重试读取</Button>}
          {row.can_rematch && <Button size="small" loading={action.pending} onClick={() => void rematch()}>重新匹配</Button>}
        </Space>} />}
      {!row.applicant && row.status === "READ" && <Alert type="warning" showIcon title="外出审批尚未匹配人员"
        description={<Space orientation="vertical" size={4} style={{ width: "100%" }}>
          {unmatchedReason && <div>未匹配原因：{unmatchedReason}</div>}
          {(row.subject_ref_name || row.subject_ref_employee_no) && (
            <div>
              飞书原单参考：{[
                row.subject_ref_name ? `姓名：${row.subject_ref_name}` : null,
                row.subject_ref_employee_no ? `飞书工号：${row.subject_ref_employee_no}` : null,
              ].filter(Boolean).join(" / ")}（仅作核对参考，未自动绑定人员主库）
            </div>
          )}
          <div>系统不会按姓名自动绑定人员，请在人员主库核对或联系管理员核对后点击「重新匹配」。</div>
        </Space>}
        action={row.can_rematch && <Button size="small" type="primary" loading={action.pending} onClick={() => void rematch()}>重新匹配</Button>} />}
      {action.error && <Alert type="error" title={action.error.message} />}
      <Descriptions column={1} bordered size="small" styles={{ label: { whiteSpace: "nowrap", width: 168 } }} items={[
        { key: "source", label: "来源", children: <Source value={row.source} /> },
        { key: "serial", label: "飞书单号", children: row.serial_number ?? "—" },
        { key: "state", label: "飞书审批状态", children: row.feishu_status ? labels[row.feishu_status] ?? row.feishu_status : "—" },
        { key: "read", label: "MMOS 记录状态", children: labels[row.status] },
        { key: "person", label: "申请人", children: formatOutingApplicant(row) },
        ...(row.source === "LOCAL_TEST" ? [
          { key: "approver", label: "审批人", children: "本地试提交未分配审批人" },
        ] : []),
        ...(row.form ? [
          { key: "type", label: "外出类型", children: "因公外出" },
          { key: "start", label: "开始时间（北京时间）", children: stamp(row.form.start_at) },
          { key: "end", label: "结束时间（北京时间）", children: stamp(row.form.end_at) },
          { key: "hours", label: "时长", children: row.form.duration_hours + " 小时" },
          { key: "reason", label: "外出事由", children: <span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{row.form.reason}</span> },
          { key: "photos", label: "外出拍照", children: row.form.image_count + " 张" },
        ] : []),
      ]} />
    </Space>}
  </Modal>;
}

type OutingFeishuStatus = (typeof feishuStatusFilterOptions)[number];
type OutingReadStatus = (typeof readStatusFilterOptions)[number];
type OutingFiltersState = {
  offset: number;
  q: string;
  feishuStatus?: OutingFeishuStatus;
  readStatus?: OutingReadStatus;
  occurredFrom?: string;
  occurredTo?: string;
};

const DEFAULT_OUTING_FILTERS: OutingFiltersState = {
  offset: 0,
  q: "",
  feishuStatus: undefined,
  readStatus: undefined,
  occurredFrom: undefined,
  occurredTo: undefined,
};

const VALID_FEISHU_STATUSES = new Set<OutingFeishuStatus>(feishuStatusFilterOptions);
const VALID_READ_STATUSES = new Set<OutingReadStatus>(readStatusFilterOptions);

function normalizeOutingFilters(raw: unknown, fallback: OutingFiltersState): OutingFiltersState {
  if (typeof raw === "number" && Number.isInteger(raw) && raw >= 0) {
    return { ...fallback, offset: raw };
  }
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<OutingFiltersState>;
  return {
    offset: typeof candidate.offset === "number" && Number.isInteger(candidate.offset) && candidate.offset >= 0 ? candidate.offset : 0,
    q: typeof candidate.q === "string" ? candidate.q : "",
    feishuStatus:
      typeof candidate.feishuStatus === "string" && VALID_FEISHU_STATUSES.has(candidate.feishuStatus as OutingFeishuStatus)
        ? (candidate.feishuStatus as OutingFeishuStatus)
        : undefined,
    readStatus:
      typeof candidate.readStatus === "string" && VALID_READ_STATUSES.has(candidate.readStatus as OutingReadStatus)
        ? (candidate.readStatus as OutingReadStatus)
        : undefined,
    occurredFrom: typeof candidate.occurredFrom === "string" && candidate.occurredFrom ? candidate.occurredFrom : undefined,
    occurredTo: typeof candidate.occurredTo === "string" && candidate.occurredTo ? candidate.occurredTo : undefined,
  };
}

export function OutingApprovalPage() {
  const { message } = App.useApp();
  const [filtersState, setFiltersState, resetFilters] = usePersistedState<OutingFiltersState>(
    "hr.approvals.OUTING_REQUEST",
    DEFAULT_OUTING_FILTERS,
    { normalize: normalizeOutingFilters },
  );
  const { offset, q, feishuStatus, readStatus, occurredFrom, occurredTo } = filtersState;
  const [detail, setDetail] = useState<number>();
  const [backfillOpen, setBackfillOpen] = useState(false);
  const [failureModalOpen, setFailureModalOpen] = useState(false);
  const occurredRange: [Dayjs | null, Dayjs | null] | null =
    occurredFrom || occurredTo
      ? [
          occurredFrom ? dayjs(occurredFrom) : null,
          occurredTo ? dayjs(occurredTo) : null,
        ]
      : null;
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(base, {
    params: {
      query: {
        offset,
        limit: 20,
        ...(q ? { q } : {}),
        ...(feishuStatus ? { feishu_status: feishuStatus } : {}),
        ...(readStatus ? { status: readStatus } : {}),
        ...(occurredFrom ? { occurred_from: occurredFrom } : {}),
        ...(occurredTo ? { occurred_to: occurredTo } : {}),
      },
    },
    signal,
  })), [offset, q, feishuStatus, readStatus, occurredFrom, occurredTo]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnPermissionRefresh: true });
  const currentPage = Math.floor(offset / 20) + 1;
  const handleClampPage = useCallback((nextPage: number) => {
    const nextOffset = (nextPage - 1) * 20;
    setFiltersState(prev => (prev.offset === nextOffset ? prev : { ...prev, offset: nextOffset }));
  }, [setFiltersState]);
  useClampPage(state.data?.count, currentPage, 20, handleClampPage);
  const sync = useMutation(state.deny);
  const rematchRow = useMutation(state.deny);
  const [rematchingId, setRematchingId] = useState<number>();
  const isBackfillActive = Boolean(
    state.data &&
      (state.data.history_read_state === "READING" ||
        (state.data.pending_reads ?? 0) > 0 ||
        state.data.feishu_pending_reads),
  );
  const wasBackfillActive = useRef(false);
  useEffect(() => {
    if (wasBackfillActive.current && !isBackfillActive && state.data && !state.error) {
      const progress = state.data.history_progress;
      const hasFailures =
        state.data.history_read_state === "FAILED" ||
        (state.data.read_failures ?? 0) > 0 ||
        (progress?.failed_count ?? 0) > 0;
      if (hasFailures) {
        void message.warning?.("外出审批历史补读存在失败项，请查看顶部提示");
      } else {
        const countText =
          progress && progress.discovered_count > 0
            ? `（已读取 ${progress.completed_count} / 共发现 ${progress.discovered_count} 条）`
            : "";
        void message.success?.(`外出审批同步/补读已完成${countText}`);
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
  useEffect(() => {
    const close = () => { setDetail(undefined); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  const canBackfill = Boolean(state.data?.can_backfill);
  const hasFilters = Boolean(q || feishuStatus || readStatus || occurredFrom || occurredTo);
  const filters = <div className="hr-approval-filters"><FilterPanel onClear={hasFilters ? resetFilters : undefined}>
    <ControlledSearchInput
      aria-label="搜索外出审批"
      placeholder="飞书单号或申请人"
      maxLength={128}
      value={q}
      trim={false}
      submitOnEmptyChange
      onSearch={value => setFiltersState(prev => ({ ...prev, q: value, offset: 0 }))}
    />
    <Select
      aria-label="飞书审批状态"
      placeholder="飞书审批状态"
      value={feishuStatus}
      allowClear
      style={{ minWidth: 150 }}
      options={feishuStatusFilterOptions.map(value => ({ value, label: labels[value] }))}
      onChange={value => setFiltersState(prev => ({ ...prev, feishuStatus: value, offset: 0 }))}
    />
    <Select
      aria-label="读取状态"
      placeholder="读取状态"
      value={readStatus}
      allowClear
      style={{ minWidth: 150 }}
      options={readStatusFilterOptions.map(value => ({ value, label: labels[value] }))}
      onChange={value => setFiltersState(prev => ({ ...prev, readStatus: value, offset: 0 }))}
    />
    <Button loading={state.loading} onClick={state.reload}>刷新</Button>
    <Tooltip title="仅快速同步近 24 小时内的飞书审批变动；如需补拉更早历史记录，请点击右侧「补读历史审批」">
      <Button loading={sync.pending} onClick={() => void sync.run(
        () => result(erpApi.POST('/api/v1/integrations/feishu/outing-approvals/sync', {})),
        (res) => {
          void message.success?.(res.queued ? "已提交近 24 小时飞书外出记录同步任务，后台正在异步拉取并自动刷新…" : "飞书外出记录同步完成");
          state.reload();
        },
      )}>同步近24小时</Button>
    </Tooltip>
    {canBackfill && <Button onClick={() => setBackfillOpen(true)}>补读历史审批</Button>}
    <DateRangePicker
      aria-label="外出日期"
      allowEmpty={[true, true]}
      placeholder={["外出日期起", "外出日期止"]}
      value={occurredRange}
      onChange={dates => {
        setFiltersState(prev => ({
          ...prev,
          occurredFrom: dates?.[0]?.format("YYYY-MM-DD"),
          occurredTo: dates?.[1]?.format("YYYY-MM-DD"),
          offset: 0,
        }));
      }}
    />
  </FilterPanel></div>;
  const showProgressBanner = Boolean(
    state.data &&
      ((state.data.history_read_state && state.data.history_read_state !== "COMPLETED") ||
        (state.data.pending_reads ?? 0) > 0),
  );
  const readFailuresCount = state.data?.read_failures ?? 0;
  const mergeFailureIntoProgress = Boolean(
    showProgressBanner &&
      state.data?.history_read_state === "FAILED" &&
      readFailuresCount > 0,
  );
  const progressTitle = state.data
    ? formatBackfillProgressText(
        state.data.history_read_state,
        state.data.history_progress,
        state.data.pending_reads,
      )
    : "";
  const mergedProgressTitle = mergeFailureIntoProgress
    ? `${progressTitle}（共 ${readFailuresCount} 条读取失败，当前结果可能尚未完整）`
    : progressTitle;
  const summary = state.data && (
    <SummaryCards
      items={[
        { label: "外出记录总数", value: state.data.count },
        { label: "待读取", value: state.data.pending_reads ?? 0 },
        { label: "读取失败", value: readFailuresCount },
      ]}
    />
  );
  const isClampingPage = Boolean(
    state.data &&
    state.data.count > 0 &&
    state.data.items.length === 0 &&
    offset >= state.data.count,
  );
  return <>
    <EntityListPage title="外出申请" description="可查看审批记录" showHeader={false} className="erp-sticky-list" filters={filters} summary={summary}>
      {!state.data || isClampingPage ? <ResourceState error={isClampingPage ? undefined : state.error} reload={state.reload} /> : <Space orientation="vertical" style={{ width: "100%" }}>
        {sync.error && <Alert type="error" showIcon title={sync.error.message} />}
        {rematchRow.error && <Alert type="error" showIcon title={rematchRow.error.message} />}
        {!state.data.feishu_configured && <Alert type="warning" showIcon title="飞书外出审批读取未配置" description={feishuReadinessMessages[state.data.feishu_readiness]} />}
        {state.data.feishu_configured && !state.data.observation_enabled && <Alert type="info" showIcon title="飞书外出审批实时同步暂未开启" description="页面仍可查看已保存的外出记录，如需获取最新审批状态可点击上方「同步近24小时」手动更新。" />}
        {showProgressBanner && (
          <Alert
            type={state.data.history_read_state === "FAILED" ? "warning" : "info"}
            showIcon
            title={mergedProgressTitle}
            action={
              <Space size="small" wrap>
                {(mergeFailureIntoProgress || state.data.history_read_state === "FAILED") && (
                  <Button size="small" onClick={() => setFailureModalOpen(true)}>查看失败明细</Button>
                )}
                {canBackfill && !isBackfillActive && (
                  <Button size="small" onClick={() => setBackfillOpen(true)}>补读历史审批</Button>
                )}
              </Space>
            }
          />
        )}
        {readFailuresCount > 0 && !mergeFailureIntoProgress && (
          <Alert
            type="warning"
            showIcon
            title={`部分外出审批读取失败（${readFailuresCount} 条），当前结果可能尚未完整`}
            action={
              <Space size="small" wrap>
                <Button size="small" onClick={() => setFailureModalOpen(true)}>查看失败明细</Button>
                {canBackfill && !isBackfillActive && (
                  <Button size="small" onClick={() => setBackfillOpen(true)}>补读历史审批</Button>
                )}
              </Space>
            }
          />
        )}
        {!showProgressBanner && state.data.feishu_pending_reads && <Alert type="info" showIcon title="有飞书外出审批等待读取" />}
        <Table<Schema["OutingRecord"]> sticky bordered rowKey="id" loading={state.loading} dataSource={state.data.items} scroll={{ x: 1180 }}
          locale={{ emptyText: state.data.feishu_configured ? "暂无已读取且在当前权限范围内的外出记录" : "暂无本地测试记录" }}
          pagination={{ current: currentPage, total: state.data.count, pageSize: 20, showSizeChanger: false, onChange: page => setFiltersState(prev => ({ ...prev, offset: (page - 1) * 20 })) }}
          columns={[
            { title: "来源", width: 92, render: (_, row) => <Source value={row.source} /> },
            {
              title: "飞书单号",
              width: 144,
              ellipsis: true,
              render: (_, row) =>
                row.serial_number ? (
                  <Button type="link" size="small" style={{ paddingInline: 0, height: "auto" }} onClick={() => setDetail(row.id)}>
                    {row.serial_number}
                  </Button>
                ) : (
                  "—"
                ),
            },
            {
              title: "申请人",
              width: 112,
              ellipsis: true,
              render: (_, row) => {
                const label = formatOutingApplicant(row);
                const reason = !row.applicant && row.status === "READ" ? unmatchedReasonText(row) : undefined;
                return reason ? <Tooltip title={reason}><span>{label}</span></Tooltip> : label;
              },
            },
            {
              title: "开始时间",
              width: 156,
              onCell: () => ({ style: { whiteSpace: "nowrap" } }),
              render: (_, row) => stamp(row.start_at),
            },
            {
              title: "结束时间",
              width: 156,
              onCell: () => ({ style: { whiteSpace: "nowrap" } }),
              render: (_, row) => stamp(row.end_at),
            },
            { title: "时长（小时）", width: 104, onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (_, row) => row.duration_hours ?? "—" },
            { title: "飞书审批状态", width: 112, render: (_, row) => row.feishu_status ? labels[row.feishu_status] ?? row.feishu_status : "—" },
            { title: "MMOS 记录状态", width: 116, render: (_, row) => labels[row.status] },
            {
              title: "操作",
              key: "actions",
              width: 188,
              fixed: "right",
              onCell: () => ({ style: { whiteSpace: "nowrap" } }),
              render: (_, row) => (
                <div style={{ display: "inline-flex", alignItems: "center", gap: 4, whiteSpace: "nowrap" }}>
                  <Button type="link" size="small" style={{ paddingInline: 4 }} onClick={() => setDetail(row.id)}>查看详情</Button>
                  {row.can_rematch && (
                    <Button
                      type="link"
                      size="small"
                      style={{ paddingInline: 4 }}
                      loading={rematchRow.pending && rematchingId === row.id}
                      onClick={() => {
                        setRematchingId(row.id);
                        void rematchRow.run(
                          () => result(erpApi.POST("/api/v1/integrations/feishu/outing-approvals/{record_id}/rematch", {
                            params: { path: { record_id: row.id } },
                          })),
                          (updated) => {
                            setRematchingId(undefined);
                            if (updated.applicant) {
                              void message.success?.(`已完成人员匹配：${updated.applicant}`);
                            } else {
                              const latestReason = unmatchedReasonText(updated);
                              void message.info?.(latestReason ? `已重读，仍未匹配：${latestReason}` : "已重读，外出审批仍未匹配人员");
                            }
                            state.reload();
                          },
                        );
                      }}
                    >
                      重新匹配
                    </Button>
                  )}
                </div>
              ),
            },
          ]} />
      </Space>}
    </EntityListPage>
    {detail !== undefined && <OutingDetail key={detail} id={detail} onClose={() => setDetail(undefined)} onChanged={state.reload} onDenied={state.deny} />}
    <Modal
      open={failureModalOpen}
      centered
      width={620}
      title={readFailuresCount > 0 ? `外出审批读取失败说明（共 ${readFailuresCount} 条）` : "外出审批读取失败说明"}
      onCancel={() => setFailureModalOpen(false)}
      footer={
        <Space>
          {readFailuresCount > 0 && (
            <Button
              onClick={() => {
                setFailureModalOpen(false);
                setFiltersState(prev => ({ ...prev, readStatus: "FAILED", offset: 0 }));
              }}
            >
              筛选读取失败记录
            </Button>
          )}
          {canBackfill && !isBackfillActive && (
            <Button
              type="primary"
              onClick={() => {
                setFailureModalOpen(false);
                setBackfillOpen(true);
              }}
            >
              重新补读历史审批
            </Button>
          )}
          <Button onClick={() => setFailureModalOpen(false)}>关闭</Button>
        </Space>
      }
    >
      <Alert
        type="warning"
        showIcon
        title={readFailuresCount > 0 ? `当前共有 ${readFailuresCount} 条外出审批读取失败` : "外出审批历史补读未完全成功"}
        description={
          readFailuresCount > 0
            ? "可能因飞书接口限流、网络超时或应用权限受限导致单据详情读取失败。您可点击「筛选读取失败记录」定位具体单据逐条重试，或点击「重新补读历史审批」重新拉取。"
            : "可能因飞书接口限流、网络超时或应用权限受限导致历史补读未完全成功。请确认飞书同步配置与权限后，点击「重新补读历史审批」或稍后重试。"
        }
      />
    </Modal>
    {canBackfill && backfillOpen && (
      <AttendanceApprovalBackfillModal
        open
        approvalType="OUTING_REQUEST"
        initialFrom={occurredFrom}
        initialThrough={occurredTo}
        onClose={() => setBackfillOpen(false)}
        onQueued={state.reload}
        onDeny={state.deny}
      />
    )}
  </>;
}
