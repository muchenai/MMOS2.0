import { useCallback, useEffect, useRef, useState } from "react";
import dayjs from "dayjs";
import { DetailPageHeader, useStickyStack } from "@mmos/ui";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Input,
  Select,
  Space,
  Tabs,
  Typography,
} from "antd";
import { useOutputPolling } from "./useOutputPolling";
import { outputApi } from "./api";
import { ApiError } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { OutputFacts } from "./OutputFacts";
import { outputTotalLabel, outputValue } from "./presentation";
import { OutputSyncModal } from "./OutputSyncModal";
import { OutputTasks } from "./OutputTasks";
import { ProjectOutputConfig } from "../projects/ProjectOutputConfig";
import { useReturnOrigin } from "../../shared/navigation/pilotNavigation";
import { useClampPage, usePersistedEntityState } from "../../shared/navigation/usePersistedState";
const detailLayers = [":scope > .ant-tabs > .ant-tabs-nav", ".oa-output-filters"];

type OutputDetailPersistedState = {
  tab: string;
  page: number;
  tasksPage: number;
  from: string;
  to: string;
  appliedDates: [string, string];
  confirmation: string;
  work: string;
};

const DEFAULT_OUTPUT_DETAIL_STATE: OutputDetailPersistedState = {
  tab: "facts",
  page: 1,
  tasksPage: 1,
  from: "",
  to: "",
  appliedDates: ["", ""],
  confirmation: "",
  work: "",
};

const VALID_OUTPUT_TABS = new Set(["facts", "tasks", "source"]);

function defaultDetailDates(today: string): [string, string] {
  const base = dayjs(today);
  return [
    base.subtract(15, "day").format("YYYY-MM-DD"),
    base.subtract(1, "day").format("YYYY-MM-DD"),
  ];
}

function normalizeOutputDetailState(
  raw: unknown,
  fallback: OutputDetailPersistedState,
): OutputDetailPersistedState {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const tab = typeof obj.tab === "string" && VALID_OUTPUT_TABS.has(obj.tab) ? obj.tab : "facts";
  const page = typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : 1;
  const tasksPage = typeof obj.tasksPage === "number" && Number.isInteger(obj.tasksPage) && obj.tasksPage >= 1 ? obj.tasksPage : 1;
  const from = typeof obj.from === "string" ? obj.from : "";
  const to = typeof obj.to === "string" ? obj.to : "";
  const appliedDates: [string, string] =
    Array.isArray(obj.appliedDates) &&
    obj.appliedDates.length === 2 &&
    typeof obj.appliedDates[0] === "string" &&
    typeof obj.appliedDates[1] === "string"
      ? [obj.appliedDates[0], obj.appliedDates[1]]
      : ["", ""];
  const confirmation = typeof obj.confirmation === "string" ? obj.confirmation : "";
  const work = typeof obj.work === "string" ? obj.work : "";
  return { tab, page, tasksPage, from, to, appliedDates, confirmation, work };
}

export function OutputDetail(props: {
  projectId: number;
  navigate: (path: string) => void;
  canConfigure?: boolean;
}) {
  return <OutputDetailContent key={props.projectId} {...props} />;
}

