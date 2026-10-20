import { useCallback, useState } from "react";
import { App, Button, Dropdown, Modal, Space } from "antd";
import { ArrowLeftOutlined, EditOutlined, HistoryOutlined, MoreOutlined } from "@ant-design/icons";
import { PageState } from "@mmos/ui";
import { api, type Capabilities, type Schema } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ProjectAction, ProjectEdit } from "./ProjectForms";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { type ProjectStageKey } from "./projectStages";
import { amendmentApi } from "../quotations/amendmentApi";
import { ProjectLifecycle } from "./ProjectLifecycle";
import { ProjectHistoryPanel } from "./ProjectHistoryPanel";
import { ProjectAcceptances } from "../settlement/ProjectAcceptances";
import { ProjectFinance } from "../settlement/ProjectFinance";
import { AcceptanceEditor } from "../settlement/AcceptanceActions";
import { AcceptanceV2Editor } from "../settlement/AcceptanceV2";
import type { Acceptance } from "../settlement/api";
import { ProjectDetailOverview } from "./detail/ProjectDetailOverview";
import { ProjectCompactStages } from "./detail/ProjectCompactStages";
import { projectRisk } from "./detail/projectDetailGroups";
import "./detail/project-detail.css";

export type ProjectSection = "overview" | "stages" | "acceptances" | "finance" | "history" | "signing";
import { canUseObjectAction, hasBusinessAccess } from "./permissions";

