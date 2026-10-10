import { useState } from "react";
import { Button, Tabs, Tooltip } from "antd";
import { AppstoreOutlined, InfoCircleOutlined, LinkOutlined, UserOutlined } from "@ant-design/icons";
import type { Project } from "../api";
import { projectDetailGroups } from "./projectDetailGroups";
import { ProjectPersonnel } from "./ProjectPersonnel";

export function ProjectDetailFields({ project, navigate, sourcePath, manageAll, onDenied }: { project: Project; navigate: (path: string) => void; sourcePath: string; manageAll: boolean; onDenied: (error: Error) => void }) {
  const [selected, setSelected] = useState("全部");
  const groups = projectDetailGroups(project, navigate);
  // If permissions change, do not leave an inaccessible category selected.
  const active = groups.some(group => group.title === selected) ? selected : "全部";
  const visible = active === "全部" ? groups : groups.filter(group => group.title === active);
  return <section className="pd-section pd-details" aria-label="按分类查看">
    <header className="pd-section-heading">
      <h2>按分类查看</h2>
      <Button type="link" icon={<LinkOutlined aria-hidden />} onClick={() => navigate(sourcePath)}>{manageAll ? "查看来源需求" : "查看需求快照"}</Button>
    </header>
    <Tabs className="pd-category-tabs" activeKey={active} onChange={setSelected} size="small" items={[
      { key: "全部", label: "全部", icon: <AppstoreOutlined aria-hidden /> },
      ...groups.map(group => ({ key: group.title, label: group.title })),
    ]} />
    <div className={`pd-field-groups${active !== "全部" ? " pd-field-groups--single" : ""}`}>
      {visible.map(group => <section className={`pd-field-group${group.wide ? " pd-field-group--wide" : ""}${group.kind ? ` pd-field-group--${group.kind}` : ""}`} key={group.title} aria-label={group.title}>
        {active === "全部" && group.kind !== "people" && <h3><span className="pd-group-icon" aria-hidden>{group.icon}</span>{group.title}</h3>}
        {group.kind === "people" ? <ProjectPersonnel key={`${project.project_id}:${project.version}`} projectId={project.project_id} onDenied={onDenied} /> : <dl className="pd-field-grid">
          {group.fields.map(({ label, value, wide }) => <div className={`pd-field${wide ? " pd-field--wide" : ""}`} key={label}>
            <dt>{group.kind === "people" && <span className="pd-person-icon" aria-hidden><UserOutlined /></span>}{label}{label === "密级" && <Tooltip title="密级是资料标记，访问范围由权限管理决定。"><InfoCircleOutlined aria-label="密级说明" /></Tooltip>}</dt>
            <dd>{value ?? <span className="pd-empty">未填写</span>}</dd>
          </div>)}
        </dl>}
      </section>)}
    </div>
  </section>;
}
