import { useState, type ReactNode } from "react";
import { Collapse } from "antd";
import { FileTextOutlined, LinkOutlined, TeamOutlined, RightOutlined } from "@ant-design/icons";
import type { Capabilities, Project } from "../api";
import { safeLink } from "../fieldDefinitions";
import { ProjectRecruitment } from "../ProjectRecruitment";
import { ProjectDetailFields } from "./ProjectDetailFields";
import { canUseObjectAction, hasBusinessAccess } from "../permissions";
import { ProjectGroupResult } from '../../project-groups/ProjectGroupResult';
import { HistoricalImportEvidence } from "../HistoricalImportEvidence";

export function ProjectDetailOverview({ project, capabilities, navigate, onDenied, onChanged, onCategoryChange, manageAll, initialCategory, categoryContent }: { project: Project; capabilities?: Capabilities; navigate: (path: string) => void; onDenied: (error: Error) => void; onChanged: () => void; onCategoryChange: (title: string) => void; manageAll: boolean; initialCategory?: string; categoryContent?: Record<string, ReactNode> }) {
  const [configKeys, setConfigKeys] = useState<string[]>([]);
  const sourcePath = manageAll && project.requirement_id != null ? `/requirements/${project.requirement_id}` : `/projects/${project.project_id}/history`;
  const relatedContent =
    <section className="pd-section" aria-label="关联记录">
      <div className="pd-related">
        <button type="button" onClick={() => navigate(sourcePath)}><FileTextOutlined /><span><strong>{project.project_origin === "HISTORICAL_IMPORT" ? "历史导入来源" : project.project_type === "SUBPROJECT" ? "子项目立项记录" : project.requirement_name || "来源需求"}</strong></span><RightOutlined /></button>
        <button type="button" onClick={() => setConfigKeys(configKeys.length ? [] : ["recruitment"])} aria-expanded={configKeys.length > 0}><TeamOutlined /><span><strong>项目人员配置</strong></span><RightOutlined /></button>
        {safeLink(project.management_document_url) ? <a href={project.management_document_url} target="_blank" rel="noreferrer"><LinkOutlined /><span><strong>项目管理文档</strong></span><RightOutlined /></a> : <div className="pd-related-empty"><LinkOutlined /><span><strong>项目管理文档</strong><small>尚未填写</small></span></div>}
      </div>
      {project.project_origin === "HISTORICAL_IMPORT" && <HistoricalImportEvidence metadata={project.historical_import_metadata} />}
      <ProjectGroupResult projectId={project.project_id} onDenied={onDenied} />
      <Collapse className="pd-config" activeKey={configKeys} onChange={setConfigKeys} items={[
        { key: "recruitment", label: "执行招聘", children: <ProjectRecruitment projectId={project.project_id} canEdit={canUseObjectAction(capabilities, "annotation.request_execution_recruitment", project.can_request_execution_recruitment ?? false)} canRetry={canUseObjectAction(capabilities, "annotation.retry_execution_recruitment", project.can_retry_execution_recruitment ?? false)} operating={project.status === "OPERATING"} /> },
      ]} />
    </section>;
  const visibleProject = { ...project, signing_summary: canUseObjectAction(capabilities, "annotation.view_quotation", Boolean(project.signing_summary)) ? project.signing_summary : null };
  const canConfigurePeople = canUseObjectAction(capabilities, "annotation.edit_project_basics", capabilities?.permissions_mode === "GRANULAR" ? project.can_edit_basics : project.can_edit);
  const canViewOperating = !capabilities ? project.can_view_finance : hasBusinessAccess(capabilities, 'annotation.view_operating_reports') || hasBusinessAccess(capabilities, 'annotation.view_operating_finance') || (capabilities.permissions_mode === 'LEGACY' && capabilities.can_view_projects);
  return <ProjectDetailFields canViewOperating={canViewOperating} categoryContent={categoryContent} project={visibleProject} initialCategory={initialCategory} onCategoryChange={onCategoryChange} navigate={navigate} sourcePath={sourcePath} manageAll={manageAll} onDenied={onDenied} onChanged={onChanged} canConfigurePeople={canConfigurePeople} relatedContent={relatedContent} />;
}
