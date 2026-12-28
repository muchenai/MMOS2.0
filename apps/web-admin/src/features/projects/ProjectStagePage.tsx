import { useCallback } from "react";
import { Alert, Button, Descriptions, Divider, Space, Table } from "antd";
import { ObjectDetailPage, StageProgress } from "@mmos/ui";
import { api, type Schema } from "./api";
import { useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { projectStageItems, projectStages, statusStage, type ProjectStageKey } from "./projectStages";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { FieldDetails } from "./Fields";
import { progressFields, projectFields } from "./fieldDefinitions";
import { ProjectHistory, ProjectHistoryStatus } from "./ProjectHistory";

function historyStage(status: Schema["StatusEntry"]["to_status"]) {
  return status === "TRIAL_FAILURE_REVIEW" ? "trial" : statusStage[status];
}

export function ProjectStagePage({ id, stageKey, navigate }: {
  id: number; stageKey: ProjectStageKey; navigate: (path: string) => void;
}) {
  const loader = useCallback(async (signal: AbortSignal) => {
    const project = await api.project(id, signal);
    const history = project.can_view_history ? await api.history(id, signal) : null;
    return { project, history };
  }, [id]);
  const state = useResource(loader);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const { project, history } = state.data;
  const stage = projectStages.find((item) => item.key === stageKey)!;
  const items = projectStageItems(project);
  const selected = items.find((item) => item.key === stageKey)!;
  const reserved = ["quotation", "execution", "acceptance", "settlement", "closure"].includes(stageKey);
  const records = history?.statuses.filter((entry) =>
    historyStage(entry.to_status) === stageKey || (entry.from_status && historyStage(entry.from_status) === stageKey)) ?? [];
  return <div className="project-stage-page"><ObjectDetailPage
    title={`${project.project_name} · ${stage.label}`}
    back={{ label: "返回项目主库", onClick: () => navigate("/projects") }}
    status={<EnumTag domain="project" value={project.status} />}
    description="查看本项目的阶段资料与记录。"
    actions={<Space wrap>
      <Button onClick={() => navigate(`/projects/${id}`)}>项目详情</Button>
    </Space>}
  >
    <div className="project-stage-navigation">
      <StageProgress items={items} onNavigate={navigate} selectedKey={stageKey} />
      <span>{stage.label}：{selected.stateLabel}</span>
    </div>
    <Descriptions bordered column={{ xs: 1, sm: 2 }} items={[
      { key: "code", label: "项目编号", children: <CodeValue value={project.project_code} /> },
      { key: "customer", label: "客户", children: project.customer_name },
      { key: "pm", label: "PM", children: project.pm_name },
    ]} />
    {reserved && <Alert type="info" showIcon title={`${stage.label}业务功能尚未开放`} />}
    {stageKey === "trial" && <Alert type="info" showIcon title="试标资料" description="暂无试标详情" />}
    <Divider titlePlacement="left">当前项目资料</Divider>
    <FieldDetails fields={[...projectFields, ...progressFields]} values={project} />
    {history && (stageKey === "initiation" ? <ProjectHistory history={history} /> : <>
      <Divider titlePlacement="left">{stage.label}阶段流转记录</Divider>
      <Table rowKey="history_id" dataSource={records} pagination={false} scroll={{ x: 580 }}
        locale={{ emptyText: "暂无该阶段的流转记录" }}
        columns={[
          { title: "时间", dataIndex: "changed_at", render: formatDateTime },
          { title: "原状态", dataIndex: "from_status", render: (value: string) => <ProjectHistoryStatus value={value} /> },
          { title: "新状态", dataIndex: "to_status", render: (value: string) => <ProjectHistoryStatus value={value} /> },
          { title: "原因", dataIndex: "reason" },
        ]} />
    </>)}
  </ObjectDetailPage></div>;
}
