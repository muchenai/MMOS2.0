import { ProjectFinancialRead } from "../../shared/finance/ProjectFinancialRead";
import { financeAllowed } from "../../shared/finance/fieldAccess";
import { lazy, Suspense } from "react";
import { ObjectDetailPage, PageState } from "@mmos/ui";
import { Alert, Button, Space } from "antd";
import type { Capabilities } from "./api";
import { financeReturnPathname, financeReturnTo } from "../../shared/navigation/financeNavigation";
import { canViewCustomerSummary, canViewRequirements, hasBusinessAccess } from "./permissions";
import { projectStages } from "./projectStages";
import { RequirementsListLoading } from "./RequirementListLoading";
import { requirementSection } from "./requirementSections";
import { canonicalApprovalPath, HR_APPROVAL_ROOT, isApprovalCategoryPath, LEGACY_ONBOARDING_APPROVAL, type ApprovalDirectory } from '../hr/approvalSections';
import { canReadApprovals, canReadChanges, canReadPersonDetail } from '../hr/permissions';

const BillingRequestRecordPage = lazy(() => import("../settlement/BillingRequests").then(module => ({ default: module.BillingRequestRecordPage })));
const InvoiceRecordPage = lazy(() => import("../settlement/FinancialRecordPage").then(module => ({ default: module.InvoiceRecordPage })));
const ReceiptRecordPage = lazy(() => import("../settlement/FinancialRecordPage").then(module => ({ default: module.ReceiptRecordPage })));
const ProjectList = lazy(() => import("./ProjectList").then((module) => ({ default: module.ProjectList })));
const ProjectDetail = lazy(() => import("./ProjectDetail").then((module) => ({ default: module.ProjectDetail })));
const ProjectPricingSettings = lazy(() => import("../operations/ProjectPricingSettings").then(module => ({ default: module.ProjectPricingSettings })));
const MasterDataPage = lazy(() => import("./MasterDataPage").then((module) => ({ default: module.MasterDataPage })));
const CustomerDetail = lazy(() => import("./CustomerDetail").then(module => ({ default: module.CustomerDetail })));
const CustomerSummaryPage = lazy(() => import("./CustomerSummaryPage").then(module => ({ default: module.CustomerSummaryPage })));
const PersonDetailPage = lazy(() => import('../hr/PersonDetailPage').then(module => ({ default: module.PersonDetailPage })));
const LocalOnboardingPage = lazy(() => import('../hr/LocalOnboardingPage').then(module => ({ default: module.LocalOnboardingPage })));
const OfferMaterialsPage = lazy(() => import('../hr/OfferMaterialsPage').then(module => ({ default: module.OfferMaterialsPage })));
const FormalCandidatesPage = lazy(() => import("../hr/FormalCandidatesPage").then(module => ({ default: module.FormalCandidatesPage })));
const CandidateDetailPage = lazy(() => import("../hr/CandidateDetailPage").then(module => ({ default: module.CandidateDetailPage })));
const ExternalPeoplePage = lazy(() => import('../external-people/ExternalPeople').then(module => ({ default: module.ExternalPeoplePage })));
const ExternalPersonDetail = lazy(() => import('../external-people/ExternalPeople').then(module => ({ default: module.ExternalPersonDetail })));
const ApprovalSectionPage = lazy(() => import('../hr/ApprovalSectionPage').then(module => ({ default: module.ApprovalSectionPage })));
const LegacyOnboardingApproval = lazy(() => import('../hr/ApprovalSectionPage').then(module => ({ default: module.LegacyOnboardingApproval })));
const ApprovalDetailPage = lazy(() => import('../hr/ApprovalDetailPage').then(module => ({ default: module.ApprovalDetailPage })));
const PersonnelChangesPage = lazy(() => import('../hr/PersonnelChangesPage').then(module => ({ default: module.PersonnelChangesPage })));
const PersonnelChangeDetailPage = lazy(() => import('../hr/PersonnelChangeDetailPage').then(module => ({ default: module.PersonnelChangeDetailPage })));
const RequirementCreate = lazy(() => import("../../pages/requirement-create"));
const RequirementDetail = lazy(() => import("./RequirementsPage").then((module) => ({ default: module.RequirementDetail })));
const RequirementsList = lazy(() => import("./RequirementsList").then((module) => ({ default: module.RequirementsList })));
const ApplicationDetail = lazy(() => import("./ApplicationDetail").then((module) => ({ default: module.ApplicationDetail })));
const SubprojectCreate = lazy(() => import("./SubprojectApplication").then(module => ({ default: module.SubprojectCreate })));
const ApplicationList = lazy(() => import("./ApplicationList").then((module) => ({ default: module.ApplicationList })));
const UnifiedApplication = lazy(() => import("./UnifiedApplication").then(module => ({ default: module.UnifiedApplication })));
const TrialDetail = lazy(() => import("./TrialsPage").then((module) => ({ default: module.TrialDetail })));
const TrialsList = lazy(() => import("./TrialsPage").then((module) => ({ default: module.TrialsList })));
const BillingApplicationDetail = lazy(() => import("../settlement/BillingApplications").then(module => ({ default: module.BillingApplicationDetail })));
const BillingArrangementPage = lazy(() => import("../settlement/BillingApplications").then(module => ({ default: module.BillingArrangementPage })));
const AcceptanceGroupDetail = lazy(() => import("../settlement/AcceptanceGroupDetail").then(module => ({ default: module.AcceptanceGroupDetail })));
const AcceptancePage = lazy(() => import("../settlement/AcceptancePage").then((module) => ({ default: module.AcceptancePage })));
const InvoiceLedger = lazy(() => import("../settlement/FinanceLedgers").then((module) => ({ default: module.InvoiceLedger })));
const ReceiptLedger = lazy(() => import("../settlement/FinanceLedgers").then((module) => ({ default: module.ReceiptLedger })));
const OrganizationPage = lazy(() => import("./OrganizationPage").then((module) => ({ default: module.OrganizationPage })));

