import { Alert, Button, Space, Typography } from "antd";
import type { Project, Schema } from "./api";
import { FieldDetails } from "./Fields";
import { progressFields, safeLink } from "./fieldDefinitions";
import { ProjectHistory } from "./ProjectHistory";
import { useProjectHistory } from "./useProjectHistory";
import { ProjectLifecycle } from "./ProjectLifecycle";
import { ResourceState } from "./ResourceState";
import { hasTrialDetail, projectStages, type ProjectStageKey } from "./projectStages";

type Props = { project: Project; navigate: (path: string) => void; stageKey: ProjectStageKey; onChanged: () => void; onDenied: (error: Error) => void };

function Evidence({ history, fields }: { history: Schema["ProjectHistory"]; fields: { key: string; label: string }[] }) {
  const records = [...history.operations].sort((a, b) => b.created_at.localeCompare(a.created_at));
  return <Space orientation="vertical">{fields.map(({ key, label }) => {
    const evidence = records.map((row) => row.after.evidence).find((value) => value && typeof value === "object" && key in value && typeof (value as Record<string, unknown>)[key] === "string" && (value as Record<string, unknown>)[key]);
    const url = evidence ? (evidence as Record<string, string>)[key] : undefined;
    return <div key={key}>{label}：{url && safeLink(url) ? <Typography.Link href={url} target="_blank" rel="noopener noreferrer">查看资料</Typography.Link> : "暂无登记资料"}</div>;
  })}</Space>;
}

function HistoryStage({ project, stageKey, navigate, onDenied }: Props) {
  const state = useProjectHistory(project.project_id, onDenied);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (stageKey === "initiation") return <ProjectHistory history={state.data} snapshotOnly />;
  if (project.project_origin === "HISTORICAL_IMPORT" && ["trial", "quotation"].includes(stageKey)) return <Alert type="info" title="历史资料未提供" description="历史导入未提供本阶段资料；当前进行中状态不代表前序审批完成。" />;
  if (stageKey === "trial") {
    const exists = hasTrialDetail(project.status) || state.data.statuses.some((row) => (row.from_status && hasTrialDetail(row.from_status)) || hasTrialDetail(row.to_status));
    return exists ? <Button onClick={() => navigate(`/trials/${project.project_id}`)}>查看试标记录</Button> : <Alert type="info" title="暂无试标记录" description="试标启动后可在这里查看结果与复盘资料。" />;
  }
  return <Evidence history={state.data} fields={stageKey === "quotation" ? [{ key: "internal_approval_url", label: "报价内部审核资料" }, { key: "customer_confirmation_url", label: "客户报价确认资料" }] : [{ key: "archive_url", label: "项目归档资料" }]} />;
}

export function ProjectStageContent(props: Props) {
  const { project, stageKey, navigate, onChanged, onDenied } = props;
  const actions = stageKey === "execution" ? ["START", "PAUSE", "RESUME", "UPDATE_PLAN", "FINAL_REVIEW"] as const : stageKey === "closure" ? ["CLOSE"] as const : stageKey === "acceptance" ? ["REOPEN", "SETTLE"] as const : [];
  return <Space orientation="vertical" size="large" style={{ width: "100%" }}>
    <Space wrap aria-label="项目阶段">{projectStages.map((stage) => <Button key={stage.key} type={stage.key === stageKey ? "primary" : "default"} onClick={() => navigate(`/projects/${project.project_id}/stages/${stage.key}`)}>{stage.label}</Button>)}</Space>
    <Typography.Title level={3}>{projectStages.find((stage) => stage.key === stageKey)?.label}资料</Typography.Title>
    {["initiation", "trial", "quotation", "closure"].includes(stageKey) && <HistoryStage key={`${stageKey}-${project.version}`} {...props} />}
    {stageKey === "quotation" && project.project_origin !== "HISTORICAL_IMPORT" && <Button type="primary" onClick={() => navigate(`/quotations/${project.project_id}`)}>提交项目报价</Button>}
    {stageKey === "execution" && <FieldDetails fields={[{ name: "started_on", label: "开始日期", kind: "date" }, { name: "ended_on", label: "结束日期", kind: "date" }, ...progressFields]} values={project} />}
    {stageKey === "acceptance" && <Button onClick={() => navigate(`/projects/${project.project_id}/acceptances`)}>查看验收批次</Button>}
    {stageKey === "settlement" && project.invoice_status !== "HIDDEN" && <Button onClick={() => navigate(`/projects/${project.project_id}/finance`)}>查看财务结算</Button>}
    {stageKey === "settlement" && <Button onClick={() => navigate(`/projects/${project.project_id}/stages/closure`)}>前往结项</Button>}
    {actions.length > 0 && <ProjectLifecycle key={`${stageKey}-${project.version}`} projectId={project.project_id} projectVersion={project.version} flowRevision={project.flow_revision} actions={actions.filter((action) => project.lifecycle_actions.includes(action))} onChanged={onChanged} onDenied={onDenied} />}
  </Space>;
}
