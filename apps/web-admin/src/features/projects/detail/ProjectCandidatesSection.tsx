import { useCallback, useState } from "react";
import { Alert, Button, Flex, Input, Radio, Space, Table, Tag, Tooltip, Typography, type TableColumnsType } from "antd";
import { ApiError } from "../api";
import { useMutation, useResource } from "../useResource";
import { ProjectTrainingAssessmentDialog } from "../../hr/ProjectTrainingPanel";
import { projectTrainingApi, type ProjectCandidateItem, type ProjectCandidatePage } from "../../hr/projectTrainingApi";
import { formatDateTime } from "../../../shared/presentation/dateTime";
import { useClampPage, usePersistedEntityState } from "../../../shared/navigation/usePersistedState";

type StatusFilter = "all" | "pending" | "training" | "passed" | "eliminated" | "abandoned";
const STATUS_FILTERS: readonly StatusFilter[] = ["all", "pending", "training", "passed", "eliminated", "abandoned"];
const PAGE_SIZE_OPTIONS = [10, 20, 50] as const;

interface ProjectCandidatesPersistedState {
  statusFilter: StatusFilter;
  search: string;
  page: number;
  pageSize: number;
}

const DEFAULT_CANDIDATES_STATE: ProjectCandidatesPersistedState = {
  statusFilter: "all",
  search: "",
  page: 1,
  pageSize: 10,
};

function normalizeCandidatesState(
  raw: unknown,
  fallback: ProjectCandidatesPersistedState,
): ProjectCandidatesPersistedState {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const statusFilter =
    typeof obj.statusFilter === "string" && (STATUS_FILTERS as readonly string[]).includes(obj.statusFilter)
      ? (obj.statusFilter as StatusFilter)
      : fallback.statusFilter;
  const search = typeof obj.search === "string" ? obj.search : fallback.search;
  const page = typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page;
  const pageSize =
    typeof obj.pageSize === "number" && (PAGE_SIZE_OPTIONS as readonly number[]).includes(obj.pageSize)
      ? obj.pageSize
      : fallback.pageSize;
  return { statusFilter, search, page, pageSize };
}

const STATUS_META: Record<string, { label: string; color?: string }> = {
  pending: { label: "待签退 / 未到岗", color: "default" },
  training: { label: "培训中", color: "processing" },
  passed: { label: "已通过", color: "success" },
  eliminated: { label: "已淘汰", color: "error" },
  pre_abandoned: { label: "岗前培训中放弃", color: "warning" },
  abandoned: { label: "放弃到岗", color: "warning" },
  terminated: { label: "已退出", color: "default" },
};

const CHECKOUT_META: Record<string, { label: string; color?: string }> = {
  matched: { label: "已签退", color: "blue" },
  declined: { label: "已登记放弃", color: "orange" },
  not_checked_out: { label: "未签退", color: "default" },
};

const WRITEBACK_META: Record<string, { label: string; color?: string }> = {
  pending: { label: "待同步", color: "default" },
  running: { label: "同步中", color: "processing" },
  blocked: { label: "配置待核对", color: "warning" },
  failed: { label: "同步失败", color: "error" },
  succeeded: { label: "已同步飞书", color: "success" },
  superseded: { label: "已替代", color: "default" },
};

const ONBOARDING_META: Record<string, { label: string; color?: string }> = {
  in_progress: { label: "入职办理中", color: "processing" },
  pending_contract: { label: "待签合同", color: "blue" },
  completed: { label: "入职已完成", color: "success" },
  exit_pending: { label: "退出待审批", color: "warning" },
  exited: { label: "已退出入职", color: "default" },
  terminated: { label: "入职已终止", color: "default" },
  link_issue: { label: "入职关联待核对", color: "warning" },
};

/**
 * Project-scoped candidate visibility & training status maintenance section
 * embedded inside ProjectDetail -> ProjectPersonnel tab.
 */
export function ProjectCandidatesSection(props: {
  projectId: number;
  onTrainingSaved?: () => void;
  navigate?: (path: string) => void;
}) {
  return <ProjectCandidatesSectionContent key={props.projectId} {...props} />;
}

