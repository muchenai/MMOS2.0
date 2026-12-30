import { usePilotFilters } from "../../shared/navigation/pilotNavigation";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Modal,
  Select,
  Space,
  Table,
  Tag,
} from "antd";
import dayjs from "dayjs";
import { clickableRow, DateRangePicker, ProjectNameCell, useStickyStack } from "@mmos/ui";
import { outputApi, sourceStatus } from "./api";
import { OutputSourceModal } from "./OutputSourceModal";
import { OutputSyncModal } from "./OutputSyncModal";
import { jobStatuses, outputValue, outputJobStatus, outputRuntimeIssues } from "./presentation";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useResource } from "../projects/useResource";
import {
  hasBusinessAccess,
  PERMISSIONS_CHANGED_EVENT,
} from "../projects/permissions";
import { ApiError, type Capabilities, type Schema } from "../projects/api";
import { OutputDetail } from "./OutputDetail";
import { OutputPersonDetail } from "./OutputPersonDetail";
import { OutputJobDetail } from "./OutputTasks";
import { useWorkspacePolling } from "./useWorkspacePolling";
import { ResourceState } from "../projects/ResourceState";
import "../output-attendance/workspace.css";
const workspaceLayers = [":scope > .ant-card-body > .oa-toolbar"];
const workspaceModalBounds = {
  style: { top: 24, maxWidth: "calc(100vw - 32px)" },
  styles: {
    body: { maxHeight: "calc(100dvh - 160px)", overflowY: "auto" as const },
  },
};
type Item = Schema["OutputWorkspaceItem"];
type SyncDraft = {
  project: Schema["OutputProjectDetail"];
  dates: [string, string];
};
type OutputProjectOption = { value: number; label: string };

function normalizeOutputProjectOption(
  raw: unknown,
  fallback: OutputProjectOption | undefined,
): OutputProjectOption | undefined {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as { value?: unknown; label?: unknown };
  return typeof obj.value === "number" && typeof obj.label === "string"
    ? { value: obj.value, label: obj.label }
    : fallback;
}

