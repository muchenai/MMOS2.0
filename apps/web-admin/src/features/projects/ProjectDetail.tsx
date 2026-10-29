import { useCallback, useState } from "react";
import { App, Button, Modal, Space, Tooltip } from "antd";
import { LeftOutlined, EditOutlined } from "@ant-design/icons";
import { PageState } from "@mmos/ui";
import { api, ApiError, type Capabilities, type Schema } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ProjectAction, ProjectEdit } from "./ProjectForms";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { type ProjectStageKey } from "./projectStages";
import { ProjectDetailMoreActions } from "./ProjectDetailMoreActions";
import { ProjectLifecycle } from "./ProjectLifecycle";
import { ProjectPricingSettings } from "../operations/ProjectPricingSettings";
import { ProjectMetrics } from "./ProjectMetrics";
import { ProjectCostProfit } from "./ProjectCostProfit";
import { ProjectDocuments } from "./ProjectDocuments";
import { ProjectMaintenance } from "./ProjectMaintenance";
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

export type ProjectSection = "overview" | "stages" | "acceptances" | "finance" | "history" | "signing" | "startup" | "pricing";
import { canUseObjectAction, hasBusinessAccess } from "./permissions";

export function ProjectDetail({ id, manageAll, navigate, section = "overview", stageKey, startupKind, capabilities }: {
  id: number; manageAll: boolean; navigate: (path: string) => void; section?: ProjectSection; stageKey?: ProjectStageKey; startupKind?: "MANAGEMENT" | "OUTPUT"; capabilities?: Capabilities;
}) {
  const { message } = App.useApp();
  const state = useResource(useCallback((signal: AbortSignal) => api.project(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const [category, setCategory] = useState<{ projectId: number; title: string }>();
  const [financeTab, setFinanceTab] = useState<{ projectId: number; key: string }>();
  const [mode, setMode] = useState<"edit" | "reassign" | "void" | null>(null);
  const [authority, setAuthority] = useState(capabilities);
  const startupIntentKey = `${id}:${section}:${stageKey || ""}:${startupKind || ""}`;
  const [startupIntent, setStartupIntent] = useState({ key: startupIntentKey, consumed: false });
  if (startupIntent.key !== startupIntentKey) setStartupIntent({ key: startupIntentKey, consumed: false });
  const refresh = () => { setMode(null); state.reload(); };
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); refresh(); }
  if (!state.data) {
    if (section === "pricing" && state.error instanceof ApiError && [403, 404].includes(state.error.status) && capabilities && (hasBusinessAccess(capabilities, "annotation.view_operating_reports") || hasBusinessAccess(capabilities, "annotation.view_operating_finance")))
      return <ProjectPricingSettings projectId={id} standalone navigate={navigate} canViewQuote={hasBusinessAccess(capabilities, "annotation.view_quotation")} allowManage={capabilities.operations?.["annotation.manage_operating_sources"] === true} />;
    return <ResourceState error={state.error} reload={refresh} />;
  }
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
  const lifecycleCodes: Record<Schema["DeliveryAction"]["action"], string> = { ESTABLISH: "annotation.establish_project", START: "annotation.start_project_execution", FINAL_REVIEW: "annotation.request_final_acceptance", REOPEN: "annotation.reopen_project_execution", SETTLE: "annotation.start_project_settlement", CLOSE: "annotation.close_project", PAUSE: "annotation.pause_project_execution", RESUME: "annotation.resume_project_execution", UPDATE_PLAN: "annotation.update_project_execution_plan", STAGE_DELIVER: "annotation.edit_project_basics", FINAL_DELIVER: "annotation.edit_project_basics", CONFIRM_OPERATING: "annotation.edit_project_basics" };
  const lifecycleActions = (project.lifecycle_actions ?? []).filter((action): action is Schema["DeliveryAction"]["action"] => (!capabilities || capabilities.permissions_mode === "LEGACY" || Boolean(lifecycleCodes[action as Schema["DeliveryAction"]["action"]] && can(lifecycleCodes[action as Schema["DeliveryAction"]["action"]]!))));
  const canUseLifecycle = lifecycleActions.length > 0;
  const activeSection = section === "signing" || section === "startup" || section === "pricing" ? "overview" : section === "stages" ? (stageKey === "acceptance" ? "acceptances" : stageKey === "settlement" ? "finance" : stageKey === "initiation" ? "history" : "overview") : section;
  const categoryContent = {
    "成本与利润": <ProjectCostProfit projectId={id} navigate={navigate} />,
    "规则与经营": <ProjectPricingSettings projectId={id} navigate={navigate} canViewQuote={can("annotation.view_quotation")} allowManage={!capabilities || capabilities.operations?.["annotation.manage_operating_sources"] === true} />,
    "产量与出勤": <ProjectMetrics projectId={id} navigate={navigate} active={category?.projectId === id && category.title === "产量与出勤"} onDocuments={() => setCategory({ projectId: id, title: "文档与附件" })} />,
    "文档与附件": <ProjectDocuments key={startupIntentKey} projectId={id} focusKind={startupIntent.key !== startupIntentKey || !startupIntent.consumed ? startupKind : undefined} onAutoOpenConsumed={() => setStartupIntent({ key: startupIntentKey, consumed: true })} onChanged={refresh} onDenied={state.deny} />,
    "生命周期与风险": <>
      {project.flow_revision >= 7 && project.can_view_history && <ProjectMaintenance projectId={id} projectVersion={project.version} onChanged={refresh} onDenied={state.deny} />}
      {canUseLifecycle && (project.flow_revision >= 7 || project.commercial_workflow_version === 1 || !legacy || !["OPERATING", "PAUSED"].includes(project.status)) && <div className="pd-lifecycle"><ProjectLifecycle key={project.version} projectId={id} projectVersion={project.version} flowRevision={project.flow_revision} executionPlan={project.execution_plan} actions={lifecycleActions.filter(action => action !== "PAUSE" && action !== "RESUME")} onChanged={refresh} onDenied={state.deny} /></div>}
    </>,
  };
  const content = activeSection === "overview" ? <ProjectDetailOverview key={id} categoryContent={categoryContent} project={project} initialCategory={category?.projectId === id ? category.title : section === "pricing" ? "规则与经营" : section === "startup" ? "文档与附件" : section === "signing" ? "客户标识与签单" : undefined} onCategoryChange={title => setCategory({ projectId: id, title })} capabilities={capabilities} navigate={navigate} onDenied={state.deny} onChanged={refresh} manageAll={manageAll} />
    : activeSection === "acceptances" ? canViewAcceptance || canCreateAcceptance ? <ProjectAcceptances capabilities={capabilities} canView={canViewAcceptance} canCreate={canCreateAcceptance} projectId={id} workflowVersion={project.commercial_workflow_version} projectSource={project} navigate={navigate} onChanged={refresh} onDenied={state.deny} /> : <PageState state="forbidden" />
    : activeSection === "finance" ? canViewFinance ? <ProjectFinance navigate={navigate} projectId={id} projectType={project.project_type} capabilities={capabilities} permissions={financePermissions} canViewQuotation={Boolean(project.quotation_summary) && (!capabilities || legacy || can("annotation.view_quotation"))} canManage={can("annotation.create_settlement_invoice")} canRecord={can("annotation.create_settlement_receipt")} canAllocate={can("annotation.allocate_settlement_receipt")} initialTab={financeTab?.projectId === id ? financeTab.key : undefined} onTabChange={key => setFinanceTab({ projectId: id, key })} onChanged={refresh} onDenied={state.deny} /> : <PageState state="forbidden" />
    : project.can_view_history ? <ProjectHistoryPanel projectId={id} onDenied={state.deny} /> : <PageState state="forbidden" />;
  return <div className="project-detail-page pd-screen">
    <section className="pd-hero" aria-label="项目摘要">
      <header className="pd-screen-bar">
        <div className="pd-screen-main">
          <Tooltip title={activeSection === "overview" ? "返回项目列表" : "返回项目详情"}>
            <Button className="pd-back" type="text" aria-label={activeSection === "overview" ? "返回项目列表" : "返回项目详情"} icon={<LeftOutlined aria-hidden />} onClick={() => navigate(activeSection === "overview" ? "/projects" : base)} />
          </Tooltip>
          <div className="pd-title-identity"><h1 id="page-title" tabIndex={-1}>{project.project_name}</h1><EnumTag domain="project" value={project.status} /></div>
        </div>
        <Space wrap className="pd-screen-actions">
          {canEditBasics && <Button icon={<EditOutlined aria-hidden />} onClick={() => setMode("edit")}>{legacy ? "编辑资料" : "编辑基础信息"}</Button>}
          {["WAITING_QUOTE", "QUOTING"].includes(project.status) && <Button type={can("annotation.change_quotation") && !canCreateAcceptance ? "primary" : "default"} onClick={() => navigate(`/quotations/${id}`)}>{can("annotation.change_quotation") ? "提交项目报价" : "查看项目报价"}</Button>}
          {canCreateAcceptance && (project.commercial_workflow_version === 2
            ? <AcceptanceV2Editor key={`acceptance:${id}`} allowed={canCreateAcceptance} canSubmit={!capabilities || legacy || can("annotation.submit_acceptance")} triggerLabel="发起验收" triggerType="primary" projectId={id} projectSource={project} onChanged={acceptanceSaved} onDenied={state.deny} />
            : <AcceptanceEditor key={`acceptance:${id}`} allowed={canCreateAcceptance} triggerLabel="发起验收" triggerType="primary" projectId={id} projectSource={project} onChanged={acceptanceSaved} onDenied={state.deny} />)}
          <ProjectDetailMoreActions key={`${id}:${project.version}`} id={id} version={project.version} flowRevision={project.flow_revision}
            canCreateChild={can("annotation.create_subproject") && ((capabilities?.flow_revision ?? 1) >= 7 || capabilities?.operations?.["annotation.assign_application_pm"] === true) && project.project_type === "ORDINARY" && !project.parent && project.status !== "VOIDED"}
            canAmend={Boolean(project.quotation_summary?.quote_id && !project.quotation_summary.has_newer_quote && !["CLOSED", "VOIDED", "CANCELLED", "ENDED"].includes(project.status) && can("annotation.view_quotation") && (can("annotation.apply_quotation_amendment") || can("annotation.request_quotation_amendment")))}
            canViewHistory={project.can_view_history} canReassign={project.can_reassign} canVoid={project.can_void}
            lifecycleActions={["OPERATING", "PAUSED"].includes(project.status) ? lifecycleActions.filter(action => action === "PAUSE" || action === "RESUME") : []}
            navigate={navigate} onMode={setMode} onChanged={refresh} onDenied={state.deny} />
        </Space>
      </header>
      <div className="pd-hero-identity">
        <div className="pd-title-row">
          <dl className="pd-summary-meta">
            <div><dt>项目编号</dt><dd><CodeValue value={project.project_code} /></dd></div>
            <div><dt>客户</dt><dd>{project.customer_name}</dd></div>
            <div><dt>PM</dt><dd>{project.pm_name || "未填写"}</dd></div>
            <div><dt>开始日期</dt><dd>{project.started_on || "未填写"}</dd></div>
            <div><dt>风险</dt><dd>{projectRisk(project.risk_level)}</dd></div>
          </dl>
          {activeSection === "overview" && <ProjectCompactStages project={project} navigate={navigate} onDenied={state.deny} />}
        </div>
      </div>
    </section>
    <div className={`pd-page-content${activeSection !== "overview" ? " pd-page-content--nested" : ""}`}>
      {content}
    </div>
    <Modal title={mode === "edit" ? "编辑项目资料" : mode === "reassign" ? "改派 PM" : "作废项目"} open={Boolean(mode)} footer={null} onCancel={() => setMode(null)} destroyOnHidden width={mode === "edit" ? 880 : 640}>
      {mode === "edit" ? <ProjectEdit project={project} allowProgress={canEditProgress} onSaved={refresh} onDenied={state.deny} onCancel={() => setMode(null)} /> : mode && <ProjectAction project={project} action={mode} onSaved={refresh} onDenied={state.deny} onCancel={() => setMode(null)} />}
    </Modal>
  </div>;
}