export function ProjectDetail({ id, manageAll, navigate, section = "overview", stageKey, capabilities }: {
  id: number; manageAll: boolean; navigate: (path: string) => void; section?: ProjectSection; stageKey?: ProjectStageKey; capabilities?: Capabilities;
}) {
  const { message } = App.useApp();
  const state = useResource(useCallback((signal: AbortSignal) => api.project(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const [category, setCategory] = useState<{ projectId: number; title: string }>();
  const [mode, setMode] = useState<"edit" | "reassign" | "void" | null>(null);
  const [authority, setAuthority] = useState(capabilities);
  const refresh = () => { setMode(null); state.reload(); };
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); refresh(); }
  if (!state.data) return <ResourceState error={state.error} reload={refresh} />;
  const project = state.data;
  const base = `/projects/${id}`;
  const can = (code: string) => Boolean(capabilities && hasBusinessAccess(capabilities, code));
  const currentRead = (granted: boolean, code: string) => granted && (!capabilities || can(code));
  const legacy = capabilities?.permissions_mode !== "GRANULAR";
  const canEditBasics = canUseObjectAction(capabilities, "annotation.edit_project_basics", legacy ? project.can_edit : project.can_edit_basics);
  const canEditProgress = canUseObjectAction(capabilities, "annotation.update_project_progress", legacy ? project.can_edit : project.can_update_progress);
  const modeAllowed = mode === "edit" ? canEditBasics
    : mode === "reassign" ? project.can_reassign : mode === "void" ? project.can_void : true;
  if (mode && !modeAllowed) setMode(null);
  const canViewAcceptance = currentRead(project.can_view_acceptance, "annotation.view_acceptance");
  const canCreateAcceptance = currentRead(project.can_create_acceptance, "annotation.create_acceptance");
  const acceptanceSaved = (batch?: Acceptance) => {
    void message?.success(batch?.status === "SUBMITTED" ? "验收已提交" : project.commercial_workflow_version === 2 ? "验收草稿已保存" : "验收批次已创建");
    refresh();
  };
  const financePermissions = {
    can_view_settlement_summary: currentRead(project.can_view_settlement_summary, "annotation.view_settlement_summary"),
    can_view_settlement_invoice: currentRead(project.can_view_settlement_invoice, "annotation.view_settlement_invoice"),
    can_view_settlement_receipt: currentRead(project.can_view_settlement_receipt, "annotation.view_settlement_receipt"),
    can_view_settlement_receivable: currentRead(project.can_view_settlement_receivable, "annotation.view_settlement_receivable"),
  };
  const canViewFinance = Object.values(financePermissions).some(Boolean);
  const lifecycleCodes: Record<Schema["DeliveryAction"]["action"], string> = { ESTABLISH: "annotation.establish_project", START: "annotation.start_project_execution", FINAL_REVIEW: "annotation.request_final_acceptance", REOPEN: "annotation.reopen_project_execution", SETTLE: "annotation.start_project_settlement", CLOSE: "annotation.close_project", PAUSE: "annotation.pause_project_execution", RESUME: "annotation.resume_project_execution", UPDATE_PLAN: "annotation.update_project_execution_plan" };
  const lifecycleActions = (project.lifecycle_actions ?? []).filter((action): action is Schema["DeliveryAction"]["action"] => (!capabilities || capabilities.permissions_mode === "LEGACY" || Boolean(lifecycleCodes[action as Schema["DeliveryAction"]["action"]] && can(lifecycleCodes[action as Schema["DeliveryAction"]["action"]]!))));
  const canUseLifecycle = lifecycleActions.length > 0;
  const activeSection = section === "signing" ? "overview" : section === "stages" ? (stageKey === "acceptance" ? "acceptances" : stageKey === "settlement" ? "finance" : stageKey === "initiation" ? "history" : "overview") : section;
  const paths: Record<ProjectSection, string> = { overview: base, stages: `${base}/stages`, acceptances: `${base}/acceptances`, finance: `${base}/finance`, history: `${base}/history`, signing: `${base}/signing` };
  const actions = [
    ...(project.can_reassign ? [{ key: "reassign", label: "改派 PM" }] : []),
    ...(project.can_void ? [{ key: "void", label: "作废项目", danger: true }] : []),
  ];
  const content = activeSection === "overview" ? <ProjectDetailOverview project={project} initialCategory={section === "signing" ? "客户标识与签单" : category?.projectId === id ? category.title : undefined} onCategoryChange={title => setCategory({ projectId: id, title })} capabilities={capabilities} navigate={navigate} onDenied={state.deny} onChanged={refresh} manageAll={manageAll} />
    : activeSection === "acceptances" ? canViewAcceptance || canCreateAcceptance ? <ProjectAcceptances capabilities={capabilities} canView={canViewAcceptance} canCreate={canCreateAcceptance} projectId={id} workflowVersion={project.commercial_workflow_version} projectSource={project} navigate={navigate} onChanged={refresh} onDenied={state.deny} /> : <PageState state="forbidden" />
    : activeSection === "finance" ? canViewFinance ? <ProjectFinance projectId={id} projectType={project.project_type} capabilities={capabilities} permissions={financePermissions} canViewQuotation={Boolean(project.signing_summary) && (!capabilities || legacy || can("annotation.view_quotation"))} canManage={can("annotation.create_settlement_invoice")} canRecord={can("annotation.create_settlement_receipt")} canAllocate={can("annotation.allocate_settlement_receipt")} onDenied={state.deny} /> : <PageState state="forbidden" />
    : project.can_view_history ? <ProjectHistoryPanel projectId={id} onDenied={state.deny} /> : <PageState state="forbidden" />;
  return <div className="project-detail-page pd-screen">
    <header className="pd-screen-bar">
      <div className="pd-screen-main">
        <Button className="pd-back" icon={<ArrowLeftOutlined aria-hidden />} onClick={() => navigate("/projects")}>返回项目列表</Button>
      </div>
      <Space wrap className="pd-screen-actions">
        {can("annotation.create_subproject") && (capabilities?.operations?.["annotation.assign_application_pm"] || capabilities?.person_id === project.pm_id) && project.project_type === "ORDINARY" && !project.parent && project.status !== "VOIDED" && <Button onClick={() => navigate(`/applications/subprojects/new/parent/${id}`)}>发起子项目立项</Button>}
        {canCreateAcceptance && (project.commercial_workflow_version === 2
          ? <AcceptanceV2Editor key={`acceptance:${id}`} allowed={canCreateAcceptance} canSubmit={!capabilities || legacy || can("annotation.submit_acceptance")} triggerLabel="发起验收" triggerType="primary" projectId={id} projectSource={project} onChanged={acceptanceSaved} onDenied={state.deny} />
          : <AcceptanceEditor key={`acceptance:${id}`} allowed={canCreateAcceptance} triggerLabel="发起验收" triggerType="primary" projectId={id} projectSource={project} onChanged={acceptanceSaved} onDenied={state.deny} />)}
        {canUseLifecycle && ["OPERATING", "PAUSED"].includes(project.status) && <ProjectLifecycle key={project.version} projectId={id} projectVersion={project.version} actions={lifecycleActions.filter(action => action === "PAUSE" || action === "RESUME")} onChanged={refresh} onDenied={state.deny} />}
        {["WAITING_QUOTE", "QUOTING"].includes(project.status) && <Button onClick={() => navigate(`/quotations/${id}`)}>{can("annotation.change_quotation") ? "提交项目报价" : "查看项目报价"}</Button>}
        {project.signing_summary?.quote_id && !project.signing_summary.has_newer_quote && !["CLOSED", "VOIDED", "CANCELLED", "ENDED"].includes(project.status) && can("annotation.view_quotation") && can("annotation.apply_quotation_amendment") && <ProjectQuotationAmendmentEntry id={id} navigate={navigate} />}
        {project.can_view_history && <Button icon={<HistoryOutlined aria-hidden />} onClick={() => navigate(paths.history)}>状态记录</Button>}
        {canEditBasics && <Button type="primary" icon={<EditOutlined aria-hidden />} onClick={() => setMode("edit")}>{legacy ? "编辑资料" : "编辑基础信息"}</Button>}
        {actions.length > 0 && <Dropdown menu={{ items: actions, onClick: ({ key }) => setMode(key as "reassign" | "void") }} trigger={["click"]}><Button aria-label="更多操作" icon={<MoreOutlined aria-hidden />}>更多操作</Button></Dropdown>}
      </Space>
    </header>
    <section className="pd-hero" aria-label="项目摘要">
      <div className="pd-hero-identity">
        <div className="pd-kicker">项目编号：<CodeValue value={project.project_code} /></div>
        <div className="pd-title-row"><h1 id="page-title" tabIndex={-1}>{project.project_name}</h1><EnumTag domain="project" value={project.status} />{activeSection === "overview" && <ProjectCompactStages project={project} navigate={navigate} onDenied={state.deny} />}</div>
      </div>
      <div className="pd-hero-head"><div><div className="pd-customer"><strong>{project.customer_name}</strong><EnumTag domain="businessType" value={project.business_type} /><EnumTag domain="security" value={project.confidentiality_level} /></div><p>主项目：{project.parent ? `${project.parent.project_code} · ${project.parent.project_name}` : "无主项目"}</p></div></div>
      <dl className="pd-stats"><div><dt>PM</dt><dd>{project.pm_name || "未填写"}</dd></div><div><dt>开始日期</dt><dd>{project.started_on || "未填写"}</dd></div><div><dt>风险等级</dt><dd>{projectRisk(project.risk_level)}</dd></div><div><dt>人效</dt><dd className="pd-unavailable">暂未接入</dd></div></dl>
    </section>
    {canUseLifecycle && (project.commercial_workflow_version === 1 || !legacy || !["OPERATING", "PAUSED"].includes(project.status)) && <div className="pd-lifecycle"><ProjectLifecycle key={project.version} projectId={id} projectVersion={project.version} executionPlan={project.execution_plan} actions={lifecycleActions.filter(action => action !== "PAUSE" && action !== "RESUME")} onChanged={refresh} onDenied={state.deny} /></div>}
    <div className="pd-page-content">
      {activeSection !== "overview" && <Button className="pd-back" icon={<ArrowLeftOutlined aria-hidden />} onClick={() => navigate(base)}>返回项目详情</Button>}
      {content}
    </div>
    <Modal title={mode === "edit" ? "编辑项目资料" : mode === "reassign" ? "改派 PM" : "作废项目"} open={Boolean(mode)} footer={null} onCancel={() => setMode(null)} destroyOnHidden width={mode === "edit" ? 880 : 640}>
      {mode === "edit" ? <ProjectEdit project={project} allowProgress={canEditProgress} onSaved={refresh} onDenied={state.deny} onCancel={() => setMode(null)} /> : mode && <ProjectAction project={project} action={mode} onSaved={refresh} onDenied={state.deny} onCancel={() => setMode(null)} />}
    </Modal>
  </div>;
}


function ProjectQuotationAmendmentEntry({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => amendmentApi.context(id, signal), [id]), { refreshOnPermissionsChanged: true });
  return state.data?.capabilities.can_apply ? <Button onClick={() => navigate(`/quotations/${id}/amend`)}>修改报价</Button> : null;
}
