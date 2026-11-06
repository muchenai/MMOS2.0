import { usePilotFilters, type PilotFilters } from "../../shared/navigation/pilotNavigation";
import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
} from "antd";
import dayjs from "dayjs";
import { clickableRow, DateRangePicker, ProjectNameCell } from "@mmos/ui";
import { outputApi, sourceStatus } from "./api";
import { OutputSourceForm, OutputSourceSummary } from "./OutputSourceForm";
import { OutputSyncForm } from "./OutputSyncForm";
import { jobStatuses, outputValue, outputJobStatus, outputRuntimeIssues } from "./presentation";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useResource } from "../projects/useResource";
import {
  hasBusinessAccess,
  PERMISSIONS_CHANGED_EVENT,
} from "../projects/permissions";
import { refreshTodos } from "../todos/api";
import { ApiError, type Capabilities, type Schema } from "../projects/api";
import { OutputDetail } from "./OutputDetail";
import { OutputPersonDetail } from "./OutputPersonDetail";
import { OutputJobDetail } from "./OutputTasks";
import { useWorkspacePolling } from "./useWorkspacePolling";
import { ResourceState } from "../projects/ResourceState";
import "../output-attendance/workspace.css";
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
function SourceEditor({
  projectId,
  editable,
  saved,
  denied,
}: {
  projectId: number;
  editable: boolean;
  saved: () => void;
  denied: (error: Error) => void;
}) {
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => outputApi.config(projectId, signal),
      [projectId],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    if (state.error) denied(state.error);
  }, [state.error, denied]);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <OutputSourceSummary config={state.data} />
      {editable && state.data.can_edit && (
        <OutputSourceForm
          config={state.data}
          onSaved={saved}
          onDenied={denied}
        />
      )}
    </Space>
  );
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
  return (
    <>
      <Input.Search
        aria-label="搜索绑定项目"
        placeholder="项目编号、名称或 PM"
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
            { title: "项目编号", dataIndex: "project_code" },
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
  const { message } = App.useApp();
  const [filters, setFilters] = usePilotFilters("outputs");
  const { search, source, syncStatus, projectId, page, dates } = filters;
  const changeFilter = <K extends keyof PilotFilters["outputs"]>(key: K, value: PilotFilters["outputs"][K]) => setFilters(previous => ({ ...previous, [key]: value }));
  const setSearch = (value: string) => changeFilter("search", value);
  const setSource = (value: string) => changeFilter("source", value);
  const setSyncStatus = (value: string) => changeFilter("syncStatus", value);
  const setProjectId = (value: number | undefined) => changeFilter("projectId", value);
  const setPage = (value: number) => changeFilter("page", value);
  const setDates = (value: [string, string]) => changeFilter("dates", value);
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
      setSelected(undefined);
      setSync(undefined);
      setPicker(false);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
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
  const change = () => {
    setPage(1);
  };
  const metric = (row: Item, field: string) =>
    row.incomplete_metrics?.includes(field)
      ? "—"
      : outputValue(row.summary?.totals[field]);
  return (
    <Card className="oa-work-card" variant="borderless">
      <div className="oa-toolbar">
        <Input.Search
          aria-label="产出项目搜索"
          placeholder="搜索项目编号、名称或 PM"
          defaultValue={search}
          allowClear
          onSearch={(value) => {
            setSearch(value);
            change();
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
          optionFilterProp="label"
          options={
            state.data?.items.map((row) => ({
              value: row.project_id,
              label: `${row.project_code} · ${row.project_name}`,
            })) || []
          }
          onChange={(value) => {
            setProjectId(value);
            change();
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
              setDates([
                value[0].format("YYYY-MM-DD"),
                value[1].format("YYYY-MM-DD"),
              ]);
              change();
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
            setSource(value);
            change();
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
            setSyncStatus(value);
            change();
          }}
        />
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
          className="oa-scroll-table"
          rowKey="project_id"
          size="small"
          tableLayout="fixed"
          onRow={(row) =>
            canView && row.can_view_output
              ? clickableRow(() => navigate(`/outputs/projects/${row.project_id}`))
              : {}
          }
          scroll={{ x: 1600 }}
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
              width: 125,
              fixed: "left",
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
              width: 130,
              dataIndex: "person_entry_count",
              render: outputValue,
            },
            {
              title: "产出量",
              width: 130,
              render: (_, row) => metric(row, "output_quantity"),
            },
            {
              title: "有效产出量",
              width: 130,
              render: (_, row) => metric(row, "effective_quantity"),
            },
            {
              title: "待确认量",
              width: 130,
              dataIndex: "pending_quantity",
              render: outputValue,
            },
            {
              title: "绑定状态",
              width: 130,
              dataIndex: "source_status",
              render: (value) => (
                <Tag color={value === "CONFIGURED" ? "success" : "default"}>
                  {sourceStatus[value] || "—"}
                </Tag>
              ),
            },
            {
              title: "最近抓取",
              dataIndex: "last_successful_collection_at",
              width: 175,
              render: formatDateTime,
            },
            {
              title: "同步状态",
              width: 130,
              dataIndex: "sync_status",
              render: (value, row) => <Tag>{row.latest_job && row.latest_job.status === value ? outputJobStatus(row.latest_job) : jobStatuses[value] || "未连接"}</Tag>,
            },
            {
              title: "操作",
              width: 300,
              fixed: "right",
              render: (_, row) => (
                <Space wrap>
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
      {selected && (
        <Modal
          {...workspaceModalBounds}
          title="产出来源配置"
          open
          footer={null}
          destroyOnHidden
          width={760}
          onCancel={() => setSelected(undefined)}
        >
          {selected && (
            <>
              <p>
                {selected.project_code} · {selected.project_name}
              </p>
              <SourceEditor
                projectId={selected.project_id}
                editable={canEdit && selected.can_edit_source}
                denied={deny}
                saved={() => {
                  setSelected(undefined);
                  refresh();
                  refreshTodos();
                }}
              />
            </>
          )}
        </Modal>
      )}
      {sync && canSync && !terminalDenial && (
        <Modal
          {...workspaceModalBounds}
          title="同步产出"
          open
          footer={null}
          destroyOnHidden
          onCancel={() => setSync(undefined)}
        >
          <Alert
            type="info"
            title={`${sync.project.project_code} · ${sync.project.project_name}`}
          />
          <OutputSyncForm
            project={sync.project}
            defaultDates={sync.dates}
            onDenied={deny}
            onRefresh={() => {
              setSync(undefined);
              refresh();
            }}
            onAccepted={(job) => {
              setSync(undefined);
              refresh();
              refreshTodos();
              void message.success(
                job.status === "PENDING_APPROVAL"
                  ? "补采申请已提交，等待审核"
                  : "同步任务已受理，完成后更新统计",
              );
            }}
          />
        </Modal>
      )}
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
