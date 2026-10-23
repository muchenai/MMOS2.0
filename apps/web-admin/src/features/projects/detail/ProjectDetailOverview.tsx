import { useState } from "react";
import { Collapse } from "antd";
import { FileTextOutlined, LinkOutlined, TeamOutlined, RightOutlined } from "@ant-design/icons";
import type { Capabilities, Project } from "../api";
import { safeLink } from "../fieldDefinitions";
import { ProjectOutputConfig } from "../ProjectOutputConfig";
import { ProjectRecruitment } from "../ProjectRecruitment";
import { ProjectDetailFields } from "./ProjectDetailFields";
import { canUseObjectAction } from "../permissions";
import { ProjectGroupResult } from '../../project-groups/ProjectGroupResult';
import { HistoricalImportEvidence } from "../HistoricalImportEvidence";

export function ProjectDetailOverview({ project, capabilities, navigate, onDenied, onChanged, onCategoryChange, manageAll, initialCategory }: { project: Project; capabilities?: Capabilities; navigate: (path: string) => void; onDenied: (error: Error) => void; onChanged: () => void; onCategoryChange: (title: string) => void; manageAll: boolean; initialCategory?: string }) {
  const [configKeys, setConfigKeys] = useState<string[]>([]);
  const sourcePath = manageAll && project.requirement_id != null ? `/requirements/${project.requirement_id}` : `/projects/${project.project_id}/history`;
  const relatedContent =
    <section className="pd-section" aria-label="关联记录">
      <div className="pd-related">
        <button type="button" onClick={() => navigate(sourcePath)}><FileTextOutlined /><span><strong>{project.project_origin === "HISTORICAL_IMPORT" ? "历史导入来源" : project.project_type === "SUBPROJECT" ? "子项目立项记录" : project.requirement_name || "来源需求"}</strong><small>{project.project_origin === "HISTORICAL_IMPORT" ? "保留源编号 · 查看导入证据" : project.project_type === "SUBPROJECT" ? "立项及报价一次确认" : manageAll ? "项目需求记录" : "来源需求快照 · 创建申请记录"}</small></span><RightOutlined /></button>
        <button type="button" onClick={() => setConfigKeys(configKeys.length ? [] : ["recruitment", "output"])} aria-expanded={configKeys.length > 0}><TeamOutlined /><span><strong>项目人员与产出配置</strong><small>查看现有项目配置</small></span><RightOutlined /></button>
        {safeLink(project.management_document_url) ? <a href={project.management_document_url} target="_blank" rel="noreferrer"><LinkOutlined /><span><strong>项目管理文档</strong><small>打开关联文档</small></span><RightOutlined /></a> : <div className="pd-related-empty"><LinkOutlined /><span><strong>项目管理文档</strong><small>尚未填写</small></span></div>}
      </div>
      {project.project_origin === "HISTORICAL_IMPORT" && <HistoricalImportEvidence metadata={project.historical_import_metadata} />}
      <ProjectGroupResult projectId={project.project_id} onDenied={onDenied} />
      <Collapse className="pd-config" activeKey={configKeys} onChange={setConfigKeys} items={[
        { key: "recruitment", label: "执行招聘", children: <ProjectRecruitment projectId={project.project_id} canEdit={canUseObjectAction(capabilities, "annotation.request_execution_recruitment", project.can_request_execution_recruitment ?? false)} canRetry={canUseObjectAction(capabilities, "annotation.retry_execution_recruitment", project.can_retry_execution_recruitment ?? false)} operating={project.status === "OPERATING"} /> },
        { key: "output", label: "产出数据配置", children: <ProjectOutputConfig projectId={project.project_id} /> },
      ]} />
    </section>;
  const visibleProject = { ...project, signing_summary: canUseObjectAction(capabilities, "annotation.view_quotation", Boolean(project.signing_summary)) ? project.signing_summary : null };
  const canConfigurePeople = canUseObjectAction(capabilities, "annotation.edit_project_basics", capabilities?.permissions_mode === "GRANULAR" ? project.can_edit_basics : project.can_edit);
  return <ProjectDetailFields project={visibleProject} initialCategory={initialCategory} onCategoryChange={onCategoryChange} navigate={navigate} sourcePath={sourcePath} manageAll={manageAll} onDenied={onDenied} onChanged={onChanged} canConfigurePeople={canConfigurePeople} relatedContent={relatedContent} />;
}
