import { useCallback, useState } from "react";
import { Button, Descriptions, Divider, Space, Table, Tag } from "antd";
import { ObjectDetailPage } from "@enterprise-erp/ui";
import { ResourceState, useMutation, useResource } from "../../shared/resource";
import { trialApi, type Trial } from "./api";
import { TrialResultForm } from "./TrialResultForm";
import { TrialCorrectionForm } from "./TrialCorrectionForm";
import { TrialRetrospectiveComplete } from "./TrialRetrospectiveComplete";

export interface TrialDetailPageProps {
  projectId: number;
  canEdit: boolean;
  manageAll: boolean;
  navigate: (path: string) => void;
}

const statusLabels: Record<string, string> = {
  IN_PROGRESS: "试标中",
  SUCCEEDED: "试标成功",
  RETROSPECTIVE: "待复盘",
  FAILED: "试标失败",
};
const resultLabel = (value: string) =>
  value === "SUCCESS" ? "成功" : value === "FAILURE" ? "失败" : "未登记";
const time = (value: string | null) =>
  value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—";

function newestTrial(previous: Trial | undefined, incoming: Trial): Trial {
  return previous?.trial_id === incoming.trial_id &&
    previous.version > incoming.version
    ? previous
    : incoming;
}

export function TrialDetailPage(props: TrialDetailPageProps) {
  return <TrialDetail key={props.projectId} {...props} />;
}

function TrialDetail({
  projectId,
  canEdit,
  manageAll,
  navigate,
}: TrialDetailPageProps) {
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const [project, trial] = await Promise.all([
        trialApi.project(projectId, signal),
        trialApi.detail(projectId, signal),
      ]);
      return { project, trial };
    },
    [projectId],
  );
  const state = useResource(loader);
  const [updated, setUpdated] = useState<Trial>();
  const [mode, setMode] = useState<"SUCCESS" | "FAILURE" | "correction" | null>(
    null,
  );
  const refresh = () => {
    // Preserve the highest known version while useResource hides the page.
    setUpdated((previous) =>
      state.data ? newestTrial(previous, state.data.trial) : previous,
    );
    setMode(null);
    state.reload();
  };
  const deny = (error: Error) => {
    setUpdated(undefined);
    setMode(null);
    state.deny(error);
  };
  // Writes belong to this project page, even while their form is unmounted.
  const mutation = useMutation(deny);
  const saved = (trial: Trial) => {
    setUpdated((previous) => newestTrial(previous, trial));
    setMode(null);
  };
  if (!state.data)
    return <ResourceState error={state.error} reload={refresh} />;
  const { project } = state.data;
  const trial = newestTrial(updated, state.data.trial);
  const canRecord = canEdit && trial.status === "IN_PROGRESS" && !trial.result;
  const canCorrect =
    manageAll && ["SUCCEEDED", "RETROSPECTIVE"].includes(trial.status);
  const canComplete =
    manageAll && trial.status === "RETROSPECTIVE" && trial.result === "FAILURE";
  const recording = canRecord && (mode === "SUCCESS" || mode === "FAILURE");
  const correcting = canCorrect && mode === "correction";
  const editing = recording || correcting;
  return (
    <ObjectDetailPage
      title={project.project_name}
      description="试标管理"
      actions={
        <Space wrap>
          <Button onClick={() => navigate(`/projects/${projectId}`)}>
            返回项目
          </Button>
          <Button onClick={refresh}>刷新试标</Button>
          {!editing && canRecord && (
            <>
              <Button onClick={() => setMode("SUCCESS")}>登记成功</Button>
              <Button danger onClick={() => setMode("FAILURE")}>
                登记失败
              </Button>
            </>
          )}
          {!editing && canCorrect && (
            <Button onClick={() => setMode("correction")}>纠正结果</Button>
          )}
          {!editing && canComplete && (
            <TrialRetrospectiveComplete
              key={trial.version}
              trial={trial}
              onSaved={saved}
              mutation={mutation}
            />
          )}
        </Space>
      }
    >
      <Descriptions
        bordered
        column={{ xs: 1, sm: 2 }}
        items={[
          { key: "code", label: "项目编号", children: project.project_code },
          {
            key: "status",
            label: "试标状态",
            children: <Tag>{statusLabels[trial.status] ?? trial.status}</Tag>,
          },
          {
            key: "result",
            label: "当前结果",
            children: resultLabel(trial.result),
          },
          { key: "version", label: "版本", children: trial.version },
          {
            key: "started",
            label: "试标开始时间",
            children: time(trial.started_at),
          },
          {
            key: "recorded",
            label: "首次结果时间",
            children: time(trial.first_result_at),
          },
          {
            key: "completed",
            label: "复盘完成时间",
            children: time(trial.retrospective_completed_at),
          },
        ]}
      />
      {trial.result === "FAILURE" && (
        <>
          <Divider titlePlacement="left">复盘材料</Divider>
          <Descriptions
            bordered
            column={1}
            items={[
              {
                key: "reason",
                label: "失败原因",
                children: trial.failure_reason,
              },
              {
                key: "lessons",
                label: "经验总结",
                children: trial.lessons_learned,
              },
              {
                key: "actions",
                label: "改进措施",
                children: trial.improvement_actions,
              },
              {
                key: "material",
                label: "复盘材料链接",
                children: trial.material_url || "—",
              },
            ]}
          />
        </>
      )}
      {recording && (
        <TrialResultForm
          key={mode}
          trial={trial}
          result={mode}
          onSaved={saved}
          mutation={mutation}
          onCancel={() => setMode(null)}
        />
      )}
      {correcting && (
        <TrialCorrectionForm
          trial={trial}
          onSaved={saved}
          mutation={mutation}
          onCancel={() => setMode(null)}
        />
      )}
      <section aria-label="结果修订历史">
        <Divider titlePlacement="left">结果修订历史</Divider>
        <Table
          rowKey="revision"
          pagination={false}
          scroll={{ x: 1100 }}
          dataSource={[...trial.revisions].sort(
            (a, b) => a.revision - b.revision,
          )}
          columns={[
            { title: "修订", dataIndex: "revision" },
            { title: "结果", dataIndex: "result", render: resultLabel },
            {
              title: "类型",
              dataIndex: "is_correction",
              render: (value: boolean) => (value ? "纠正" : "首次登记"),
            },
            { title: "纠正原因", dataIndex: "reason" },
            { title: "失败原因", dataIndex: "failure_reason" },
            { title: "经验总结", dataIndex: "lessons_learned" },
            { title: "改进措施", dataIndex: "improvement_actions" },
            { title: "复盘材料链接", dataIndex: "material_url" },
            { title: "记录人用户编号", dataIndex: "recorded_by_id" },
            { title: "记录时间", dataIndex: "recorded_at", render: time },
          ]}
        />
      </section>
    </ObjectDetailPage>
  );
}
