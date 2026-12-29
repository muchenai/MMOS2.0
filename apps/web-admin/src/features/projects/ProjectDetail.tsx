import { useProjectBackTarget } from "../../shared/navigation/pilotNavigation";
import { usePersistedEntityState } from "../../shared/navigation/usePersistedState";
import { DetailPageHeader } from "@mmos/ui";
import { lazy, Suspense, useCallback, useRef, useState } from "react";
import { Alert, App, Button, Modal, Space, Spin } from "antd";
import { EditOutlined } from "@ant-design/icons";
import { PageState } from "@mmos/ui";
import { api, ApiError, type Capabilities, type Schema } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ProjectAction, ProjectEdit } from "./ProjectForms";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { startupApi } from "./startupApi";
import { type ProjectStageKey } from "./projectStages";
import { ProjectDetailMoreActions } from "./ProjectDetailMoreActions";
import { ProjectAcceptanceFinance } from "./ProjectAcceptanceFinance";
import { AcceptanceV2Editor } from "../settlement/AcceptanceV2";
import type { Acceptance } from "../settlement/api";
import { ProjectDetailOverview } from "./detail/ProjectDetailOverview";
import { ProjectCompactStages } from "./detail/ProjectCompactStages";
import { projectRisk } from "./detail/projectDetailGroups";
import "./detail/project-detail.css";

const ProjectPricingSettings = lazy(() => import("../operations/ProjectPricingSettings").then(m => ({ default: m.ProjectPricingSettings })));
const ProjectMetrics = lazy(() => import("./ProjectMetrics").then(m => ({ default: m.ProjectMetrics })));
const ProjectCostProfit = lazy(() => import("./ProjectCostProfit").then(m => ({ default: m.ProjectCostProfit })));
const ProjectDocuments = lazy(() => import("./ProjectDocuments").then(m => ({ default: m.ProjectDocuments })));
const ProjectOutputConfig = lazy(() => import("./ProjectOutputConfig").then(m => ({ default: m.ProjectOutputConfig })));
const ProjectMaintenance = lazy(() => import("./ProjectMaintenance").then(m => ({ default: m.ProjectMaintenance })));
const ProjectHistoryPanel = lazy(() => import("./ProjectHistoryPanel").then(m => ({ default: m.ProjectHistoryPanel })));
const ProjectAcceptances = lazy(() => import("../settlement/ProjectAcceptances").then(m => ({ default: m.ProjectAcceptances })));
const ProjectFinance = lazy(() => import("../settlement/ProjectFinance").then(m => ({ default: m.ProjectFinance })));
const MemberFinancialSummary = lazy(() => import("./detail/MemberFinancialSummary").then(m => ({ default: m.MemberFinancialSummary })));
const ProjectMemberProgress = lazy(() => import("./ProjectMemberProgress").then(m => ({ default: m.ProjectMemberProgress })));

const panelFallback = <div style={{ padding: 24, textAlign: "center" }}><Spin /></div>;

export type ProjectSection = "overview" | "personnel" | "stages" | "acceptances" | "finance" | "history" | "signing" | "startup" | "pricing" | "external-metrics";
import { canUseObjectAction, hasBusinessAccess } from "./permissions";

type ProjectDetailPersistedState = {
  category?: string;
  financeTab?: string;
};

function normalizeProjectDetailState(
  raw: unknown,
  fallback: ProjectDetailPersistedState,
): ProjectDetailPersistedState {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  return {
    category: typeof obj.category === "string" ? obj.category : undefined,
    financeTab: typeof obj.financeTab === "string" ? obj.financeTab : undefined,
  };
}

export function ProjectDetail(props: {
  id: number; manageAll: boolean; navigate: (path: string) => void; section?: ProjectSection; stageKey?: ProjectStageKey; startupKind?: "MANAGEMENT" | "OUTPUT"; capabilities?: Capabilities;
}) {
  return <ProjectDetailContent key={props.id} {...props} />;
}

