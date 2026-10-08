import { useCallback, useState } from "react";
import { Button, Descriptions, Dropdown, Modal, Space, Tabs, Tooltip, Typography } from "antd";
import { InfoCircleOutlined, MoreOutlined } from "@ant-design/icons";
import { ObjectDetailPage, PageState } from "@mmos/ui";
import { api, type Capabilities, type Project, type Schema } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ProjectAction, ProjectEdit } from "./ProjectForms";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { safeLink } from "./fieldDefinitions";
import { type ProjectStageKey } from "./projectStages";
import { ProjectLifecycle } from "./ProjectLifecycle";
import { ProjectHistoryPanel } from "./ProjectHistoryPanel";
import { ProjectAcceptances } from "../settlement/ProjectAcceptances";
import { ProjectFinance } from "../settlement/ProjectFinance";
import { AcceptanceEditor } from "../settlement/AcceptanceActions";
import { hasBusinessAccess } from "./permissions";

export type ProjectSection = "overview" | "stages" | "acceptances" | "finance" | "history";
const financeLabels: Record<string, string> = { NOT_APPLICABLE: "暂无", UNINVOICED: "未开票", PARTIAL: "部分完成", INVOICED: "已开完", UNPAID: "未回款", PAID: "已收齐" };

function Overview({ project, navigate, canViewFinance, canViewAcceptance }: { project: Project; navigate: (path: string) => void; canViewFinance: boolean; canViewAcceptance: boolean }) {
  const base = `/projects/${project.project_id}`;
  return <div className="project-overview">
    <Descriptions title="基本资料" column={{ xs: 1, sm: 2, xl: 3 }} items={[
      { key: "purpose", label: "用途", children: project.purpose || "—" },
      { key: "business", label: "业务类型", children: project.business_type || "—" },
      { key: "classification", label: <Space size={4}>密级<Tooltip title="密级是资料标记，访问范围由权限管理决定。"><InfoCircleOutlined aria-label="密级说明" /></Tooltip></Space>, children: project.confidentiality_level || "—" },
      { key: "requirement", label: "来源需求", children: <Button type="link" onClick={() => navigate(`/requirements/${project.requirement_id}`)}>{project.requirement_name}</Button> },
      { key: "parent", label: "父项目", children: project.parent ? `${project.parent.project_code} · ${project.parent.project_name}` : "—" },
      { key: "start", label: "开始日期", children: project.started_on || "—" },
      { key: "end", label: "结束日期", children: project.ended_on || "—" },
    ]} />
    <Descriptions title="进展与资料" column={1} items={[
      { key: "progress", label: "关键进展", children: <Typography.Paragraph ellipsis={{ rows: 3, expandable: true, symbol: "展开" }} style={{ whiteSpace: "pre-wrap", marginBottom: 0 }}>{project.key_progress || "暂无进展记录"}</Typography.Paragraph> },
      { key: "remarks", label: "备注", children: <Typography.Paragraph ellipsis={{ rows: 3, expandable: true, symbol: "展开" }} style={{ whiteSpace: "pre-wrap", marginBottom: 0 }}>{project.remarks || "—"}</Typography.Paragraph> },
      { key: "document", label: "管理文档", children: project.management_document_url && safeLink(project.management_document_url) ? <a href={project.management_document_url} target="_blank" rel="noreferrer">打开管理文档</a> : "—" },
    ]} />
    <div className="project-progress-summary"><Space wrap>
      {canViewAcceptance && <><Typography.Text>{project.acceptance_summary || "尚无验收批次"}</Typography.Text><Button type="link" onClick={() => navigate(`${base}/acceptances`)}>查看分期验收</Button></>}
      {canViewFinance && <><Typography.Text>开票：{financeLabels[project.invoice_status] ?? "暂无"} · 回款：{financeLabels[project.receipt_status] ?? "暂无"}</Typography.Text><Button type="link" onClick={() => navigate(`${base}/finance`)}>查看开票与回款</Button></>}
    </Space></div>
  </div>;
}

