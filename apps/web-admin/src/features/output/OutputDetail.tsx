import { useCallback, useEffect, useState } from "react";
import { DetailPageHeader } from "@mmos/ui";
import {
  App,
  Alert,
  Button,
  Card,
  Descriptions,
  Input,
  Modal,
  Select,
  Space,
  Tabs,
  Typography,
} from "antd";
import { useOutputPolling } from "./useOutputPolling";
import { outputApi } from "./api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { OutputFacts } from "./OutputFacts";
import { outputTotalLabel, outputValue } from "./presentation";
import { OutputSyncForm } from "./OutputSyncForm";
import { OutputTasks } from "./OutputTasks";
import { ProjectOutputConfig } from "../projects/ProjectOutputConfig";
import { refreshTodos } from "../todos/api";
export function OutputDetail({
  projectId,
  navigate,
  canConfigure = false,
}: {
  projectId: number;
  navigate: (path: string) => void;
  canConfigure?: boolean;
}) {
  const { message } = App.useApp();
  const [page, setPage] = useState(1);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [appliedDates, setAppliedDates] = useState<[string, string]>(["", ""]);
  const [confirmation, setConfirmation] = useState("");
  const [work, setWork] = useState("");
  const [open, setOpen] = useState(false);
  const state = useResource(
    useCallback(
      async (signal: AbortSignal) => {
        const project = await outputApi.project(projectId, signal);
        const dateQuery = {
          date_from: appliedDates[0] || project.today,
          date_to: appliedDates[1] || project.today,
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
          project,
          records,
          summary,
          incomplete: workspace.items[0]?.incomplete_metrics || [],
        };
      },
      [projectId, page, appliedDates, confirmation, work],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    const clear = () => setOpen(false);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const active = state.data?.project.active_job;
  useOutputPolling(
    Boolean(active && ["QUEUED", "RUNNING"].includes(active.status)),
    state.data,
    state.reload,
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const { project, records, summary } = state.data;
  const invalidRange = (from || project.today) > (to || project.today);
  const changeDates = (nextFrom: string, nextTo: string) => {
    setFrom(nextFrom);
    setTo(nextTo);
    if ((nextFrom || project.today) <= (nextTo || project.today)) {
      setAppliedDates([nextFrom, nextTo]);
      setPage(1);
    }
  };
  return (
    <Card className="oa-output-detail">
      <div className="erp-workspace">
      <DetailPageHeader
        title={`${project.project_code} · ${project.project_name}`}
        back={{ label: "返回产出收集", onClick: () => navigate("/outputs") }}
        actions={
          project.can_sync && project.source_status === "CONFIGURED" && (
            <Button
              type="primary"
              disabled={Boolean(active) || invalidRange}
              onClick={() => setOpen(true)}
            >
              同步产出
            </Button>
          )
        }
      />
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
        items={[
          {
            key: "facts",
            label: "产出记录",
            children: (
              <>
                <Space wrap style={{ marginBottom: 16 }}>
                  <Input
                    aria-label="产出开始日期"
                    type="date"
                    value={from || project.today}
                    onChange={(event) => {
                      changeDates(event.target.value, to);
                    }}
                  />
                  <Input
                    aria-label="产出结束日期"
                    type="date"
                    value={to || project.today}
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
                      setConfirmation(value);
                      setPage(1);
                    }}
                  />
                  <Input
                    aria-label="工作类型筛选"
                    placeholder="工作类型"
                    value={work}
                    onChange={(event) => {
                      setWork(event.target.value);
                      setPage(1);
                    }}
                  />
                </Space>
                {invalidRange ? (
                  <Alert type="warning" title="结束日期不能早于开始日期" />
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
                      rows={records.items}
                      count={records.count}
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
            children: <OutputTasks projectId={projectId} navigate={navigate} />,
          },
          ...(canConfigure
            ? [
                {
                  key: "source",
                  label: "来源配置",
                  children: (
                    <ProjectOutputConfig
                      projectId={projectId}
                      onSaved={state.reload}
                    />
                  ),
                },
              ]
            : []),
        ]}
      />
      <Modal
        title="同步产出"
        open={open}
        onCancel={() => setOpen(false)}
        destroyOnHidden
        footer={null}
        width={560}
        style={{ maxWidth: "calc(100vw - 32px)" }}
      >
        {open && (
          <OutputSyncForm
            project={project}
            defaultDates={[from || project.today, to || project.today]}
            onDenied={(error) => {
              setOpen(false);
              state.deny(error);
            }}
            onRefresh={() => {
              setOpen(false);
              state.reload();
            }}
            onAccepted={(job) => {
              setOpen(false);
              refreshTodos();
              state.reload();
              void message.success(
                job.status === "PENDING_APPROVAL"
                  ? "补采申请已提交，等待审核"
                  : "同步任务已受理",
              );
            }}
          />
        )}
      </Modal>
      </div>
    </Card>
  );
}
