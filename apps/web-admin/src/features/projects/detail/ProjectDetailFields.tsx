import { ProjectChildren } from "./ProjectChildren";
import { lazy, Suspense, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Button, Spin, Tabs, Tooltip } from "antd";
import { InfoCircleOutlined, LeftOutlined, RightOutlined, LinkOutlined } from "@ant-design/icons";
import type { Project } from "../api";
import { projectDetailGroups } from "./projectDetailGroups";

const ProjectCustomerInformation = lazy(() => import("../ProjectCustomerInformation").then(m => ({ default: m.ProjectCustomerInformation })));
const ProjectPersonnelPanel = lazy(() => import("./ProjectPersonnelPanel").then(m => ({ default: m.ProjectPersonnelPanel })));
const ProjectSigningDetails = lazy(() => import("./ProjectSigning").then(m => ({ default: m.ProjectSigningDetails })));

const tabPanelFallback = <div style={{ padding: 24, textAlign: "center" }}><Spin /></div>;

function ScrollableTabBar({ active, children }: { active: string; children: ReactNode }) {
  const bar = useRef<HTMLDivElement>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ overflow: false, left: false, right: false });

  useLayoutEffect(() => {
    const frame = bar.current!;
    const view = viewport.current!;
    const tabs = view.firstElementChild!;
    const measure = () => {
      const overflow = tabs.getBoundingClientRect().width > frame.clientWidth + 1;
      setEdges({ overflow, left: view.scrollLeft > 1, right: view.scrollLeft + view.clientWidth < view.scrollWidth - 1 });
    };
    const observer = new ResizeObserver(measure);
    [frame, view, tabs].forEach(element => observer.observe(element));
    view.addEventListener("scroll", measure);
    measure();
    return () => { observer.disconnect(); view.removeEventListener("scroll", measure); };
  }, []);

  useLayoutEffect(() => {
    const view = viewport.current!;
    const tab = view.querySelector('[aria-selected="true"]')?.getBoundingClientRect();
    if (!tab) return;
    const bounds = view.getBoundingClientRect();
    if (tab.left < bounds.left) view.scrollLeft += tab.left - bounds.left;
    else if (tab.right > bounds.right) view.scrollLeft += tab.right - bounds.right;
  }, [active, edges.overflow]);

  const move = (direction: number) => {
    const view = viewport.current!;
    view.scrollBy({ left: direction * Math.max(1, view.clientWidth * 0.8), behavior: "auto" });
  };
  return <div className="pd-tab-bar" ref={bar}>
    {edges.overflow && <Button type="text" aria-label="向左滚动页签" disabled={!edges.left} icon={<LeftOutlined />} onClick={() => move(-1)} />}
    <div ref={viewport} className="pd-tab-viewport">{children}</div>
    {edges.overflow && <Button type="text" aria-label="向右滚动页签" disabled={!edges.right} icon={<RightOutlined />} onClick={() => move(1)} />}
  </div>;
}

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
    if (group.title === "文档与附件") return keys.includes("management_link") || keys.includes("output_config");
    if (group.title === "出勤") return keys.includes("monthly_attendance_read");
    if (group.title === "产量") return project.can_view_full_output || keys.includes("output_read");
    if (group.title === "招聘") return keys.includes("recruitment_read") || keys.includes("recruitment");
    if (group.kind === "signing") return Boolean(project.signing_summary);
    return group.title !== "规则与经营";
  });
  const signingTitle = project.member_only_read ? "签单资料" : project.signing_summary?.required === false ? "客户标识" : "客户标识与签单";
  const displayTitle = (title: string) => title === "客户标识与签单" ? signingTitle : title;
  const showRelated = !project.member_only_read;
  // If permissions change, do not leave an inaccessible category selected.
  const active = (showRelated && selected === "关联记录与配置") || groups.some(group => group.title === selected) ? selected : "基本信息";
  const visible = groups.filter(group => group.title === active);
  return <section className="pd-section pd-details" aria-label="按分类查看">
    <div className="pd-category-navigation">
      <ScrollableTabBar active={active}><Tabs className="pd-category-tabs" type="card" activeKey={active} onChange={title => { setSelected(title); setVisited(current => current.includes(title) ? current : [...current, title]); onCategoryChange(title); }} size="small"
        items={[
        ...groups.map(group => ({ key: group.title, label: displayTitle(group.title) })),
        ...(showRelated ? [{ key: "关联记录与配置", label: "关联记录与配置" }] : []),
      ]} /></ScrollableTabBar>
      {showRelated && <Button className="pd-source-link" type="link" icon={<LinkOutlined aria-hidden />} onClick={() => navigate(sourcePath)}>{project.project_type === "SUBPROJECT" ? "查看子项目立项记录" : manageAll ? "查看来源需求" : "查看需求快照"}</Button>}
    </div>
    {/* Load category tools on first use; keep drafts mounted while their tab is hidden. */}
    {Object.entries(categoryContent ?? {}).map(([title, content]) => content && visited.includes(title) && groups.some(group => group.title === title)
      ? <div className="pd-business-panels" key={title} hidden={active !== title}><Suspense fallback={tabPanelFallback}>{content}</Suspense></div> : null)}
    <div className="pd-field-groups pd-field-groups--single">
      {active === "关联记录与配置" && relatedContent}
      {visible.map(group => <section className={`pd-field-group${group.wide ? " pd-field-group--wide" : ""}${group.kind ? ` pd-field-group--${group.kind}` : ""}`} key={group.title} aria-label={displayTitle(group.title)}>
        {group.kind === "signing" && !project.member_only_read && <Suspense fallback={tabPanelFallback}><ProjectCustomerInformation projectId={project.project_id} customerId={project.customer_id} onChanged={onChanged} variant="signing" /></Suspense>}
        {group.kind === "signing" && <Suspense fallback={tabPanelFallback}><ProjectSigningDetails projectId={project.project_id} summary={project.signing_summary} navigate={navigate} onDenied={onDenied} onChanged={onChanged} canManage={canManageSigning} memberOnly={project.member_only_read === true} /></Suspense>}
        {group.kind === "people" ? <Suspense fallback={tabPanelFallback}>
          <ProjectPersonnelPanel project={project} canConfigurePeople={canConfigurePeople} navigate={navigate} onDenied={onDenied} onChanged={onChanged} />
        </Suspense> : group.fields.length > 0 && <dl className="pd-field-grid">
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