function OutputDetailContent({
  projectId,
  navigate,
  canConfigure = false,
}: {
  projectId: number;
  navigate: (path: string) => void;
  canConfigure?: boolean;
}) {
  const origin = useReturnOrigin(`output-project:${projectId}`);
  const backTarget = origin?.pathname === "/project-people"
    ? { label: "返回在项人员", path: origin.path }
    : origin && (origin.pathname === "/" || origin.pathname === "/workbench")
      ? { label: "返回工作台", path: origin.path }
      : { label: "返回产出收集", path: "/outputs" };
  const [detailState, setDetailState] = usePersistedEntityState<OutputDetailPersistedState>(
    "detail.output",
    projectId,
    DEFAULT_OUTPUT_DETAIL_STATE,
    { normalize: normalizeOutputDetailState },
  );
  const { tab, page, tasksPage, from, to, appliedDates, confirmation, work } = detailState;
  const appliedFrom = appliedDates[0];
  const appliedTo = appliedDates[1];
  const setPage = useCallback(
    (nextPage: number) => setDetailState((current) => ({ ...current, page: nextPage })),
    [setDetailState],
  );
  const setTasksPage = useCallback(
    (nextPage: number) => setDetailState((current) => ({ ...current, tasksPage: nextPage })),
    [setDetailState],
  );
  const [open, setOpen] = useState(false);
  const projectState = useResource(
    useCallback((signal: AbortSignal) => outputApi.project(projectId, signal), [projectId]),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true },
  );
  const project = projectState.data;
  const state = useResource(
    useCallback(
      async (signal: AbortSignal) => {
        if (!project) return;
        const [defaultFrom, defaultTo] = defaultDetailDates(project.today);
        const dateQuery = {
          date_from: appliedFrom || defaultFrom,
          date_to: appliedTo || defaultTo,
        };
        const [records, summary, workspace] = await Promise.all([
          outputApi.records(
            projectId,
            {
              offset: (page - 1) * 20,
              limit: 20,
              ...dateQuery,
              confirmation_status: confirmation,
              work_type: work,
            },
            signal,
          ),
          outputApi.summary(projectId, { ...dateQuery }, signal),
          outputApi.workspace(
            { project_id: projectId, ...dateQuery, offset: 0, limit: 1 },
            signal,
          ),
        ]);
        return {
          records,
          summary,
          incomplete: workspace.items[0]?.incomplete_metrics || [],
        };
      },
      [project, projectId, page, appliedFrom, appliedTo, confirmation, work],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.records.count, page, 20, setPage);
  useEffect(() => {
    const clear = () => setOpen(false);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const active = project?.active_job;
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, project ? detailLayers : undefined);
  useOutputPolling(
    Boolean(!projectState.loading && active && ["QUEUED", "RUNNING"].includes(active.status)),
    project,
    projectState.reload,
  );
  if (!project)
    return <ResourceState error={projectState.error} reload={projectState.reload} />;
  const activeTab = tab === "source" && !canConfigure ? "facts" : tab;
  if (state.error && (activeTab !== "source" || (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status))))
    return <ResourceState error={state.error} reload={state.reload} />;
  const summary = state.data?.summary;
  const [defaultFrom, defaultTo] = defaultDetailDates(project.today);
  const invalidRange = (from || defaultFrom) > (to || defaultTo);
  const hasFilters = Boolean(from || to || confirmation || work);
  const changeDates = (nextFrom: string, nextTo: string) => {
    const valid = (nextFrom || defaultFrom) <= (nextTo || defaultTo);
    setDetailState((current) => ({
      ...current,
      from: nextFrom,
      to: nextTo,
      ...(valid ? { appliedDates: [nextFrom, nextTo] as [string, string], page: 1 } : {}),
    }));
  };
  const clearFilters = () => {
    setDetailState((current) => ({
      ...current,
      from: "",
      to: "",
      appliedDates: ["", ""],
      confirmation: "",
      work: "",
      page: 1,
    }));
  };
  return (
    <Card className="oa-output-detail">
      <div ref={root} className="erp-workspace">
      <DetailPageHeader
        title={`${project.project_code} · ${project.project_name}`}
        back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
        actions={
          project.can_sync && project.source_status === "CONFIGURED" && (
            <Button
              type="primary"
              disabled={projectState.loading || !!projectState.error || !state.data || Boolean(active) || invalidRange}
              onClick={() => setOpen(true)}
            >
              同步产出
            </Button>
          )
        }
      />
      {projectState.error && <ResourceState error={projectState.error} reload={projectState.reload} />}
      {state.error && <ResourceState error={state.error} reload={state.reload} />}
      {active && (
        <Alert
          type="info"
          title={`当前任务：${active.status === "PENDING_APPROVAL" ? "待审核" : "处理中"}`}
          action={
            <Button onClick={() => navigate(`/outputs/jobs/${active.id}`)}>
              查看任务
            </Button>
          }
        />
      )}
      <Tabs
        activeKey={activeTab}
        onChange={(nextTab) => setDetailState((current) => ({ ...current, tab: nextTab }))}
        items={[
          {
            key: "facts",
            label: "产出记录",
            children: (
              <>
                <Space wrap className="oa-output-filters" style={{ marginBottom: 16 }}>
                  <Input
                    aria-label="产出开始日期"
                    type="date"
                    value={from || defaultFrom}
                    onChange={(event) => {
                      changeDates(event.target.value, to);
                    }}
                  />
                  <Input
                    aria-label="产出结束日期"
                    type="date"
                    value={to || defaultTo}
                    onChange={(event) => {
                      changeDates(from, event.target.value);
                    }}
                  />
                  <Select
                    aria-label="确认状态筛选"
                    style={{ width: 140 }}
                    value={confirmation}
                    options={["", "待确认", "已确认"].map((value) => ({
                      value,
                      label: value || "全部确认状态",
                    }))}
                    onChange={(value) => {
                      setDetailState((current) => ({ ...current, confirmation: value, page: 1 }));
                    }}
                  />
                  <Input
                    aria-label="工作类型筛选"
                    placeholder="工作类型"
                    value={work}
                    onChange={(event) => {
                      setDetailState((current) => ({ ...current, work: event.target.value, page: 1 }));
                    }}
                  />
                  {hasFilters && <Button onClick={clearFilters}>清除条件</Button>}
                </Space>
                {invalidRange ? (
                  <Alert type="warning" title="结束日期不能早于开始日期" />
                ) : !state.data || !summary ? (
                  <ResourceState reload={state.reload} />
                ) : (
                  <>
                    <Typography.Title level={5}>当前来源汇总</Typography.Title>
                    <Typography.Paragraph type="secondary">
                      当前来源的普通记录 {summary.detail_count} 条、项目汇总{" "}
                      {summary.summary_count} 条。
                      {summary.basis === "DETAIL_ONLY"
                        ? "按普通记录求和。"
                        : "按来源汇总及未覆盖普通记录计算，覆盖部分不重复相加。"}
                      历史来源保留在下方记录中，不计入当前来源总计。
                    </Typography.Paragraph>
                    {summary.error_code ? (
                      <Alert
                        type="warning"
                        title="来源汇总范围重叠，暂不提供合计。请检查来源中的项目汇总行。"
                      />
                    ) : (
                      <Descriptions
                        size="small"
                        items={Object.entries(summary.totals).map(
                          ([key, value]) => ({
                            key,
                            label: outputTotalLabel(key),
                            children: state.data!.incomplete.includes(key)
                              ? "—"
                              : outputValue(value),
                          }),
                        )}
                      />
                    )}
                    <OutputFacts
                      rows={state.data.records.items}
                      count={state.data.records.count}
                      page={page}
                      onPage={setPage}
                      currentSource={project.logical_source_id}
                      onPerson={(person, source) =>
                        navigate(
                          `/outputs/projects/${projectId}/people/${encodeURIComponent(person)}?logical_source_id=${encodeURIComponent(source)}`,
                        )
                      }
                    />
                  </>
                )}
              </>
            ),
          },
          {
            key: "tasks",
            label: "同步任务",
            children: (
              <OutputTasks
                projectId={projectId}
                page={tasksPage}
                onPageChange={setTasksPage}
                navigate={navigate}
              />
            ),
          },
          ...(canConfigure
            ? [
                {
                  key: "source",
                  label: "来源配置",
                  children: (
                    <ProjectOutputConfig
                      projectId={projectId}
                      projectCode={project.project_code}
                      projectName={project.project_name}
                      onSaved={projectState.reload}
                    />
                  ),
                },
              ]
            : []),
        ]}
      />
      {open && <OutputSyncModal projectId={project.project_id} project={project}
        dates={
          from || to
            ? [from || defaultFrom, to || defaultTo]
            : [project.recent_date_from || project.today, project.today]
        } onClose={() => setOpen(false)}
        onDenied={error => { setOpen(false); state.deny(error); }}
        onSaved={() => { setOpen(false); projectState.reload(); }} />}

      </div>
    </Card>
  );
}