function BindingPicker({ select }: { select: (row: Item) => void }) {
  const [search, setSearch] = useState(""),
    [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        outputApi.workspace(
          { search, offset: (page - 1) * 20, limit: 20 },
          signal,
        ),
      [search, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.count, page, 20, setPage);
  return (
    <>
      <ControlledSearchInput
        aria-label="搜索绑定项目"
        placeholder="项目编号、名称或 PM"
        value={search}
        onSearch={(value) => {
          setSearch(value);
          setPage(1);
        }}
      />
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          size="small"
          rowKey="project_id"
          dataSource={state.data.items}
          pagination={{
            current: page,
            total: state.data.count,
            pageSize: 20,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            {
              title: "项目编号",
              dataIndex: "project_code",
              width: 190,
              render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value}</span>,
            },
            { title: "项目名称", dataIndex: "project_name" },
            {
              title: "操作",
              render: (_, row) => (
                <Button
                  disabled={!row.can_edit_source}
                  onClick={() => select(row)}
                >
                  选择项目
                </Button>
              ),
            },
          ]}
        />
      )}
    </>
  );
}
function Workspace({
  navigate,
  capabilities,
}: {
  navigate: (path: string) => void;
  capabilities?: Capabilities;
}) {
  const [filters, setFilters] = usePilotFilters("outputs");
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, workspaceLayers);
  const { search, source, syncStatus, projectId, page, dates } = filters;
  const setPage = useCallback(
    (value: number) => setFilters((previous) => ({ ...previous, page: value })),
    [setFilters],
  );
  const [selected, setSelected] = useState<Item>(),
    [sync, setSync] = useState<SyncDraft>(),
    [picker, setPicker] = useState(false);
  const allowed = (code: string) =>
    !capabilities || hasBusinessAccess(capabilities, code);
  const canEdit = allowed("annotation.manage_project_output_configuration"),
    canSource =
      canEdit || allowed("annotation.view_project_output_configuration"),
    canView = allowed("annotation.view_project_output"),
    canSync = allowed("annotation.sync_project_output");
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        outputApi
          .workspace(
            {
              search,
              project_id: projectId,
              source_status: source,
              sync_status: syncStatus,
              offset: (page - 1) * 20,
              limit: 20,
              ...(dates ? { date_from: dates[0], date_to: dates[1] } : {}),
            },
            signal,
          )
          .catch((error: unknown) => {
            if (
              !signal.aborted &&
              error instanceof ApiError &&
              [401, 403, 404].includes(error.status)
            ) {
              setSync(undefined);
              setSelected(undefined);
              setPicker(false);
            }
            throw error;
          }),
      [search, projectId, source, syncStatus, page, dates],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true },
  );
  const [optionSearch, setOptionSearch] = useState("");
  const [optionOffset, setOptionOffset] = useState(0);
  const [selectedOption, setSelectedOption, resetSelectedOption] = usePersistedState<OutputProjectOption | undefined>(
    "outputs.projectOption",
    undefined,
    { normalize: normalizeOutputProjectOption },
  );
  const projectOptions = useResource(useCallback((signal: AbortSignal) =>
    outputApi.workspace({ search: optionSearch, offset: optionOffset, limit: 20 }, signal).catch((error: unknown) => {
      if (!signal.aborted && error instanceof ApiError && [401, 403, 404].includes(error.status)) setSelectedOption(undefined);
      throw error;
    }),
  [optionSearch, optionOffset, setSelectedOption]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const optionRows = (projectOptions.data?.items ?? []).map(row => ({ value: row.project_id, label: `${row.project_code} · ${row.project_name}` }));
  if (selectedOption && selectedOption.value === projectId && !optionRows.some(row => row.value === projectId)) optionRows.unshift(selectedOption);
  useClampPage(state.data?.count, page, 20, setPage);
  const runtimeHealth = state.data?.runtime_health;
  const healthIssues = outputRuntimeIssues(runtimeHealth);
  const denyState = state.deny;
  const running = Boolean(state.data?.items.some((row) =>
    ["QUEUED", "RUNNING"].includes(row.sync_status),
  ));
  const refresh = useWorkspacePolling({
    running, loading: state.loading, error: state.error, snapshot: state.data,
    queryKey: JSON.stringify([search, projectId, source, syncStatus, page, dates]),
    reload: state.reload,
  });
  useEffect(() => {
    const clear = () => {
      setSelectedOption(undefined);
      setSelected(undefined);
      setSync(undefined);
      setPicker(false);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, [setSelectedOption]);
  const deny = useCallback(
    (error: Error) => {
      setSelected(undefined);
      setSync(undefined);
      setPicker(false);
      denyState(error);
    },
    [denyState],
  );
  const terminalDenial =
    state.error instanceof ApiError &&
    [401, 403, 404].includes(state.error.status);
  const beginSync = (row: Item) => {
    const workspace = state.data;
    if (!workspace) return;
    // Freeze this user's intent independently of other projects' background refreshes.
    setSync({
      project: {
        project_id: row.project_id,
        project_code: row.project_code,
        project_name: row.project_name,
        can_view_output: row.can_view_output,
        can_sync: row.can_sync_permission,
        can_bypass_backfill: row.can_bypass_backfill,
        source_status: row.source_status,
        source_version: row.source_version,
        logical_source_id: row.logical_source_id,
        today: workspace.today,
        recent_date_from: workspace.recent_date_from,
        active_job:
          row.latest_job &&
          ["QUEUED", "RUNNING", "PENDING_APPROVAL"].includes(
            row.latest_job.status,
          )
            ? row.latest_job
            : null,
      },
      dates: [
        dates?.[0] || workspace.date_from,
        dates?.[1] || workspace.date_to,
      ],
    });
  };
  const hasFilters = Boolean(search || source || syncStatus || projectId !== undefined || dates);
  const clearFilters = () => {
    setFilters({ search: "", source: "", syncStatus: "", projectId: undefined, dates: undefined, page: 1 });
    resetSelectedOption();
  };
  const metric = (row: Item, field: string) =>
    row.incomplete_metrics?.includes(field)
      ? "—"
      : outputValue(row.summary?.totals[field]);
  return (
    <Card ref={root} className="oa-work-card" variant="borderless">
      <div className="oa-toolbar">
        <ControlledSearchInput
          aria-label="产出项目搜索"
          placeholder="搜索项目编号、名称或 PM"
          value={search}
          onSearch={(value) => {
            setFilters((previous) => ({ ...previous, search: value, page: 1 }));
          }}
          style={{ width: 260 }}
        />
        <Select
          aria-label="产出项目筛选"
          allowClear
          showSearch
          placeholder="全部项目"
          value={projectId}
          style={{ width: 210 }}
          filterOption={false}
          onSearch={(value) => { setOptionSearch(value); setOptionOffset(0); }}
          loading={projectOptions.loading}
          options={optionRows}
          popupRender={menu => <>{menu}<Space>
            <Button size="small" disabled={projectOptions.loading || optionOffset === 0} onClick={() => setOptionOffset(Math.max(0, optionOffset - 20))}>上一页</Button>
            <Button size="small" disabled={projectOptions.loading || optionOffset + 20 >= (projectOptions.data?.count ?? 0)} onClick={() => setOptionOffset(optionOffset + 20)}>下一页</Button>
          </Space></>}
          onChange={(value) => {
            setSelectedOption(optionRows.find(row => row.value === value));
            setFilters((previous) => ({ ...previous, projectId: value, page: 1 }));
          }}
        />
        <DateRangePicker
          aria-label="产出日期范围"
          style={{ width: 300, maxWidth: "100%" }}
          value={
            dates
              ? [dayjs(dates[0]), dayjs(dates[1])]
              : state.data?.date_from
                ? [dayjs(state.data.date_from), dayjs(state.data.date_to)]
                : null
          }
          allowClear={false}
          onChange={(value) => {
            if (value?.[0] && value[1]) {
              setFilters((previous) => ({
                ...previous,
                dates: [value[0]!.format("YYYY-MM-DD"), value[1]!.format("YYYY-MM-DD")],
                page: 1,
              }));
            }
          }}
          presets={
            state.data?.today
              ? [
                  {
                    label: "今天",
                    value: [dayjs(state.data.today), dayjs(state.data.today)],
                  },
                  {
                    label: "昨天",
                    value: [
                      dayjs(state.data.today).subtract(1, "day"),
                      dayjs(state.data.today).subtract(1, "day"),
                    ],
                  },
                ]
              : []
          }
        />
        <Select
          aria-label="来源状态筛选"
          value={source}
          style={{ width: 140 }}
          options={[
            { value: "", label: "全部来源状态" },
            ...Object.entries(sourceStatus).map(([value, label]) => ({
              value,
              label,
            })),
          ]}
          onChange={(value) => {
            setFilters((previous) => ({ ...previous, source: value, page: 1 }));
          }}
        />
        <Select
          aria-label="同步状态筛选"
          value={syncStatus}
          style={{ width: 140 }}
          options={[
            { value: "", label: "全部同步状态" },
            ...Object.entries(jobStatuses).map(([value, label]) => ({
              value,
              label,
            })),
          ]}
          onChange={(value) => {
            setFilters((previous) => ({ ...previous, syncStatus: value, page: 1 }));
          }}
        />
        {hasFilters && (
          <Button onClick={clearFilters}>清除条件</Button>
        )}
        {canEdit && (
          <Button type="primary" onClick={() => setPicker(true)}>
            绑定产出表
          </Button>
        )}
        <Button
          disabled={state.loading}
          onClick={refresh}
        >
          刷新
        </Button>
      </div>
      {healthIssues.length > 0 && <Alert showIcon type="warning" title="产出同步运行异常" description={
        <>
          <div>{healthIssues.join("；")}</div>
          {!!runtimeHealth?.source_failures?.length && <details className="output-runtime-failures">
            <summary>查看受影响项目（{runtimeHealth.source_failure_count}）</summary>
            <ul>{runtimeHealth.source_failures.map(failure => <li key={failure.job_id}>
              <strong>{failure.project_name}</strong> · {failure.project_code}
              <div>{failure.error_message}</div>
              <Button type="link" onClick={() => navigate(`/outputs/jobs/${failure.job_id}`)}>查看失败任务 #{failure.job_id}</Button>
            </li>)}</ul>
            {runtimeHealth.source_failure_count > runtimeHealth.source_failures.length && <small>显示最近 {runtimeHealth.source_failures.length} 个项目</small>}
          </details>}
          <small>检查时间：{formatDateTime(runtimeHealth?.checked_at)} · 请处理原因后刷新状态</small>
        </>
      } />}

      {state.error && state.data && <Alert type="warning" title="刷新失败，当前显示上次加载的数据" action={<Button onClick={refresh}>重试</Button>} />}
      {!state.data ? (
        <ResourceState error={state.error} reload={refresh} />
      ) : (
        <Table
          sticky
          className="oa-scroll-table"
          rowKey="project_id"
          size="small"
          tableLayout="fixed"
          onRow={(row) =>
            canView && row.can_view_output
              ? clickableRow(() => navigate(`/outputs/projects/${row.project_id}`))
              : {}
          }
          scroll={{ x: 1510 }}
          dataSource={state.data.items}
          locale={{ emptyText: "暂无可访问项目，请确认项目分工及产出权限。" }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            {
              title: "项目编号",
              dataIndex: "project_code",
              width: 190,
              fixed: "left",
              render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value}</span>,
            },
            {
              title: "项目名称",
              width: 220,
              render: (_, row) => (
                <ProjectNameCell name={row.project_name} subtitle={`${row.customer_name || "—"} · PM ${row.pm_name || "—"}`} />
              ),
            },
            {
              title: "人员条目",
              width: 92,
              dataIndex: "person_entry_count",
              render: outputValue,
            },
            {
              title: "产出量",
              width: 96,
              render: (_, row) => metric(row, "output_quantity"),
            },
            {
              title: "有效产出量",
              width: 104,
              render: (_, row) => metric(row, "effective_quantity"),
            },
            {
              title: "待确认量",
              width: 96,
              dataIndex: "pending_quantity",
              render: outputValue,
            },
            {
              title: "绑定状态",
              width: 100,
              dataIndex: "source_status",
              render: (value) => (
                <Tag
                  color={
                    value === "CONFIGURED"
                      ? "success"
                      : value === "NEEDS_VALIDATION"
                        ? "warning"
                        : "default"
                  }
                >
                  {sourceStatus[value] || "—"}
                </Tag>
              ),
            },
            {
              title: "最近抓取",
              dataIndex: "last_successful_collection_at",
              width: 152,
              render: formatDateTime,
            },
            {
              title: "同步状态",
              width: 112,
              dataIndex: "sync_status",
              render: (value, row) => <Tag>{row.latest_job && row.latest_job.status === value ? outputJobStatus(row.latest_job) : jobStatuses[value] || "未连接"}</Tag>,
            },
            {
              title: "操作",
              width: 348,
              fixed: "right",
              render: (_, row) => (
                <Space size={4} wrap={false} className="oa-row-actions">
                  {canSource &&
                    (row.can_view_source ||
                      (canEdit && row.can_edit_source)) && (
                      <Button size="small" onClick={() => setSelected(row)}>
                        {canEdit && row.can_edit_source
                          ? row.source_status === "CONFIGURED" ? "修改产出表" : "配置产出表"
                          : "查看产出表"}
                      </Button>
                    )}
                  {canSync && row.can_sync_permission && (
                    <Button
                      size="small"
                      disabled={!row.can_sync}
                      onClick={() => beginSync(row)}
                    >
                      同步产出
                    </Button>
                  )}
                  {canView && row.can_view_output && (
                    <Button
                      size="small"
                      onClick={() =>
                        navigate(`/outputs/projects/${row.project_id}`)
                      }
                    >
                      查看产出
                    </Button>
                  )}
                  {canView && row.latest_job && (
                    <Button
                      size="small"
                      onClick={() =>
                        navigate(`/outputs/jobs/${row.latest_job!.id}`)
                      }
                    >
                      查看任务
                    </Button>
                  )}
                </Space>
              ),
            },
          ]}
        />
      )}
      <Modal
        {...workspaceModalBounds}
        title="选择绑定项目"
        open={picker}
        footer={null}
        destroyOnHidden
        onCancel={() => setPicker(false)}
        width={720}
      >
        {picker && (
          <BindingPicker
            select={(row) => {
              setPicker(false);
              setSelected(row);
            }}
          />
        )}
      </Modal>
      {selected && <OutputSourceModal projectId={selected.project_id} projectCode={selected.project_code} projectName={selected.project_name} editable={canEdit && selected.can_edit_source}
        onClose={() => setSelected(undefined)} onDenied={deny}
        onSaved={() => { setSelected(undefined); refresh(); }} />}
      {sync && canSync && !terminalDenial && <OutputSyncModal projectId={sync.project.project_id} project={sync.project}
        dates={sync.dates} onClose={() => setSync(undefined)} onDenied={deny}
        onSaved={() => { setSync(undefined); refresh(); }} />}

    </Card>
  );
}
export default function OutputPage({
  path = "/outputs",
  navigate = () => {},
  capabilities,
}: {
  path?: string;
  navigate?: (path: string) => void;
  capabilities?: Capabilities;
}) {
  const canConfigure =
    !capabilities ||
    hasBusinessAccess(
      capabilities,
      "annotation.view_project_output_configuration",
    ) ||
    hasBusinessAccess(
      capabilities,
      "annotation.manage_project_output_configuration",
    );
  const person = /^\/outputs\/projects\/(\d+)\/people\/(.+)$/.exec(path);
  if (person)
    return (
      <OutputPersonDetail
        key={path}
        projectId={Number(person[1])}
        personKey={decodeURIComponent(person[2])}
        logicalSourceId={new URLSearchParams(window.location.search).get("logical_source_id") || undefined}
        navigate={navigate}
      />
    );
  const project = /^\/outputs\/projects\/(\d+)$/.exec(path);
  if (project)
    return (
      <OutputDetail
        key={path}
        projectId={Number(project[1])}
        navigate={navigate}
        canConfigure={canConfigure}
      />
    );
  const job = /^\/outputs\/jobs\/(\d+)$/.exec(path);
  if (job)
    return (
      <OutputJobDetail key={path} jobId={Number(job[1])} navigate={navigate} />
    );
  return <Workspace navigate={navigate} capabilities={capabilities} />;
}
