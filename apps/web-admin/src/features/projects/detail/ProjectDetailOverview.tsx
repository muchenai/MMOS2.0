import { useState } from "react";
import { Collapse } from "antd";
import { FileTextOutlined, LinkOutlined, TeamOutlined, RightOutlined } from "@ant-design/icons";
import type { Capabilities, Project } from "../api";
import { projectStageItems } from "../projectStages";
import { safeLink } from "../fieldDefinitions";
import { ProjectOutputConfig } from "../ProjectOutputConfig";
import { ProjectRecruitment } from "../ProjectRecruitment";
import { ProjectDetailFields } from "./ProjectDetailFields";
import { ProjectRecentActivity } from "./ProjectRecentActivity";
import { useProjectHistory } from "../useProjectHistory";
import { ResourceState } from "../ResourceState";
import { canUseObjectAction } from "../permissions";

export function ProjectDetailOverview({ project, capabilities, navigate, onDenied, manageAll }: { project: Project; capabilities?: Capabilities; navigate: (path: string) => void; onDenied: (error: Error) => void; manageAll: boolean }) {
  const [configKeys, setConfigKeys] = useState<string[]>([]);
  const history = useProjectHistory(project.project_id, onDenied, project.can_view_history);
  const stages = projectStageItems(project, history.data?.statuses).map(item => ({ ...item, label: ({ initiation: "立项申请", execution: "项目运行", settlement: "开票与回款", closure: "项目结束" } as Record<string, string>)[item.key] ?? item.label }));
  const sourcePath = manageAll ? `/requirements/${project.requirement_id}` : `/projects/${project.project_id}/history`;
  return <>
    <section className="pd-section">
      <header className="pd-section-heading"><div><small>项目流程</small><h2>状态节点</h2></div><div className="pd-legend"><span>已完成</span><span>进行中</span><span className="pd-legend-error">失败</span><span className="pd-legend-paused">暂停</span><span>未开始</span></div></header>
      {history.error && <ResourceState error={history.error} reload={history.reload} />}
      <nav className="pd-stage-flow" aria-label="项目状态节点">{stages.map(item => <div className={`pd-stage pd-stage--${item.tone}`} key={item.key}>
        {(item.key === "settlement" && !project.can_view_settlement_summary && !project.can_view_settlement_invoice && !project.can_view_settlement_receipt && !project.can_view_settlement_receivable) || (item.key === "acceptance" && !project.can_view_acceptance) || (item.key === "initiation" && !project.can_view_history) ? <span className="pd-stage-body"><i /><span>{item.label}</span><small>无查看权限</small></span> : <button type="button" aria-label={`${item.label}：${item.stateLabel}`} onClick={() => navigate(item.href)}><i /><span>{item.label}</span><small>{item.stateLabel}</small></button>}
      </div>)}</nav>
    </section>
    <ProjectDetailFields project={project} navigate={navigate} sourcePath={sourcePath} manageAll={manageAll} />
    <section className="pd-section" aria-label="关联记录">
      <header className="pd-section-heading"><div><small>项目需求来源</small><h2>关联记录</h2></div></header>
      <div className="pd-related">
        <button type="button" onClick={() => navigate(sourcePath)}><FileTextOutlined /><span><strong>{project.requirement_name || "来源需求"}</strong><small>{manageAll ? "项目需求记录" : "来源需求快照 · 创建申请记录"}</small></span><RightOutlined /></button>
        <button type="button" onClick={() => setConfigKeys(configKeys.length ? [] : ["recruitment", "output"])} aria-expanded={configKeys.length > 0}><TeamOutlined /><span><strong>项目人员与产出配置</strong><small>查看现有项目配置</small></span><RightOutlined /></button>
        {safeLink(project.management_document_url) ? <a href={project.management_document_url} target="_blank" rel="noreferrer"><LinkOutlined /><span><strong>项目管理文档</strong><small>打开关联文档</small></span><RightOutlined /></a> : <div className="pd-related-empty"><LinkOutlined /><span><strong>项目管理文档</strong><small>尚未填写</small></span></div>}
      </div>
      <Collapse className="pd-config" activeKey={configKeys} onChange={setConfigKeys} items={[
        { key: "recruitment", label: "执行招聘", children: <ProjectRecruitment projectId={project.project_id} canEdit={canUseObjectAction(capabilities, "annotation.request_execution_recruitment", project.can_request_execution_recruitment ?? false)} canRetry={canUseObjectAction(capabilities, "annotation.retry_execution_recruitment", project.can_retry_execution_recruitment ?? false)} operating={project.status === "OPERATING"} /> },
        { key: "output", label: "产出数据配置", children: <ProjectOutputConfig projectId={project.project_id} /> },
      ]} />
    </section>
    {project.can_view_history && <ProjectRecentActivity projectId={project.project_id} onDenied={onDenied} navigate={navigate} />}
  </>;
}