function StartupGuide({ id, onManage, navigate }: {
  id: number; onManage: () => void; navigate: (path: string) => void;
}) {
  const { data: startup } = useResource(
    useCallback((signal: AbortSignal) => startupApi.detail(id, signal), [id]),
    { refreshOnPermissionsChanged: true },
  );
  if (startup?.project_status !== "WAITING_START") return null;
  const management = startup.can_submit_management && startup.missing_conditions.includes("MANAGEMENT");
  const output = startup.can_view_output && startup.can_manage_output && startup.missing_conditions.includes("OUTPUT");
  if (!management && !output) return null;
  const hasDocument = (startup.management_document_url || startup.links.MANAGEMENT?.url)?.trim();
  return <div className="pd-startup-guide">
    <Alert
      type="warning"
      showIcon
      title={management ? "当前项目处于待启动状态，还需确认管理文档" : "待启动，还需配置产出表"}
      description={management && (hasDocument
        ? "已填写管理文档链接，请前往「文档与附件 → 维护文档」勾选确认并保存；启动条件全部满足后项目将自动启动。"
        : "请前往「文档与附件 → 维护文档」填写并提交管理文档链接；启动条件全部满足后项目将自动启动。")}
      action={
        <Button type="primary" size="small" onClick={management ? onManage : () => navigate(`/projects/${id}/startup/OUTPUT`)}>
          {management ? "去维护文档" : "去配置产出表"}
        </Button>
      }
    />
  </div>;
}