type BusinessPagesProps = {
  path: string;
  capabilities: Capabilities;
  navigate: (path: string, options?: { replace?: boolean }) => void;
  userId: number;
  approvalDirectory?: ApprovalDirectory;
};

export default function BusinessPages(props: BusinessPagesProps) {
  const section = requirementSection(props.path);
  return <Suspense fallback={section
    ? <RequirementsListLoading readOnly={!hasBusinessAccess(props.capabilities, "annotation.view_all_requirements")} fixedStatus={section.status} />
    : <PageState state="loading" />}>
    <BusinessRoute {...props} />
  </Suspense>;
}

function BusinessRoute({
  path,
  capabilities,
  navigate,
  userId,
  approvalDirectory,
}: BusinessPagesProps) {
  const finance = financeAllowed(capabilities);
  const can = (code: string) => hasBusinessAccess(capabilities, code);
  if (can("annotation.view_project") && can("annotation.view_external_people")) {
    if (path === "/external-people") return <ExternalPeoplePage navigate={navigate} />;
    const externalPerson = /^\/external-people\/(\d+)$/.exec(path);
    if (externalPerson) return <ExternalPersonDetail key={path} id={Number(externalPerson[1])} navigate={navigate} manageEnabled={["verify_external_person", "merge_external_people", "split_external_person"].some(code => can("annotation." + code))} />;
  }
  const onboarding = /^\/hr\/onboarding(?:\/(\d+))?$/.exec(path);
  if (onboarding && can("hr.view_onboarding_cases")) {
    return <LocalOnboardingPage key="hr-onboarding" initialId={onboarding[1] ? Number(onboarding[1]) : undefined}
      navigate={navigate}
      canDispatchContracts={can("hr.dispatch_contracts")}
      onCloseInitial={() => navigate("/hr/onboarding")} />;
  }
  if (path === "/hr/onboarding-materials") {
    const canIssue = can("hr.issue_onboarding_material_links");
    const canReview = can("hr.review_onboarding_materials");
    if (canIssue || canReview) return <OfferMaterialsPage canIssue={canIssue} canReview={canReview} />;
  }
  const candidateDetail = /^\/hr\/candidates\/(\d+)$/.exec(path);
  if (candidateDetail && can("hr.view_onboarding_candidates") && can("hr.view_formal_candidate_register")) {
    return <CandidateDetailPage key={path} id={Number(candidateDetail[1])} navigate={navigate} />;
  }
  if (path === "/hr/candidates" && can("hr.view_onboarding_candidates")) {
    return <FormalCandidatesPage syncPermissions={{
      view: can("integration.view_candidate_sync"),
      sync: can("integration.sync_candidates"),
      supplement: can("integration.supplement_candidates"),
    }} navigate={navigate} />;
  }
  if (path === "/people" && can("hr.view_people"))
    return <MasterDataPage key="people" kind="people" capabilities={capabilities} navigate={navigate} manageAssignments={capabilities.manage_assignments} manageDirectorySync={can('integration.view_sync')} />;
  const person = /^\/people\/(\d+)$/.exec(path);
  if (person && canReadPersonDetail(capabilities)) return <PersonDetailPage key={path} id={Number(person[1])} capabilities={capabilities} navigate={navigate} />;
  if (canReadApprovals(capabilities)) {
    const sectionPath = canonicalApprovalPath(path);
    if (sectionPath === HR_APPROVAL_ROOT || isApprovalCategoryPath(sectionPath)) {
      if (!approvalDirectory) return <PageState state="loading" />;
      return <ApprovalSectionPage key={sectionPath} path={sectionPath} directory={approvalDirectory} navigate={navigate} />;
    }
    if (sectionPath === LEGACY_ONBOARDING_APPROVAL) return <LegacyOnboardingApproval
      canViewOnboarding={can('hr.view_onboarding_cases')} navigate={navigate} />;
    const approval = /^\/hr-approvals\/([^/]+)$/.exec(path);
    if (approval) {
      let instanceCode: string;
      try { instanceCode = decodeURIComponent(approval[1]); } catch { return <PageState state="forbidden" />; }
      if (instanceCode === "types") return <PageState state="forbidden" />;
      return <ApprovalDetailPage key={path} instanceCode={instanceCode} capabilities={capabilities} navigate={navigate} />;
    }
  }
  if (canReadChanges(capabilities)) {
    if (path === '/personnel-changes') return capabilities.person_id
      ? <PersonnelChangesPage navigate={navigate} capabilities={capabilities} personId={capabilities.person_id} />
      : <PageState state="forbidden" />;
    const change = /^\/personnel-changes\/(\d+)$/.exec(path);
    if (change) return <PersonnelChangeDetailPage key={path} id={Number(change[1])} capabilities={capabilities} navigate={navigate} />;
  }
  if (path === "/organization" && (can("organization.view_departments") || can("organization.view_positions") || can("organization.view_work_locations"))) return <OrganizationPage capabilities={capabilities} />;
  if ((path === "/finance/customers" || path === "/customers") && finance && (can("annotation.view_customers") || can("annotation.create_customer")))
    return <MasterDataPage key="customers" kind="customers" capabilities={capabilities} navigate={navigate} />;
  if ((path === "/customers" || path === "/finance/customers") && canViewCustomerSummary(capabilities)) return <CustomerSummaryPage />;
  const projectFinanceRecord = /^\/projects\/([1-9]\d*)\/finance\/(invoices|receipts|requests|groups|applications)\/([1-9]\d*)$/.exec(path);
  if (projectFinanceRecord && can("annotation.view_project")) {
    const projectId = Number(projectFinanceRecord[1]);
    const kind = projectFinanceRecord[2];
    const id = Number(projectFinanceRecord[3]);
    if (kind === "applications") return <BillingApplicationDetail key={path} projectId={projectId} id={id} finance navigate={navigate} />;
    if (kind === "invoices") return <InvoiceRecordPage projectId={projectId} id={id} capabilities={capabilities} navigate={navigate} />;
    if (kind === "receipts") return <ReceiptRecordPage projectId={projectId} id={id} capabilities={capabilities} navigate={navigate} />;
    if (kind === "requests") return <ProjectFinancialRead><BillingRequestRecordPage projectId={projectId} id={id} navigate={navigate} /></ProjectFinancialRead>;
    return <ProjectFinancialRead><ObjectDetailPage title="项目合并开票申请" back={{ label: "返回项目财务", onClick: () => navigate(financeReturnTo(`/projects/${projectId}/finance?finance_tab=requests`, [`/projects/${projectId}/finance`])) }}><AcceptanceGroupDetail groupId={id} projectId={projectId} finance /></ObjectDetailPage></ProjectFinancialRead>;
  }
  const customer = /^\/finance\/customers\/(\d+)$/.exec(path);
  if (customer && finance && can("annotation.view_customers")) return <CustomerDetail key={path} id={Number(customer[1])} capabilities={capabilities} navigate={navigate} />;
  const section = requirementSection(path);
  if (section && canViewRequirements(capabilities)
    && (section.status !== "OFFLINE" || can("annotation.view_all_requirements"))
    && (!["CLAIMING", "CLAIMED"].includes(section.status ?? "") || can("annotation.view_all_requirements") || can("annotation.view_application")))
    return (
      <RequirementsList
        key={path}
        navigate={navigate}
        readOnly={!can("annotation.view_all_requirements")}
        canCreate={can("annotation.create_requirement")}
        canClaim={can("annotation.claim_requirement")}
        canPmoInitiate={capabilities.can_pmo_ordinary_initiate}
        fixedStatus={section.status}
        canViewApplications={can("annotation.view_application")}
      />
    );
  const unified = capabilities.unified_initiation_enabled === true;
  const direct = capabilities.operations?.["annotation.assign_application_pm"] === true;
  const childEntry = /^\/applications\/(?:pmo\/)?subprojects\/new(?:\/parent\/(\d+))?$/.exec(path);
  if (unified && can("annotation.view_application") && ((path === "/applications/new" && (direct || can("annotation.claim_requirement"))) || (path === "/projects/new" && direct) || (childEntry && can("annotation.create_subproject"))))
    return <UnifiedApplication key={path} navigate={navigate} pmo={direct} child={!!childEntry} parentId={childEntry?.[1] ? Number(childEntry[1]) : undefined} allowChildren={can("annotation.create_subproject")}
      canSubmitNew={can(direct ? "annotation.direct_create_project" : "annotation.submit_application")} />;
  if (path === "/applications" && can("annotation.view_application"))
    return <ApplicationList navigate={navigate} unified={unified} canClaim={can("annotation.claim_requirement")} canCreateSubproject={can("annotation.create_subproject") && (unified || direct)} canPmoInitiate={unified ? direct : capabilities.can_pmo_ordinary_initiate} />;
  if (!unified && path === "/applications/pmo/subprojects/new" && can("annotation.create_subproject") && ((capabilities.flow_revision ?? 1) >= 7 || capabilities.operations?.["annotation.assign_application_pm"] === true)) return <SubprojectCreate key={path} pmo navigate={navigate} />;
  const childCreation = /^\/applications\/subprojects\/new(?:\/parent\/(\d+))?$/.exec(path);
  if (!unified && childCreation && can("annotation.create_subproject") && ((capabilities.flow_revision ?? 1) >= 7 || capabilities.operations?.["annotation.assign_application_pm"] === true)) return <SubprojectCreate key={path} parentId={childCreation[1] ? Number(childCreation[1]) : undefined} navigate={navigate} />;
  if (path === "/trials" && can("annotation.view_trial"))
    return <TrialsList navigate={navigate} canViewQuotation={capabilities.permissions_mode === "LEGACY" ? capabilities.can_view_projects : can("annotation.view_quotation")} />;
  if (path === "/acceptances" && capabilities.operations?.["annotation.manage_billing_applications"] === true)
    return <AcceptancePage capabilities={capabilities} navigate={navigate} canView={can("annotation.view_acceptance")} canCreate={can("annotation.create_acceptance")} />;
  if (path === "/billing-applications") return capabilities.operations?.["annotation.manage_billing_applications"] === true
    ? <BillingArrangementPage key={`billing-arrangement:${userId}`} navigate={navigate} /> : <PageState state="forbidden" />;
  const billingApplication = /^\/(finance\/)?billing-applications\/([1-9]\d*)$/.exec(path);
  if (billingApplication) {
    const isFinance = Boolean(billingApplication[1]);
    const pmo = capabilities.operations?.["annotation.manage_billing_applications"] === true;
    if (isFinance ? finance && can("annotation.view_settlement_invoice") : pmo)
      return <BillingApplicationDetail key={path} id={Number(billingApplication[2])} finance={isFinance} canManage={isFinance ? can("annotation.create_settlement_invoice") : pmo} navigate={navigate} />;
    return <PageState state="forbidden" />;
  }
  const acceptanceGroup = /^\/(acceptance-groups|finance-groups)\/(\d+)$/.exec(path);
  if (acceptanceGroup && can("annotation.view_project") && can(acceptanceGroup[1] === "finance-groups" ? "annotation.view_settlement_invoice" : "annotation.view_acceptance")) {
    if (acceptanceGroup[1] === "finance-groups") {
      if (!finance) return <PageState state="forbidden" />;
      const source = financeReturnPathname();
      const back = financeReturnTo("/invoices?invoice_tab=matters", source && /^\/projects\/[1-9]\d*\/finance$/.test(source) ? ["/invoices", "/todos", source] : ["/invoices", "/todos"]);
      return <ObjectDetailPage title="合并开票申请" back={{ label: back.startsWith("/todos") ? "返回待开票" : back.startsWith("/projects/") ? "返回项目财务" : "返回开票申请", onClick: () => navigate(back) }}><AcceptanceGroupDetail key={path} groupId={Number(acceptanceGroup[2])} finance /></ObjectDetailPage>;
    }
    return <ObjectDetailPage title="合并验收详情" back={{ label: "返回列表", onClick: () => navigate("/acceptances") }}><AcceptanceGroupDetail key={path} groupId={Number(acceptanceGroup[2])} /></ObjectDetailPage>;
  }
  if (can("annotation.view_project")) {
    // 开票申请记录与验收仍以项目可见为前提。
    const billingRecord = /^\/invoices\/requests\/([1-9]\d*)$/.exec(path);
    if (billingRecord && finance && can("annotation.view_settlement_invoice")) return <BillingRequestRecordPage id={Number(billingRecord[1])} navigate={navigate} />;
    if (path === "/acceptances" && (can("annotation.view_acceptance") || can("annotation.create_acceptance"))) return <AcceptancePage capabilities={capabilities} navigate={navigate} canView={can("annotation.view_acceptance")} canCreate={can("annotation.create_acceptance")} />;
  }
  // 开票、回款台账和详情只看各自的结算权限，不再要求查看项目（2026-12-28 产品口径）。
  const invoiceRecord = /^\/invoices\/([1-9]\d*)$/.exec(path);
  const receiptRecord = /^\/receipts\/([1-9]\d*)$/.exec(path);
  if (invoiceRecord && finance && can("annotation.view_settlement_invoice")) return <InvoiceRecordPage id={Number(invoiceRecord[1])} capabilities={capabilities} navigate={navigate} />;
  if (receiptRecord && finance && can("annotation.view_settlement_receipt")) return <ReceiptRecordPage id={Number(receiptRecord[1])} capabilities={capabilities} navigate={navigate} />;
  if (path === "/invoices" && finance && can("annotation.view_settlement_invoice")) return <InvoiceLedger navigate={navigate} capabilities={capabilities} canManage={can("annotation.create_settlement_invoice")} />;
  if (path === "/receipts" && finance && (can("annotation.view_settlement_receipt") || can("annotation.view_settlement_receivable"))) return <ReceiptLedger navigate={navigate} capabilities={capabilities} canRecord={can("annotation.create_settlement_receipt")} canAllocate={can("annotation.allocate_settlement_receipt")} canViewReceipts={can("annotation.view_settlement_receipt")} canViewReceivables={can("annotation.view_settlement_receivable")} />;
  const trial = /^\/trials\/(\d+)$/.exec(path);
  if (trial && can("annotation.view_trial"))
    return <TrialDetail key={path} id={Number(trial[1])} navigate={navigate} canViewQuotation={capabilities.permissions_mode === "LEGACY" ? capabilities.can_view_projects : can("annotation.view_quotation")} />;
  const application = /^\/applications\/(\d+)$/.exec(path);
  if (application && can("annotation.view_application"))
    return <ApplicationDetail key={path} enableUnified={unified} id={Number(application[1])} navigate={navigate} allowChildren={can("annotation.create_subproject")} />;
  if (path === "/requirements/new" && can("annotation.create_requirement"))
    return <RequirementCreate navigate={navigate} canViewList={canViewRequirements(capabilities)} canViewCreatedRecord={can("annotation.view_all_requirements")} />;
  const requirement = /^\/requirements\/(\d+)$/.exec(path);
  if (requirement && canViewRequirements(capabilities))
    return (
      <RequirementDetail
        key={path}
        id={Number(requirement[1])}
        navigate={navigate}
        readOnly={!can("annotation.view_all_requirements")}
        canClaim={can("annotation.claim_requirement")}
        canPmoInitiate={capabilities.can_pmo_ordinary_initiate}
      />
    );
  if (path === "/projects" && can("annotation.view_project"))
    return (
      <ProjectList
        manageAll={capabilities.permissions_mode === "LEGACY" && can("annotation.direct_create_project")}
        canViewFinance={can("annotation.view_settlement_summary")}
        navigate={navigate}
        userId={userId}
      />
    );
  if (path === "/projects/new" && can("annotation.direct_create_project"))
    return <ObjectDetailPage title="创建项目"><Alert type="info" title="请从需求发起本人立项申请" /><Space>{can("annotation.view_application") && <Button onClick={() => navigate("/applications")}>前往立项申请</Button>}{canViewRequirements(capabilities) && <Button onClick={() => navigate("/requirements")}>前往需求列表</Button>}</Space></ObjectDetailPage>;
  const startupMatch = /^\/projects\/(\d+)\/startup\/(MANAGEMENT|OUTPUT)$/.exec(path);
  if (startupMatch && can("annotation.view_project"))
    return <ProjectDetail key={path} id={Number(startupMatch[1])} section="startup" startupKind={startupMatch[2] as "MANAGEMENT" | "OUTPUT"} manageAll={capabilities.manage_all_projects} capabilities={capabilities} navigate={navigate} />;
  const stageMatch = /^\/projects\/(\d+)\/stages\/([a-z]+)$/.exec(path);
  const stage = projectStages.find((item) => item.key === stageMatch?.[2]);
  if (stageMatch && stage && can("annotation.view_project"))
    return <ProjectDetail key={path} id={Number(stageMatch[1])} section="stages" stageKey={stage.key} manageAll={capabilities.manage_all_projects} capabilities={capabilities} navigate={navigate} />;
  const match = /^\/projects\/(\d+)(?:\/(personnel|stages|acceptances|finance|history|signing|pricing|external-metrics))?$/.exec(path);
  if (match?.[2] === "pricing" && !can("annotation.view_project") && (can("annotation.view_operating_reports") || can("annotation.view_operating_finance")))
    return <ProjectPricingSettings key={path} projectId={Number(match[1])} standalone navigate={navigate} canViewQuote={can("annotation.view_quotation")} allowManage={capabilities.operations?.["annotation.manage_operating_sources"] === true} />;
  if (match && (can("annotation.view_project") || match[2] === 'personnel' && capabilities.can_view_projects))
    return (
      <ProjectDetail
        key={path}
        id={Number(match[1])}
        section={(match[2] as "personnel" | "stages" | "acceptances" | "finance" | "history" | "signing" | "pricing" | "external-metrics") || "overview"}
        capabilities={capabilities}
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  return <PageState state="forbidden" />;
}