function ProjectCandidatesSectionContent({
  projectId,
  onTrainingSaved,
  navigate,
}: {
  projectId: number;
  onTrainingSaved?: () => void;
  navigate?: (path: string) => void;
}) {
  const [viewState, setViewState, resetViewState] = usePersistedEntityState<ProjectCandidatesPersistedState>(
    "detail.projectCandidates",
    projectId,
    DEFAULT_CANDIDATES_STATE,
    { normalize: normalizeCandidatesState },
  );
  const { statusFilter, search, page, pageSize } = viewState;
  const [activeCandidateId, setActiveCandidateId] = useState<number>();
  const mutation = useMutation();

  const [cachedData, setCachedData] = useState<{ projectId: number; page: ProjectCandidatePage }>();

  const load = useCallback(
    async (signal: AbortSignal) => {
      const response = await projectTrainingApi.projectCandidates(
        projectId,
        {
          q: search.trim() || undefined,
          status: statusFilter === "all" ? undefined : statusFilter,
          page,
          page_size: pageSize,
        },
        signal,
      );
      if (!signal.aborted && response && response.counts && Array.isArray(response.items)) {
        setCachedData({ projectId, page: response });
      }
      return response;
    },
    [projectId, search, statusFilter, page, pageSize],
  );
  const state = useResource(load, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const activeCached = cachedData?.projectId === projectId ? cachedData.page : undefined;
  const incomingValid =
    state.data && state.data.counts && Array.isArray(state.data.items) ? state.data : undefined;
  const clampPage = useCallback(
    (nextPage: number) => setViewState((prev) => (prev.page === nextPage ? prev : { ...prev, page: nextPage })),
    [setViewState],
  );
  useClampPage(incomingValid?.total, page, pageSize, clampPage, !state.loading);

  if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) {
    return null;
  }
  const data = incomingValid ?? activeCached;

  if (!data && state.loading) {
    return null;
  }
  if (state.error && !data) {
    return (
      <Alert
        type="error"
        title="加载项目候选人失败"
        description={state.error.message}
        action={
          <Button size="small" onClick={state.reload}>
            重试
          </Button>
        }
      />
    );
  }
  if (!data) {
    return null;
  }

  const refreshAll = () => {
    state.reload();
    onTrainingSaved?.();
  };

  const columns: TableColumnsType<ProjectCandidateItem> = [
    {
      title: "姓名 / 招聘编号",
      key: "identity",
      width: 170,
      render: (_, row) => (
        <div className="roster-identity">
          <strong>{row.name || "—"}</strong>
          <small>{row.recruitment_number || "待核对"}</small>
        </div>
      ),
    },
    {
      title: "应聘岗位 / 地点",
      key: "role",
      width: 150,
      render: (_, row) => (
        <div className="roster-stack">
          <span>{row.role || "—"}</span>
          {row.work_location && <small>{row.work_location}</small>}
        </div>
      ),
    },
    {
      title: "到岗日期（计划 / 实际）",
      key: "arrival",
      width: 175,
      render: (_, row) => (
        <div className="roster-stack roster-dates">
          <span>{row.arrival_date || "—"}</span>
          <small>{row.actual_arrival_date || "未到岗"}</small>
        </div>
      ),
    },
    {
      title: "签退状态",
      key: "checkout",
      width: 145,
      render: (_, row) => {
        const meta = CHECKOUT_META[row.checkout_state] ?? { label: row.checkout_state };
        return (
          <div className="roster-stack">
            <Tag color={meta.color}>{meta.label}</Tag>
            {row.training_location && <small>{row.training_location}</small>}
            {row.checkout_submitted_at && <small>{formatDateTime(row.checkout_submitted_at)}</small>}
          </div>
        );
      },
    },
    {
      title: "培训排期 / 截止",
      key: "schedule",
      width: 190,
      render: (_, row) => {
        const training = row.project_training;
        if (!training) {
          return (
            <div className="roster-stack">
              <span>周期 {row.configured_training_days} 个工作日</span>
              <small>签退后锁定排期</small>
            </div>
          );
        }
        return (
          <div className="roster-stack">
            <Space size={4} wrap>
              <span>锁定 {training.locked_days} 天</span>
              {training.overdue && <Tag color="red">已逾期</Tag>}
            </Space>
            <small>
              {training.started_on} 至 {training.deadline_on || "日期待补齐"}
            </small>
            {training.calendar_issue && <Tag color="warning">日历待补齐</Tag>}
          </div>
        );
      },
    },
    {
      title: "当前状态 / 入职衔接",
      key: "status",
      width: 190,
      render: (_, row) => {
        const statusMeta = STATUS_META[row.candidate_status] ?? {
          label: row.first_day_status || row.candidate_status,
        };
        const onboardingMeta = row.onboarding_status
          ? ONBOARDING_META[row.onboarding_status] ?? { label: row.onboarding_status }
          : undefined;
        return (
          <div className="roster-stack">
            <Space size={4} wrap>
              <Tag color={statusMeta.color}>{statusMeta.label}</Tag>
              {onboardingMeta && <Tag color={onboardingMeta.color}>{onboardingMeta.label}</Tag>}
            </Space>
            {row.assessed_at && <small>评定于 {formatDateTime(row.assessed_at)}</small>}
            {row.decline_reason && <small>放弃原因：{row.decline_reason}</small>}
          </div>
        );
      },
    },
    {
      title: "飞书回写",
      key: "writeback",
      width: 135,
      render: (_, row) => {
        if (!row.writeback_state) {
          return <Typography.Text type="secondary">—</Typography.Text>;
        }
        const meta = WRITEBACK_META[row.writeback_state] ?? { label: row.writeback_state };
        return (
          <div className="roster-stack">
            {row.writeback_error ? (
              <Tooltip title={row.writeback_error}>
                <Tag color={meta.color}>{meta.label}</Tag>
              </Tooltip>
            ) : (
              <Tag color={meta.color}>{meta.label}</Tag>
            )}
            {row.writeback_error && <small>{row.writeback_error}</small>}
          </div>
        );
      },
    },
    {
      title: "操作",
      key: "actions",
      width: 155,
      render: (_, row) => {
        const canOpenDetail =
          row.can_assess ||
          row.can_update_status ||
          (!data.is_terminal &&
            (Boolean(row.project_training) ||
              row.candidate_status === "pending" ||
              row.candidate_status === "pre_abandoned"));
        return (
          <Flex wrap gap={4}>
            {canOpenDetail && (
              <Button type="link" onClick={() => setActiveCandidateId(row.candidate_id)}>
                {row.can_assess ? "培训评定" : "状态维护"}
              </Button>
            )}
            {row.can_retry_writeback && (
              <Button
                type="link"
                loading={mutation.pending}
                onClick={() =>
                  void mutation.run(
                    () => projectTrainingApi.retryWriteback(row.candidate_id),
                    refreshAll,
                  )
                }
              >
                重试回写
              </Button>
            )}
            {!canOpenDetail && !row.can_retry_writeback && (
              <Typography.Text type="secondary">只读</Typography.Text>
            )}
          </Flex>
        );
      },
    },
  ];

  const counts = data.counts;
  const hasActiveFilters = statusFilter !== "all" || search.trim() !== "";
  const clearFilters = () => {
    if (pageSize === DEFAULT_CANDIDATES_STATE.pageSize) {
      resetViewState();
    } else {
      setViewState((prev) => ({
        ...prev,
        statusFilter: "all",
        search: "",
        page: 1,
      }));
    }
  };

  return (
    <Flex vertical gap={12} role="group" aria-label="项目候选人" className="project-candidates-section">
      <Flex align="center" justify="space-between" wrap gap={12}>
        <Flex align="center" gap={8} wrap>
          <Typography.Title level={5} style={{ margin: 0 }}>
            项目候选人
          </Typography.Title>
          <Typography.Text type="secondary">{counts.all} 人</Typography.Text>
          {data.is_terminal && <Tag color="default">终态项目（只读）</Tag>}
        </Flex>
      </Flex>
      <Flex wrap gap={12} align="center" justify="space-between">
        <Radio.Group
          aria-label="候选人状态筛选"
          optionType="button"
          size="small"
          value={statusFilter}
          onChange={(event) => {
            setViewState((prev) => ({
              ...prev,
              statusFilter: event.target.value as StatusFilter,
              page: 1,
            }));
          }}
          options={[
            { label: `全部（${counts.all}）`, value: "all" },
            { label: `待签退/未到岗（${counts.pending}）`, value: "pending" },
            { label: `培训中（${counts.training}）`, value: "training" },
            { label: `已通过（${counts.passed}）`, value: "passed" },
            { label: `已淘汰（${counts.eliminated}）`, value: "eliminated" },
            { label: `已放弃/退出（${counts.abandoned}）`, value: "abandoned" },
          ]}
        />
        <Space size={8} wrap>
          <Input
            aria-label="搜索项目候选人"
            placeholder="搜索姓名或招聘编号"
            allowClear
            value={search}
            onChange={(event) => {
              const nextSearch = event.target.value;
              setViewState((prev) => ({ ...prev, search: nextSearch, page: 1 }));
            }}
            style={{ maxWidth: 260 }}
          />
          {hasActiveFilters && (
            <Button size="small" onClick={clearFilters}>
              清除条件
            </Button>
          )}
        </Space>
      </Flex>
      {mutation.error && <Alert type="error" title={mutation.error.message} closable />}
      {state.error && <Alert type="error" title={state.error.message} />}
      <Table<ProjectCandidateItem>
        className="project-roster-table"
        rowKey="id"
        size="small"
        loading={state.loading}
        dataSource={data.items}
        columns={columns}
        scroll={{ x: 1320 }}
        locale={{ emptyText: "暂无归属本项目的候选人" }}
        pagination={{
          current: page,
          pageSize,
          total: data.total,
          showSizeChanger: true,
          pageSizeOptions: [...PAGE_SIZE_OPTIONS],
          hideOnSinglePage: data.total <= 10 && pageSize === 10,
          showTotal: (total) => `共 ${total} 人`,
          onChange: (nextPage, nextPageSize) => {
            setViewState((prev) =>
              nextPageSize !== prev.pageSize
                ? { ...prev, page: 1, pageSize: nextPageSize }
                : { ...prev, page: nextPage },
            );
          },
        }}
      />
      {activeCandidateId !== undefined && (
        <ProjectTrainingAssessmentDialog
          candidateId={activeCandidateId}
          navigate={navigate}
          close={() => setActiveCandidateId(undefined)}
          saved={() => {
            setActiveCandidateId(undefined);
            refreshAll();
          }}
        />
      )}
    </Flex>
  );
}
