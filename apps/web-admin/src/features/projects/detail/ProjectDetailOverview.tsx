import { lazy, type ReactNode } from "react";
import { FileTextOutlined, LinkOutlined, RightOutlined } from "@ant-design/icons";
import type { Capabilities, Project } from "../api";
import { safeLink } from "../fieldDefinitions";
import { ProjectDetailFields } from "./ProjectDetailFields";
import { canUseObjectAction, hasBusinessAccess } from "../permissions";
import { ProjectGroupResult } from '../../project-groups/ProjectGroupResult';
import { HistoricalImportEvidence } from "../HistoricalImportEvidence";

const ProjectRecruitmentPanel = lazy(() => import("../ProjectRecruitmentPanel").then(m => ({ default: m.ProjectRecruitmentPanel })));

export function ProjectDetailOverview({ project, capabilities, navigate, onDenied, onChanged, onCategoryChange, manageAll, initialCategory, categoryContent }: { project: Project; capabilities?: Capabilities; navigate: (path: string) => void; onDenied: (error: Error) => void; onChanged: () => void; onCategoryChange: (title: string) => void; manageAll: boolean; initialCategory?: string; categoryContent?: Record<string, ReactNode> }) {
  const sourcePath = manageAll && project.requirement_id != null ? `/requirements/${project.requirement_id}` : `/projects/${project.project_id}/history`;
  const relatedContent =
    <section className="pd-section" aria-label="关联记录">
      <div className="pd-related">
        <button type="button" onClick={() => navigate(sourcePath)}><FileTextOutlined /><span><strong>{project.project_origin === "HISTORICAL_IMPORT" ? "历史导入来源" : project.project_type === "SUBPROJECT" ? "子项目立项记录" : project.requirement_name || "来源需求"}</strong></span><RightOutlined /></button>
        {safeLink(project.management_document_url) ? <a href={project.management_document_url} target="_blank" rel="noreferrer"><LinkOutlined /><span><strong>项目管理文档</strong></span><RightOutlined /></a> : <div className="pd-related-empty"><LinkOutlined /><span><strong>项目管理文档</strong><small>尚未填写</small></span></div>}
      </div>
      <div className="pd-related-panels">
        {project.project_origin === "HISTORICAL_IMPORT" && <HistoricalImportEvidence compact metadata={project.historical_import_metadata} />}
        <ProjectGroupResult projectId={project.project_id} onDenied={onDenied} />
      </div>
    </section>;
  const canConfigurePeople = project.editable_fields ? project.editable_fields.includes("pa_ids") : canUseObjectAction(capabilities, "annotation.edit_project_basics", capabilities?.permissions_mode === "GRANULAR" ? project.can_edit_basics : project.can_edit);
  const canViewOperating = !capabilities ? project.can_view_finance : hasBusinessAccess(capabilities, 'annotation.view_operating_reports') || hasBusinessAccess(capabilities, 'annotation.view_operating_finance') || (capabilities.permissions_mode === 'LEGACY' && capabilities.can_view_projects);
  const memberActions = project.member_actions ?? [];
  const operatingRead = memberActions.some(key => ["weekly_read", "value", "cost", "profit"].includes(key));
  const hasRecruitmentList = !project.member_only_read && capabilities?.operations?.["hr.view_recruitment_requests"] === true;
  const recruitment = <ProjectRecruitmentPanel projectId={project.project_id}
    memberActions={memberActions.includes("project_read") ? memberActions : undefined}
    hasRecruitmentList={hasRecruitmentList} />;
  return <ProjectDetailFields canViewOperating={canViewOperating || operatingRead} categoryContent={{ ...categoryContent, "招聘": recruitment }} project={project} canManageSigning={canUseObjectAction(capabilities, "annotation.manage_project_signing", true)} initialCategory={initialCategory} onCategoryChange={onCategoryChange} navigate={navigate} sourcePath={sourcePath} manageAll={manageAll} onDenied={onDenied} onChanged={onChanged} canConfigurePeople={canConfigurePeople} relatedContent={relatedContent} />;
}
