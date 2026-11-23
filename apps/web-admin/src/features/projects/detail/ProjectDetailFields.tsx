import { ProjectChildren } from "./ProjectChildren";
import { ProjectCustomerInformation } from "../ProjectCustomerInformation";
import { useState, type ReactNode } from "react";
import { Button, Tabs, Tooltip } from "antd";
import { InfoCircleOutlined, LinkOutlined } from "@ant-design/icons";
import type { Project } from "../api";
import { projectDetailGroups } from "./projectDetailGroups";
import { ProjectPersonnel } from "./ProjectPersonnel";
import { ProjectMemberPermissions } from "./ProjectMemberPermissions";
import { ProjectPersonnelEditor } from "./ProjectPersonnelEditor";
import { ProjectSigningDetails } from "./ProjectSigning";

export function ProjectDetailFields({ project, navigate, sourcePath, manageAll, onDenied, onChanged, onCategoryChange, canManageSigning, canConfigurePeople, canViewOperating, relatedContent, initialCategory = "基本信息", categoryContent }: { project: Project; navigate: (path: string) => void; sourcePath: string; manageAll: boolean; onDenied: (error: Error) => void; onChanged: () => void; onCategoryChange: (title: string) => void; canConfigurePeople: boolean; canManageSigning: boolean; canViewOperating?: boolean; relatedContent: ReactNode; initialCategory?: string; categoryContent?: Record<string, ReactNode> }) {
  const [selected, setSelected] = useState(initialCategory);
  const [visited, setVisited] = useState([initialCategory]);
  const [previousInitial, setPreviousInitial] = useState(initialCategory);
  if (previousInitial !== initialCategory) {
    setPreviousInitial(initialCategory);
    setSelected(initialCategory);
    setVisited(current => current.includes(initialCategory) ? current : [...current, initialCategory]);
  }
  const groups = projectDetailGroups(project, navigate, canViewOperating).filter(group => {
    if (!project.member_only_read) return true;
    const keys = project.member_actions ?? [];
    if (group.title === "文档与附件") return keys.includes("output_config");
    if (group.title === "产量与出勤") return project.can_view_full_output || keys.includes("output_read");
    if (group.title === "招聘") return keys.includes("recruitment_read") || keys.includes("recruitment");
    return group.title !== "客户标识与签单" && group.title !== "规则与经营";
  });
  const signingTitle = project.signing_summary?.required === false ? "客户标识" : "客户标识与签单";
  const displayTitle = (title: string) => title === "客户标识与签单" ? signingTitle : title;
  const showRelated = !project.member_only_read;
  // If permissions change, do not leave an inaccessible category selected.
  const active = (showRelated && selected === "关联记录与配置") || groups.some(group => group.title === selected) ? selected : "基本信息";
  const visible = groups.filter(group => group.title === active);
  return <section className="pd-section pd-details" aria-label="按分类查看">
    <div className="pd-category-navigation">
      <Tabs className="pd-category-tabs" type="card" activeKey={active} onChange={title => { setSelected(title); setVisited(current => current.includes(title) ? current : [...current, title]); onCategoryChange(title); }} size="small"
        items={[
        ...groups.map(group => ({ key: group.title, label: displayTitle(group.title) })),
        ...(showRelated ? [{ key: "关联记录与配置", label: "关联记录与配置" }] : []),
      ]} />
      {showRelated && <Button className="pd-source-link" type="link" icon={<LinkOutlined aria-hidden />} onClick={() => navigate(sourcePath)}>{project.project_type === "SUBPROJECT" ? "查看子项目立项记录" : manageAll ? "查看来源需求" : "查看需求快照"}</Button>}
    </div>
    {/* Load category tools on first use; keep drafts mounted while their tab is hidden. */}
    {Object.entries(categoryContent ?? {}).map(([title, content]) => content && visited.includes(title) && groups.some(group => group.title === title)
      ? <div className="pd-business-panels" key={title} hidden={active !== title}>{content}</div> : null)}
    <div className="pd-field-groups pd-field-groups--single">
      {active === "关联记录与配置" && relatedContent}
      {visible.map(group => <section className={`pd-field-group${group.wide ? " pd-field-group--wide" : ""}${group.kind ? ` pd-field-group--${group.kind}` : ""}`} key={group.title} aria-label={displayTitle(group.title)}>
        {group.kind === "signing" && <ProjectCustomerInformation projectId={project.project_id} customerId={project.customer_id} onChanged={onChanged} />}
        {group.kind === "signing" && <ProjectSigningDetails projectId={project.project_id} summary={project.signing_summary} navigate={navigate} onDenied={onDenied} onChanged={onChanged} canManage={canManageSigning} />}
        {group.kind === "people" ? <>
          <ProjectPersonnel key={`${project.project_id}:${project.version}`} projectId={project.project_id} onDenied={onDenied} navigate={navigate}
            configuredActions={<div className="pd-personnel-actions">
              {project.can_manage_member_permissions && <ProjectMemberPermissions key={project.project_id} projectId={project.project_id} pmId={project.pm_id} />}
              {canConfigurePeople && <ProjectPersonnelEditor key={`editor:${project.project_id}:${project.version}`} project={project} onChanged={onChanged} onDenied={onDenied} />}
            </div>} />
        </> : group.fields.length > 0 && <dl className="pd-field-grid">
          {group.fields.map(({ label, value, wide }) => <div className={`pd-field${wide ? " pd-field--wide" : ""}`} key={label}>
            <dt>{label}{label === "密级" && <Tooltip title="密级是资料标记，访问范围由权限管理决定。"><InfoCircleOutlined aria-label="密级说明" /></Tooltip>}</dt>
            <dd>{value ?? <span className="pd-empty">未填写</span>}</dd>
          </div>)}
        </dl>}
        {group.title === "基本信息" && project.project_type === "ORDINARY" && <ProjectChildren key={project.project_id} projectId={project.project_id} navigate={navigate} onDenied={onDenied} />}
      </section>)}
    </div>
  </section>;
}
