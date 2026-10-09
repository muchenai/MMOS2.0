import { useState } from "react";
import { Button, Collapse, Tabs } from "antd";
import { FileTextOutlined, LinkOutlined, TeamOutlined, RightOutlined } from "@ant-design/icons";
import type { Project } from "../api";
import { projectStageItems } from "../projectStages";
import { safeLink } from "../fieldDefinitions";
import { ProjectOutputConfig } from "../ProjectOutputConfig";
import { ProjectRecruitment } from "../ProjectRecruitment";
import { ProjectDetailFields } from "./ProjectDetailFields";
import { ProjectRecentActivity } from "./ProjectRecentActivity";

export function ProjectDetailOverview({ project, navigate, onDenied, manageAll }: { project: Project; navigate: (path: string) => void; onDenied: (error: Error) => void; manageAll: boolean }) {
  const [stage, setStage] = useState("initiation");
  const [configKeys, setConfigKeys] = useState<string[]>([]);
  const stages = projectStageItems(project).map(item => ({ ...item, label: ({ initiation: "立项申请", execution: "项目运行", settlement: "开票与回款", closure: "项目结束" } as Record<string, string>)[item.key] ?? item.label }));
  const records = stages.filter(item => item.key !== "closure" && (item.key !== "settlement" || project.can_view_finance));
  const current = records.find(item => item.key === stage) ?? records[0];
  const sourcePath = manageAll ? `/requirements/${project.requirement_id}` : `/projects/${project.project_id}/history`;
  return <>
    <section className="pd-section">
      <header className="pd-section-heading"><div><small>项目流程</small><h2>状态节点</h2></div><div className="pd-legend"><span>已完成</span><span>进行中</span><span>未完成 / 未知</span></div></header>
      <nav className="pd-stage-flow" aria-label="项目状态节点">{stages.map(item => <div className={`pd-stage pd-stage--${item.tone}`} key={item.key}>
        {item.key === "settlement" && !project.can_view_finance ? <span className="pd-stage-body" title="暂无财务查看权限"><i /><span>{item.label}</span><small>无查看权限</small></span> : <button type="button" aria-label={`${item.label}：${item.stateLabel}`} onClick={() => navigate(item.href)}><i /><span>{item.label}</span><small>{item.stateLabel}</small></button>}
      </div>)}</nav>
    </section>
    <ProjectDetailFields project={project} navigate={navigate} sourcePath={sourcePath} manageAll={manageAll} />
    <section className="pd-section" aria-label="阶段记录入口">
      <header className="pd-section-heading"><div><small>业务记录</small><h2>阶段记录入口</h2></div></header>
      <div className="pd-records"><Tabs activeKey={current.key} onChange={setStage} items={records.map(item => ({ key: item.key, label: <span>{item.label} <RightOutlined /></span> }))} />
        <div className="pd-stage-record"><span>{current.stateLabel}</span><Button type="link" onClick={() => navigate(current.href)}>进入{current.label}管理 <RightOutlined /></Button></div>
        <p className="pd-note">查看当前项目的真实记录，不改变项目状态。项目编号：{project.project_code}</p>
      </div>
    </section>
    <section className="pd-section" aria-label="关联记录">
      <header className="pd-section-heading"><div><small>项目需求来源</small><h2>关联记录</h2></div></header>
      <div className="pd-related">
        <button type="button" onClick={() => navigate(sourcePath)}><FileTextOutlined /><span><strong>{project.requirement_name || "来源需求"}</strong><small>{manageAll ? "项目需求记录" : "来源需求快照 · 创建申请记录"}</small></span><RightOutlined /></button>
        <button type="button" onClick={() => setConfigKeys(configKeys.length ? [] : ["recruitment", "output"])} aria-expanded={configKeys.length > 0}><TeamOutlined /><span><strong>项目人员与产出配置</strong><small>查看现有项目配置</small></span><RightOutlined /></button>
        {safeLink(project.management_document_url) ? <a href={project.management_document_url} target="_blank" rel="noreferrer"><LinkOutlined /><span><strong>项目管理文档</strong><small>打开关联文档</small></span><RightOutlined /></a> : <div className="pd-related-empty"><LinkOutlined /><span><strong>项目管理文档</strong><small>尚未填写</small></span></div>}
      </div>
      <Collapse className="pd-config" activeKey={configKeys} onChange={setConfigKeys} items={[
        { key: "recruitment", label: "执行招聘", children: <ProjectRecruitment projectId={project.project_id} canEdit={project.can_edit} operating={project.status === "OPERATING"} /> },
        { key: "output", label: "产出数据配置", children: <ProjectOutputConfig projectId={project.project_id} /> },
      ]} />
    </section>
    <ProjectRecentActivity projectId={project.project_id} onDenied={onDenied} navigate={navigate} />
  </>;
}