export function ProjectDetail({ id, navigate, section = "overview", stageKey, capabilities }: {
  id: number; manageAll: boolean; navigate: (path: string) => void; section?: ProjectSection; stageKey?: ProjectStageKey; capabilities?: Capabilities;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => api.project(id, signal), [id]));
  const [mode, setMode] = useState<"basics" | "progress" | "reassign" | "void" | null>(null);
  const [authority, setAuthority] = useState(capabilities);
  const refresh = () => { setMode(null); state.reload(); };
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); refresh(); }
  if (!state.data) return <ResourceState error={state.error} reload={refresh} />;
  const project = state.data;
  const base = `/projects/${id}`;
  const can = (code: string) => Boolean(capabilities && hasBusinessAccess(capabilities, code));
  const currentRead = (granted: boolean, code: string) => granted && (!capabilities || can(code));
  const canViewAcceptance = currentRead(project.can_view_acceptance, "annotation.view_acceptance");
  const canCreateAcceptance = can("annotation.create_acceptance") && project.status === "OPERATING";
  const financePermissions = {
    can_view_settlement_summary: currentRead(project.can_view_settlement_summary, "annotation.view_settlement_summary"),
    can_view_settlement_invoice: currentRead(project.can_view_settlement_invoice, "annotation.view_settlement_invoice"),
    can_view_settlement_receipt: currentRead(project.can_view_settlement_receipt, "annotation.view_settlement_receipt"),
    can_view_settlement_receivable: currentRead(project.can_view_settlement_receivable, "annotation.view_settlement_receivable"),
  };
  const canViewFinance = Object.values(financePermissions).some(Boolean);
  const lifecycleCodes: Record<Schema["DeliveryAction"]["action"], string> = { ESTABLISH: "annotation.establish_project", START: "annotation.start_project_execution", FINAL_REVIEW: "annotation.request_final_acceptance", REOPEN: "annotation.reopen_project_execution", SETTLE: "annotation.start_project_settlement", CLOSE: "annotation.close_project" };
  const lifecycleActions = (project.lifecycle_actions ?? []).filter((action): action is Schema["DeliveryAction"]["action"] => action in lifecycleCodes && (!capabilities || capabilities.permissions_mode === "LEGACY" || can(lifecycleCodes[action as Schema["DeliveryAction"]["action"]])));
  const activeSection = section === "stages" ? (stageKey === "acceptance" ? "acceptances" : stageKey === "settlement" ? "finance" : stageKey === "initiation" ? "history" : "overview") : section;
  const paths: Record<ProjectSection, string> = { overview: base, stages: `${base}/stages`, acceptances: `${base}/acceptances`, finance: `${base}/finance`, history: `${base}/history` };
  const actions = [
    ...(project.can_reassign ? [{ key: "reassign", label: "改派 PM" }] : []),
    ...(project.can_void ? [{ key: "void", label: "作废项目", danger: true }] : []),
  ];
  const content = activeSection === "overview" ? <Overview project={project} navigate={navigate} canViewFinance={financePermissions.can_view_settlement_summary} canViewAcceptance={canViewAcceptance} />
    : activeSection === "acceptances" ? canViewAcceptance ? <ProjectAcceptances capabilities={capabilities} projectId={id} canCreate={canCreateAcceptance} navigate={navigate} onChanged={refresh} onDenied={state.deny} /> : canCreateAcceptance ? <AcceptanceEditor projectId={id} allowed={canCreateAcceptance} onChanged={refresh} onDenied={state.deny} /> : <PageState state="forbidden" />
    : activeSection === "finance" ? canViewFinance ? <ProjectFinance capabilities={capabilities} projectId={id} permissions={financePermissions} canManage={can("annotation.create_settlement_invoice")} canRecord={can("annotation.create_settlement_receipt")} canAllocate={can("annotation.allocate_settlement_receipt")} onDenied={state.deny} /> : <PageState state="forbidden" />
    : project.can_view_history ? <ProjectHistoryPanel projectId={id} onDenied={state.deny} /> : <PageState state="forbidden" />;
  const tabs = [{ key: "overview", label: "概况" }, ...(canViewAcceptance || canCreateAcceptance ? [{ key: "acceptances", label: "分期验收" }] : []), ...(canViewFinance ? [{ key: "finance", label: "开票与回款" }] : []), ...(project.can_view_history ? [{ key: "history", label: "变更记录" }] : [])];
  return <div className="project-detail-page"><ObjectDetailPage title={project.project_name} actions={<Space wrap>
    <Button onClick={() => navigate("/projects")}>返回项目列表</Button><Button onClick={refresh}>刷新项目</Button>
    {project.can_edit_basics && <Button onClick={() => setMode("basics")}>维护基础资料</Button>}
    {project.can_update_progress && <Button onClick={() => setMode("progress")}>更新项目进展</Button>}
    {actions.length > 0 && <Dropdown menu={{ items: actions, onClick: ({ key }) => setMode(key as "reassign" | "void") }} trigger={["click"]}><Button aria-label="更多操作" icon={<MoreOutlined aria-hidden />}>更多操作</Button></Dropdown>}
  </Space>}>
    <Descriptions className="project-detail-summary" size="small" column={{ xs: 1, sm: 2, xl: 4 }} items={[
      { key: "code", label: "项目编号", children: <CodeValue value={project.project_code} /> },
      { key: "customer", label: "客户", children: project.customer_name },
      { key: "pm", label: "当前 PM", children: project.pm_name },
      { key: "status", label: "项目状态", children: <EnumTag domain="project" value={project.status} /> },
    ]} />
    {lifecycleActions.length > 0 && <ProjectLifecycle projectId={id} projectVersion={project.version} actions={lifecycleActions} onChanged={refresh} onDenied={state.deny} />}
    <Tabs activeKey={activeSection} onChange={(key) => navigate(paths[key as ProjectSection])} items={tabs.map((tab) => ({ ...tab, children: tab.key === activeSection ? content : null }))} />
    {!tabs.some((tab) => tab.key === activeSection) && <PageState state="forbidden" />}
    <Modal title={mode === "basics" ? "维护基础资料" : mode === "progress" ? "更新项目进展" : mode === "reassign" ? "改派 PM" : "作废项目"} open={Boolean(mode)} footer={null} onCancel={() => setMode(null)} destroyOnHidden width={640}>
      {mode === "basics" || mode === "progress" ? <ProjectEdit project={project} category={mode} onSaved={refresh} onDenied={state.deny} onCancel={() => setMode(null)} /> : mode && <ProjectAction project={project} action={mode} onSaved={refresh} onDenied={state.deny} onCancel={() => setMode(null)} />}
    </Modal>
  </ObjectDetailPage></div>;
}