function ProjectDetailContent({ id, manageAll, navigate, section = "overview", stageKey, startupKind, capabilities }: {
  id: number; manageAll: boolean; navigate: (path: string) => void; section?: ProjectSection; stageKey?: ProjectStageKey; startupKind?: "MANAGEMENT" | "OUTPUT"; capabilities?: Capabilities;
}) {
  const { message } = App.useApp();
  const state = useResource(useCallback((signal: AbortSignal) => api.project(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const backTarget = useProjectBackTarget(id);
  const [detailState, setDetailState] = usePersistedEntityState<ProjectDetailPersistedState>(
    "detail.project",
    id,
    { category: undefined, financeTab: undefined },
    { normalize: normalizeProjectDetailState },
  );
  const [sectionCategoryOverride, setSectionCategoryOverride] = useState<{ section: ProjectSection; title: string }>();
  const [mode, setMode] = useState<"edit" | "reassign" | null>(null);
  const managementOpenCounter = useRef(0);
  const [managementOpenIntent, setManagementOpenIntent] = useState<{ projectId: number; seq: number } | null>(null);
  const [authority, setAuthority] = useState(capabilities);
  const startupIntentKey = `${id}:${section}:${stageKey || ""}:${startupKind || ""}`;
  const [startupIntent, setStartupIntent] = useState({ key: startupIntentKey, consumed: false });
  if (startupIntent.key !== startupIntentKey) {
    setStartupIntent({ key: startupIntentKey, consumed: false });
    if (managementOpenIntent) setManagementOpenIntent(null);
  } else if (managementOpenIntent && managementOpenIntent.projectId !== id) {
    setManagementOpenIntent(null);
  }
  const consumeStartupAutoOpen = useCallback(() => {
    setStartupIntent((current) =>
      current.key === startupIntentKey && current.consumed
        ? current
        : { key: startupIntentKey, consumed: true },
    );
  }, [startupIntentKey]);
  const consumeManagementOpen = useCallback((request: { projectId: number; seq: number }) => {
    setManagementOpenIntent((current) =>
      current && current.projectId === request.projectId && current.seq === request.seq
        ? null
        : current,
    );
  }, []);
  const refresh = () => { setMode(null); state.reload(); };
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); refresh(); }
  if (!state.data) {
    if (section === "pricing" && state.error instanceof ApiError && [403, 404].includes(state.error.status) && capabilities && (hasBusinessAccess(capabilities, "annotation.view_operating_reports") || hasBusinessAccess(capabilities, "annotation.view_operating_finance")))
      return <Suspense fallback={panelFallback}><ProjectPricingSettings projectId={id} standalone navigate={navigate} canViewQuote={hasBusinessAccess(capabilities, "annotation.view_quotation")} /></Suspense>;
    return <ResourceState error={state.error} reload={refresh} />;
  }
  const project = state.data;
  const memberActions = project.member_actions ?? [];
  const memberAcceptance = memberActions.includes("acceptance");
  const memberRead = memberActions.includes("project_read");
  const base = `/projects/${id}`;
  const can = (code: string) => Boolean(capabilities && hasBusinessAccess(capabilities, code));
  const currentRead = (granted: boolean, code: string) => granted && (!capabilities || can(code));
  const legacy = capabilities?.permissions_mode !== "GRANULAR";
  const canEditBasics = project.editable_fields ? project.editable_fields.length > 0 : canUseObjectAction(capabilities, "annotation.edit_project_basics", legacy ? project.can_edit : project.can_edit_basics);
  const canEditProgress = project.editable_fields ? project.editable_fields.includes("remarks") : canUseObjectAction(capabilities, "annotation.update_project_progress", legacy ? project.can_edit : project.can_update_progress);
  const modeAllowed = mode === "edit" ? canEditBasics : mode === "reassign" ? project.can_reassign : true;
  if (mode && !modeAllowed) setMode(null);
  const canViewAcceptance = currentRead(project.can_view_acceptance, "annotation.view_acceptance");
  const pendingPrice = project.pending_deferred_price && ["WAITING_START", "OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED"].includes(project.status);
  const canCreateAcceptance = !pendingPrice && project.can_create_acceptance && (memberAcceptance || !capabilities || can("annotation.create_acceptance"));
  const acceptanceSaved = (batch?: Acceptance) => {
    void message?.success(batch?.status === "SUBMITTED" ? "验收已提交" : "验收草稿已保存");
    refresh();
  };
  const financePermissions = {
    can_view_settlement_summary: project.can_view_settlement_summary,
    can_view_settlement_invoice: project.can_view_settlement_invoice,
    can_view_settlement_receipt: project.can_view_settlement_receipt,
    can_view_settlement_receivable: project.can_view_settlement_receivable,
  };
  const canViewFinance = Object.values(financePermissions).some(Boolean);
  const lifecycleCodes: Record<Schema["DeliveryAction"]["action"], string> = { PAUSE: "annotation.pause_project_execution", RESUME: "annotation.resume_project_execution", CONFIRM_OPERATING: "annotation.edit_project_basics" };
  const lifecycleActions = (project.lifecycle_actions ?? []).filter((action): action is Schema["DeliveryAction"]["action"] => (!capabilities || capabilities.permissions_mode === "LEGACY" || Boolean(lifecycleCodes[action as Schema["DeliveryAction"]["action"]] && can(lifecycleCodes[action as Schema["DeliveryAction"]["action"]]!))));
  const fromExternalPeople = section === "external-metrics";
  const activeSection = section === "personnel" || section === "signing" || section === "startup" || section === "pricing" || fromExternalPeople ? "overview" : section === "stages" ? (stageKey === "acceptance" ? "acceptances" : stageKey === "settlement" ? "finance" : stageKey === "initiation" ? "history" : "overview") : section;
  const sectionCategory = section === "personnel" ? "项目人员" : section === "pricing" ? "规则与经营" : section === "startup" ? "文档与附件" : section === "signing" ? "客户标识与签单" : fromExternalPeople ? "产量" : undefined;
  const activeCategory = sectionCategory
    ? (sectionCategoryOverride?.section === section ? sectionCategoryOverride.title : sectionCategory)
    : detailState.category;
  const handleCategoryChange = (title: string) => {
    if (title !== "文档与附件") setManagementOpenIntent(null);
    if (sectionCategory) setSectionCategoryOverride({ section, title });
    setDetailState((prev) => ({ ...prev, category: title }));
  };
  const openManagementDocuments = () => {
    if (activeSection !== "overview") {
      setManagementOpenIntent(null);
      navigate(`/projects/${id}/startup/MANAGEMENT`);
      return;
    }
    handleCategoryChange("文档与附件");
    managementOpenCounter.current += 1;
    setManagementOpenIntent({ projectId: id, seq: managementOpenCounter.current });
  };
  const activeManagementOpenIntent =
    project.status === "WAITING_START" &&
    !project.member_only_read &&
    activeSection === "overview" &&
    activeCategory === "文档与附件" &&
    managementOpenIntent?.projectId === id
      ? managementOpenIntent
      : null;
  const categoryContent = {
    "验收与回款": memberRead
      ? <MemberFinancialSummary key={id} projectId={id} actions={memberActions} />
      : <ProjectAcceptanceFinance project={project} capabilities={capabilities} canViewAcceptance={canViewAcceptance} canCreateAcceptance={canCreateAcceptance} navigate={navigate} onChanged={refresh} onDenied={state.deny} />,
    "成本与利润": <ProjectCostProfit projectId={id} navigate={navigate} />,
    "规则与经营": <ProjectPricingSettings projectId={id} navigate={navigate} canViewQuote={can("annotation.view_quotation")} allowManage={!capabilities || capabilities.operations?.["annotation.manage_operating_sources"] === true || capabilities.operations?.["annotation.manage_operating_external_rates"] === true} />,
    "产量": memberRead && !project.can_view_full_output
      ? (memberActions.includes("output_read") && <ProjectMemberProgress projectId={id} section="output" />)
      : <ProjectMetrics view="output" projectId={id} navigate={navigate} active={activeCategory === "产量"} initialScope={fromExternalPeople ? "external" : "all"} />,
    "出勤": <ProjectMetrics view="attendance" projectId={id} navigate={navigate} initialScope={fromExternalPeople ? "external" : "all"} />,
    "文档与附件": project.member_only_read ? (memberActions.includes("output_config") &&
      <ProjectOutputConfig key={id} projectId={id} projectCode={project.project_code} projectName={project.project_name} onSaved={refresh} onDenied={state.deny} />)
      : <ProjectDocuments key={startupIntentKey} projectId={id} projectCode={project.project_code} projectName={project.project_name} focusKind={startupIntent.key !== startupIntentKey || !startupIntent.consumed ? startupKind : undefined} openManagementRequest={activeManagementOpenIntent} onAutoOpenConsumed={consumeStartupAutoOpen} onManagementOpenConsumed={consumeManagementOpen} onChanged={refresh} onDenied={state.deny} />,
  };
  const content = activeSection === "overview" ? <ProjectDetailOverview key={id} categoryContent={categoryContent} project={project} initialCategory={activeCategory} onCategoryChange={handleCategoryChange} capabilities={capabilities} navigate={navigate} onDenied={state.deny} onChanged={refresh} manageAll={manageAll} />
    : activeSection === "acceptances" ? canViewAcceptance || canCreateAcceptance || memberActions.includes("acceptance_read") ? <ProjectAcceptances capabilities={capabilities} canView={canViewAcceptance} canCreate={canCreateAcceptance} projectId={id} workflowVersion={project.commercial_workflow_version} projectSource={project} navigate={navigate} onChanged={refresh} onDenied={state.deny} /> : <PageState state="forbidden" />
    : activeSection === "finance" && memberRead && !canViewFinance ? <MemberFinancialSummary key={id} projectId={id} actions={memberActions} />
    : activeSection === "finance" ? canViewFinance ? <ProjectFinance navigate={navigate} projectId={id} projectType={project.project_type} capabilities={capabilities} permissions={financePermissions} canViewQuotation={Boolean(project.quotation_summary) && (!capabilities || legacy || can("annotation.view_quotation"))} canManage={can("annotation.create_settlement_invoice")} canRecord={can("annotation.create_settlement_receipt")} canAllocate={can("annotation.allocate_settlement_receipt")} initialTab={detailState.financeTab} onTabChange={(key) => setDetailState((prev) => ({ ...prev, financeTab: key }))} onChanged={refresh} onDenied={state.deny} /> : <PageState state="forbidden" />
    : project.can_view_history ? <><ProjectHistoryPanel projectId={id} onDenied={state.deny} />{project.flow_revision >= 7 && <ProjectMaintenance projectId={id} projectVersion={project.version} onChanged={refresh} onDenied={state.deny} />}</> : <PageState state="forbidden" />;
  return <div className="project-detail-page pd-screen">
    <section className="pd-hero" aria-label="项目摘要">
      <DetailPageHeader
        title={project.project_name}
        status={<><EnumTag domain="project" value={project.status} /><EnumTag domain="projectType" value={project.project_type} /></>}
        back={fromExternalPeople
          ? { label: "返回外部人员库", onClick: () => navigate("/external-people") }
          : {
              label: activeSection === "overview" ? backTarget.label : "返回项目详情",
              onClick: () => navigate(activeSection === "overview" ? backTarget.path : base),
            }}
        actions={
        <Space wrap className="pd-screen-actions">
          {canEditBasics && <Button icon={<EditOutlined aria-hidden />} onClick={() => setMode("edit")}>{project.editable_fields ? "编辑项目资料" : legacy ? "编辑资料" : "编辑基础信息"}</Button>}
          {pendingPrice && <span>待补报价</span>}
          {(["WAITING_QUOTE", "QUOTING"].includes(project.status) || (pendingPrice && can("annotation.view_quotation"))) && (!memberRead || can("annotation.view_quotation")) && <Button type={can("annotation.change_quotation") && !canCreateAcceptance ? "primary" : "default"} onClick={() => navigate(`/quotations/${id}`)}>{can("annotation.change_quotation") ? pendingPrice ? "补报价" : "提交项目报价" : "查看项目报价"}</Button>}
          {canCreateAcceptance && <AcceptanceV2Editor key={`acceptance:${id}`} allowed={canCreateAcceptance} canSubmit={memberAcceptance || !capabilities || legacy || can("annotation.submit_acceptance")} canViewSummary={canUseObjectAction(capabilities, "annotation.view_settlement_summary", project.can_view_settlement_summary === true)} triggerLabel="发起验收" triggerType="primary" projectId={id} projectSource={project} onChanged={acceptanceSaved} onDenied={state.deny} />}
          <ProjectDetailMoreActions key={`${id}:${project.version}`} id={id} version={project.version} flowRevision={project.flow_revision}
            canCreateChild={can("annotation.create_subproject") && ((capabilities?.flow_revision ?? 1) >= 7 || capabilities?.operations?.["annotation.assign_application_pm"] === true) && project.project_type === "ORDINARY" && !project.parent && project.status !== "VOIDED"}
            canAmend={Boolean(project.quotation_summary?.quote_id && !project.quotation_summary.has_newer_quote && !["CLOSED", "VOIDED", "CANCELLED", "ENDED"].includes(project.status) && can("annotation.view_quotation") && (can("annotation.apply_quotation_amendment") || can("annotation.request_quotation_amendment")))}
            canViewHistory={project.can_view_history} canReassign={project.can_reassign}
            lifecycleActions={["OPERATING", "PAUSED"].includes(project.status) ? lifecycleActions.filter(action => action === "PAUSE" || action === "RESUME") : []}
            navigate={navigate} onMode={setMode} onChanged={refresh} onDenied={state.deny} />
        </Space>
      } />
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
      {project.status === "WAITING_START" && project.flow_revision === 7 && !project.member_only_read &&
        !(activeSection === "overview" && activeCategory === "文档与附件") && (
        <StartupGuide id={id} onManage={openManagementDocuments} navigate={navigate} />
      )}
    </section>
    <div className={`pd-page-content${activeSection !== "overview" ? " pd-page-content--nested" : ""}`}>
      <Suspense fallback={panelFallback}>{content}</Suspense>
    </div>
    <Modal title={mode === "edit" ? "编辑项目资料" : "改派 PM"} open={Boolean(mode)} footer={null} onCancel={() => setMode(null)} destroyOnHidden width={mode === "edit" ? 880 : 640}>
      {mode === "edit" ? <ProjectEdit project={project} allowProgress={canEditProgress} onSaved={refresh} onDenied={state.deny} onCancel={() => setMode(null)} /> : mode && <ProjectAction project={project} onSaved={refresh} onDenied={state.deny} onCancel={() => setMode(null)} />}
    </Modal>
  </div>;
}
